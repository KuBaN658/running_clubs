#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v gh >/dev/null 2>&1; then
    echo "Нужен GitHub CLI (gh): brew install gh && gh auth login" >&2
    exit 1
fi

REMOTE="${1:-$(git remote get-url origin 2>/dev/null || true)}"
if [[ -z "$REMOTE" ]]; then
    echo "Сначала запушьте код на GitHub или укажите репозиторий: $0 <owner>/<repo>" >&2
    exit 1
fi

REPO="$(echo "$REMOTE" | sed -E 's#^(https://github.com/|git@github.com:)##; s#\.git$##')"
TAG="dashboard-data"

if [[ ! -f "$ROOT/data/runc.sqlite" ]]; then
    echo "Не найдена исходная база: $ROOT/data/runc.sqlite" >&2
    exit 1
fi

PYTHON=python3
if command -v uv >/dev/null 2>&1; then
    PYTHON="uv run python"
fi

(cd "$ROOT" && $PYTHON -m dashboard.build)

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

echo "Снимаем консистентные копии баз и сжимаем их…"
for PAIR in "data/runc.sqlite:runc.sqlite" "dashboard/.cache/dashboard.sqlite:dashboard.sqlite"; do
    SRC="${PAIR%%:*}"
    DST="${PAIR##*:}"
    $PYTHON - "$ROOT/$SRC" "$STAGE/$DST" <<'PY'
import sqlite3
import sys

source, target = sys.argv[1], sys.argv[2]
connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
connection.execute("VACUUM INTO ?", (target,))
connection.close()
copy = sqlite3.connect(target)
copy.execute("PRAGMA journal_mode = DELETE")
copy.close()
PY
    gzip -1 "$STAGE/$DST"
done

if ! gh release view "${TAG}" --repo "${REPO}" >/dev/null 2>&1; then
    echo "Создаём релиз ${TAG} в ${REPO}…"
    gh release create "${TAG}" --repo "${REPO}" --title "Dashboard data" --notes "Снимки SQLite-баз для сборки Docker-образа на Render. Обновляются скриптом deploy/deploy_render.sh."
fi

echo "Загружаем архивы в релиз ${TAG}…"
gh release upload "$TAG" "$STAGE/runc.sqlite.gz" "$STAGE/dashboard.sqlite.gz" --repo "$REPO" --clobber

RELEASE_URL="https://github.com/$REPO/releases/download/$TAG"
sed -i.bak -E "s#^ARG DATA_RELEASE_URL=.*#ARG DATA_RELEASE_URL=$RELEASE_URL#" "$ROOT/deploy/render/Dockerfile"
rm -f "$ROOT/deploy/render/Dockerfile.bak"

echo "Готово. Запушьте изменения кода на GitHub и подключите репозиторий на Render через New → Blueprint."
