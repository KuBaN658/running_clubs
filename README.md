# data-analysis

Сборщик публичных протоколов с [results.runc.run](https://results.runc.run). Он обходит старты, дистанции и карточки участников и складывает результат в SQLite: `data/runc.sqlite`.

Повторный запуск продолжается с места остановки. Уже собранные дистанции пропускаются, а старты не старше 14 дней читаются заново.

## Установка

Нужны [uv](https://docs.astral.sh/uv/) и Python 3.13 (версия закреплена в `.python-version`).

```bash
uv sync
```

## Сбор данных

Все публичные старты:

```bash
uv run runc-scrape
```

Один старт по slug из адреса страницы (`https://results.runc.run/event/<slug>/overview/`):

```bash
uv run runc-scrape --event big_run_fest_2026
```

Команда печатает прогресс в stdout: страницы протокола и карточки участников. Прервать можно Ctrl+C — уже записанные строки останутся в базе, следующий запуск их не перекачает.

Полезные флаги:

| Флаг | По умолчанию | Зачем |
| --- | --- | --- |
| `--event` | все старты | Slug одного старта |
| `--db` | `data/runc.sqlite` | Куда писать SQLite |
| `--delay` | `0.1` | Пауза между запросами, секунды |
| `--refresh-days` | `14` | Заново читать дистанции не старше этого числа дней |
| `--page-size` | `1000` | Строк на странице протокола, не больше 1000 |
| `--max-pages` | без лимита | Остановиться после N страниц протокола на дистанцию |
| `--max-details` | без лимита | Скачать не больше N карточек на дистанцию |

`--max-pages` и `--max-details` удобны для пробного прогона. Дистанция с таким обрывом не помечается собранной, и полный запуск дочитает её позже.

Справка:

```bash
uv run runc-scrape --help
```

## Как устроена база

Файл открывается любым клиентом SQLite. База в режиме WAL, рядом могут лежать `runc.sqlite-wal` и `runc.sqlite-shm`. Копировать базу лучше после остановки сборщика, вместе с этими файлами, либо через `.backup`.

Четыре таблицы:

- `races` — старт: slug, название, город, даты.
- `events` — дистанция внутри старта. `parsed_at` заполнен, когда протокол и карточки собраны полностью. `discipline`: `run`, `walk`, `relay` или `other`.
- `results` — участник. `details_fetched_at` заполнен, когда карточка скачана или её нет на сайте.
- `splits` — отсечки карточки, по порядку `checkpoint_order`.

Время и темп хранятся в секундах: `finish_time_seconds`, `gun_time_seconds`, `pace_seconds`. Пол: `M` или `F`.

Пример: топ-10 на 10 км одного старта.

```bash
sqlite3 data/runc.sqlite "
SELECT r.overall_place, r.name, r.finish_time_seconds, r.pace_seconds
FROM results r
JOIN events e ON e.id = r.event_id
JOIN races c ON c.id = e.race_id
WHERE c.slug = 'big_run_fest_2026' AND e.distance_label = '10 км'
ORDER BY r.overall_place
LIMIT 10;
"
```

## Витрина

Одна строка на участника: поля протокола и дистанции рядом. Таблица называется `results_flat`. Это представление над `results` и `events`, поэтому строки, которые сборщик дописывает позже, видны сразу. Команда создаёт представление и заново ставит его определение, если оно изменилось.

```bash
uv run runc-mart
```

Тот же набор колонок в CSV:

```bash
uv run runc-mart --csv data/results_flat.csv
```

Колонки: `id`, `event_id`, `name`, `gender`, `age`, `bib_number`, `club`, `finish_time_seconds`, `pace_seconds`, `overall_place`, `gender_place`, `age_group_place`, `event_name`, `event_date`, `distance_km`.

`event_name` — название старта. Если в нём ещё нет подписи дистанции, к названию добавляется эта подпись, например `Садовое кольцо 15 км`.

`--db` по умолчанию `data/runc.sqlite`, как у сборщика. Пока сборщик пишет базу, команда ждёт свободную блокировку до 60 секунд.

## Дашборд

Интерактивный сайт аналитики клубов и спортсменов находится в `dashboard/`. Запуск из корня проекта:

```bash
uv run python -m dashboard.server --open
```

После нового парсинга или импорта XLS нажмите «Обновить» на сайте. Предобработка, метрики и команды подробно описаны в `dashboard/README.md`.

## Тесты

```bash
uv run python -m unittest
```
