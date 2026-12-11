(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char]);
  const fmt = value => new Intl.NumberFormat("ru-RU").format(Number(value) || 0);
  const palette = ["#5d8c46", "#efaa72", "#7fa8ee", "#8dd9bc", "#a58bd4", "#d3d95b"];
  const pct = (value, total) => total ? `${Math.round(100 * value / total)}%` : "—";
  const time = seconds => {
    if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "—";
    const value = Math.round(Number(seconds));
    const hours = Math.floor(value / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    const secs = value % 60;
    return hours ? `${hours}:${String(minutes).padStart(2,"0")}:${String(secs).padStart(2,"0")}` : `${minutes}:${String(secs).padStart(2,"0")}`;
  };
  const pace = seconds => seconds == null ? "—" : `${time(seconds)} /км`;
  const date = value => value ? new Intl.DateTimeFormat("ru-RU", {day:"numeric", month:"short", year:"numeric"}).format(new Date(`${value}T12:00:00`)) : "—";
  const labels = {
    kinds: {all:"Все форматы", run:"Личные забеги", relay:"Командные эстафеты", walk:"Спортивная ходьба", other:"Другие"},
    distances: {all:"Все дистанции", speed:"Скорость · до 1 км", "5":"5 км", "10":"10 км", "15":"15 км", "21.1":"21,1 км", "42.2":"42,2 км", trail:"Трейл", other:"Другие", unknown:"Не указана"},
    ages: {under_18:"До 18", "18_24":"18–24", "25_34":"25–34", "35_44":"35–44", "45_54":"45–54", "55_64":"55–64", "65_plus":"65+", unknown:"Не указан"},
    genders: {M:"Мужчины", F:"Женщины", unknown:"Не указан"},
    distanceName: key => {
      if (key === "unknown") return "Не указана";
      const value = Number(key);
      if (value < 1) return `${Math.round(value * 1000)} м`;
      if (Math.abs(value - 1.609) < .001) return "1 миля";
      if (Math.abs(value - 21.1) < .001) return "21,1 км";
      if (Math.abs(value - 42.2) < .001) return "42,2 км";
      return `${String(value).replace(".",",")} км`;
    }
  };
  const titles = {
    overview: "Общий обзор",
    club: "Развитие клуба",
    compare: "Сравнение клубов",
    athlete: "Аналитика спортсмена"
  };
  const state = {
    meta: null,
    overview: {from:2018, to:null, kind:"run", distance_group:"all", city:"all", club_metric:"starts"},
    club: {id:null, name:"", from:2024, to:null, kind:"run", gender:"all", performance_distance:""},
    compare: {a:null, a_name:"", b:null, b_name:"", from:2018, to:null, kind:"run", performance_distance:"", annual_metric:"starts"},
    athlete: {id:null, name:"", from:2018, to:null, distance_group:"all", progress_distance:"", performance_metric:"pace", selected_result:null}
  };
  let routeToken = 0;
  let toastTimer;
  let plotlyPromise;
  const pendingPlots = new WeakMap();
  const chartObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      chartObserver.unobserve(entry.target);
      pendingPlots.get(entry.target)?.();
    }
  }, {rootMargin:"200px"});

  async function api(path, params = {}, options = {}) {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== null && value !== undefined && value !== "") query.set(key, value);
    });
    const response = await fetch(`${path}${query.size ? `?${query}` : ""}`, {method:options.method || "GET", signal:options.signal, headers:{"Accept":"application/json"}});
    const data = await response.json().catch(() => ({error:"Сервер вернул не JSON-ответ"}));
    if (!response.ok) throw new Error(data.error || `Ошибка HTTP ${response.status}`);
    return data;
  }

  function params(source, keys) {
    return Object.fromEntries(keys.filter(key => source[key] !== null && source[key] !== "").map(key => [key, source[key]]));
  }

  function loading(text = "Загружаем данные и строим графики…") {
    chartObserver.disconnect();
    if (window.Plotly) $$("#app .js-plotly-plot").forEach(element => window.Plotly.purge(element));
    $("#app").innerHTML = `<div class="loading-page"><span class="loader"></span><p>${esc(text)}</p></div>`;
  }

  function errorState(error) {
    $("#app").innerHTML = `<div class="error-state"><h2>Не удалось показать страницу</h2><p>${esc(error.message || error)}</p><button class="button button-dark" onclick="window.App.renderRoute()">Повторить</button></div>`;
  }

  function toast(message, isError = false) {
    const element = $("#toast");
    element.textContent = message;
    element.classList.toggle("error", isError);
    element.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => element.classList.remove("show"), 4200);
  }

  function years(selected) {
    const meta = state.meta;
    return Array.from({length:meta.max_year - meta.min_year + 1}, (_, index) => meta.min_year + index)
      .map(year => `<option value="${year}" ${Number(selected) === year ? "selected" : ""}>${year}</option>`).join("");
  }

  function options(items, selected) {
    return Object.entries(items).map(([value, label]) => `<option value="${esc(value)}" ${selected === value ? "selected" : ""}>${esc(label)}</option>`).join("");
  }

  function yearFilters(source) {
    return `<div class="field"><label for="filter-from">С года</label><select id="filter-from" data-filter="from">${years(source.from)}</select></div>
      <div class="field"><label for="filter-to">По год</label><select id="filter-to" data-filter="to">${years(source.to)}</select></div>`;
  }

  function bindFilters(source, rerender) {
    $$('[data-filter]').forEach(control => control.addEventListener("change", () => {
      source[control.dataset.filter] = ["from","to"].includes(control.dataset.filter) ? Number(control.value) : control.value;
      if (source.from > source.to) {
        if (control.dataset.filter === "from") source.to = source.from; else source.from = source.to;
      }
      rerender();
    }));
  }

  function searchField(id, value, placeholder) {
    return `<div class="field filter-grow search-select" data-search="${id}"><label for="${id}">${id.includes("athlete") ? "Спортсмен" : "Клуб"}</label><input id="${id}" value="${esc(value)}" placeholder="${esc(placeholder)}" autocomplete="off" spellcheck="false"><div class="search-results"></div></div>`;
  }

  function bindSearch(id, type, onSelect) {
    const root = $(`[data-search="${id}"]`);
    const input = $("input", root);
    const results = $(".search-results", root);
    let timer;
    let controller;
    const close = () => {
      clearTimeout(timer);
      controller?.abort();
      results.classList.remove("open");
    };
    const load = async () => {
      if (document.activeElement !== input) return;
      controller?.abort();
      const current = controller = new AbortController();
      results.innerHTML = `<div class="search-empty">Ищем…</div>`;
      results.classList.add("open");
      try {
        const items = await api(type === "club" ? "/api/clubs" : "/api/athletes", {search:input.value === onSelect.display() ? "" : input.value, limit:30}, {signal:current.signal});
        if (current.signal.aborted || !root.isConnected) return;
        results.innerHTML = items.length ? items.map(item => {
          const subtitle = type === "club" ? `${fmt(item.starts)} стартов · ${fmt(item.athletes)} спортсменов · ${item.first_year}–${item.last_year}` : `${item.birth_year ? `≈ ${item.birth_year} г.р.` : "Год рождения не определён"} · ${item.club || "клуб не указан"} · ${fmt(item.starts)} стартов`;
          return `<button class="search-option" type="button" data-id="${esc(item.id)}" data-name="${esc(item.name)}"><strong>${esc(item.name)}</strong><small>${esc(subtitle)}</small></button>`;
        }).join("") : `<div class="search-empty">Ничего не найдено. Попробуйте изменить запрос.</div>`;
        $$(".search-option", results).forEach(button => button.addEventListener("click", () => {
          input.value = button.dataset.name;
          close();
          onSelect(button.dataset.id, button.dataset.name);
        }));
      } catch (error) {
        if (current.signal.aborted || !root.isConnected) return;
        results.innerHTML = `<div class="search-empty">${esc(error.message)}</div>`;
      }
    };
    input.addEventListener("focus", load);
    input.addEventListener("input", () => {
      close();
      timer = setTimeout(load, 160);
    });
    input.addEventListener("keydown", event => { if (event.key === "Escape") close(); });
    root.addEventListener("focusout", event => {
      if (event.relatedTarget && !root.contains(event.relatedTarget)) setTimeout(close, 150);
    });
  }

  function kpi(label, value, detail = "", accent = false) {
    return `<div class="kpi${accent ? " accent" : ""}"><span class="kpi-label">${esc(label)}</span><strong class="kpi-value">${esc(value)}</strong><span class="kpi-detail">${esc(detail)}</span></div>`;
  }

  function card(id, title, note, {wide=false, tall=false, short=false, height=null, tag="", toolbar=""} = {}) {
    return `<section class="card${wide ? " wide" : ""}"><div class="card-head"><h3 class="card-title">${esc(title)}</h3><div class="card-toolbar">${toolbar}${tag ? `<span class="card-tag">${esc(tag)}</span>` : ""}</div></div><p class="chart-note">${esc(note)}</p><div class="chart${tall ? " tall" : ""}${short ? " short" : ""}" id="${esc(id)}"${height ? ` style="height:${Number(height)}px"` : ""}></div></section>`;
  }

  function loadPlotly() {
    if (!plotlyPromise) {
      plotlyPromise = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "/vendor/plotly.min.js";
        script.onload = resolve;
        script.onerror = () => {
          script.remove();
          plotlyPromise = null;
          reject(new Error("Не удалось загрузить библиотеку графиков"));
        };
        document.head.append(script);
      });
    }
    return plotlyPromise;
  }

  function plot(id, traces, layout = {}, onClick) {
    const element = document.getElementById(id);
    if (!element) return;
    const hasData = traces.some(trace => (trace.x && trace.x.length) || (trace.y && trace.y.length) || (trace.z && trace.z.length));
    if (!hasData) {
      chartObserver.unobserve(element);
      pendingPlots.delete(element);
      if (element.classList.contains("js-plotly-plot")) window.Plotly.purge(element);
      element.innerHTML = `<div class="chart-empty">Недостаточно данных для выбранных фильтров</div>`;
      return;
    }
    const base = {
      margin: {l:55, r:24, t:18, b:52},
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: {family:'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif', color:"#68766f", size:11},
      colorway: palette,
      hoverlabel: {bgcolor:"#153b2e", bordercolor:"#153b2e", font:{color:"#fff", size:12}},
      legend: {orientation:"h", y:1.12, x:0, font:{size:10}},
      xaxis: {gridcolor:"#edf0eb", zerolinecolor:"#dfe5dd", fixedrange:false},
      yaxis: {gridcolor:"#edf0eb", zerolinecolor:"#dfe5dd", fixedrange:false},
      hovermode: "closest",
      dragmode: "zoom"
    };
    const merged = {...base, ...layout, xaxis:{...base.xaxis, ...(layout.xaxis || {})}, yaxis:{...base.yaxis, ...(layout.yaxis || {})}};
    const draw = async () => {
      try {
        await loadPlotly();
        if (!element.isConnected || pendingPlots.get(element) !== draw) return;
        element.querySelector(".chart-empty")?.remove();
        await window.Plotly.react(element, traces, merged, {responsive:true, displaylogo:false, scrollZoom:true, modeBarButtonsToRemove:["lasso2d","select2d","autoScale2d"], toImageButtonOptions:{filename:`runpulse-${id}`}});
        if (onClick && element.isConnected && pendingPlots.get(element) === draw) {
          element.removeListener("plotly_click", onClick);
          element.on("plotly_click", onClick);
        }
      } catch (error) {
        if (element.isConnected && pendingPlots.get(element) === draw) {
          element.innerHTML = `<div class="chart-empty">${esc(error.message)}</div>`;
        }
      }
    };
    pendingPlots.set(element, draw);
    if (element.classList.contains("js-plotly-plot")) draw();
    else chartObserver.observe(element);
  }

  function heatmap(id, rows, title = "Доля вернувшихся") {
    const cohorts = [...new Set(rows.map(row => row.cohort))].sort();
    const years = [...new Set(rows.map(row => row.year))].sort();
    const lookup = new Map(rows.map(row => [`${row.cohort}-${row.year}`, row]));
    const z = cohorts.map(cohort => years.map(year => lookup.has(`${cohort}-${year}`) ? lookup.get(`${cohort}-${year}`).share : null));
    const customdata = cohorts.map(cohort => years.map(year => lookup.has(`${cohort}-${year}`) ? [lookup.get(`${cohort}-${year}`).active, lookup.get(`${cohort}-${year}`).size] : [null,null]));
    plot(id, [{type:"heatmap", x:years, y:cohorts, z, customdata, zmin:0, zmax:100, colorscale:[[0,"#f1f3ed"],[.35,"#dcebbd"],[.7,"#91bd65"],[1,"#285a42"]], xgap:3, ygap:3, colorbar:{title:"%", thickness:10, outlinewidth:0}, hovertemplate:`Когорта %{y}<br>Год %{x}<br>${title}: %{z:.1f}%<br>Вернулись: %{customdata[0]} из %{customdata[1]}<extra></extra>`}], {margin:{l:65,r:20,t:20,b:55}, xaxis:{title:"Год активности", dtick:1}, yaxis:{title:"Первый старт", dtick:1, autorange:"reversed"}});
  }

  function tableEmpty(columns, text = "Нет данных для выбранных фильтров") {
    return `<tr><td colspan="${columns}" class="chart-empty">${esc(text)}</td></tr>`;
  }

  async function ensureMeta() {
    if (state.meta) return;
    state.meta = await api("/api/meta");
    [state.overview, state.club, state.compare, state.athlete].forEach(item => { item.to = state.meta.max_year; });
    if (state.meta.last_event_date) {
      const lastEvent = new Date(`${state.meta.last_event_date}T00:00:00`).toLocaleDateString("ru-RU", {day:"numeric",month:"long",year:"numeric"});
      $("#last-event").textContent = `Последнее событие в базе: ${lastEvent}`;
    } else {
      $("#last-event").textContent = "Дата последнего события недоступна";
    }
    $("#quality-details").innerHTML = `<strong>Покрытие текущей витрины</strong><br>Исходных строк с 2018 года: ${fmt(state.meta.quality.raw_rows)} · Основных результатов: ${fmt(state.meta.quality.primary_rows)} · Исключено повторов раундов: ${fmt(state.meta.quality.multi_round_rows)}<br>Спортсменов: ${fmt(state.meta.quality.athletes)} · Клубов после нормализации: ${fmt(state.meta.quality.clubs)} · Строк с клубом: ${fmt(state.meta.quality.rows_with_club)}<br>Личных протоколов, исправленных с «эстафеты»: ${fmt(state.meta.quality.corrected_relay_events)} · Строк раньше 2018 года исключено: ${fmt(state.meta.quality.excluded_before_start)}`;
  }

  async function renderRoute() {
    const token = ++routeToken;
    const route = location.hash.replace(/^#\//, "").split("?")[0] || "overview";
    const safeRoute = titles[route] ? route : "overview";
    $$(".navigation a").forEach(link => link.classList.toggle("active", link.dataset.route === safeRoute));
    $("#page-title").textContent = titles[safeRoute];
    document.title = `${titles[safeRoute]} — RUNPULSE`;
    loading();
    try {
      await ensureMeta();
      if (token !== routeToken) return;
      if (!window.Pages || typeof window.Pages[safeRoute] !== "function") throw new Error("Страница ещё загружается");
      await window.Pages[safeRoute](() => token === routeToken);
    } catch (error) {
      if (token === routeToken) errorState(error);
    }
  }

  function navigate(route) {
    if (location.hash === `#/${route}`) renderRoute(); else location.hash = `/${route}`;
  }

  $("#method-button").addEventListener("click", () => $("#method-dialog").showModal());
  $("[data-close-dialog]").addEventListener("click", () => $("#method-dialog").close());
  $("#method-dialog").addEventListener("click", event => { if (event.target === $("#method-dialog")) $("#method-dialog").close(); });
  document.addEventListener("click", event => {
    if (!event.target.closest(".search-select")) $$(".search-results.open").forEach(element => element.classList.remove("open"));
  });
  window.addEventListener("hashchange", () => { state.meta && window.scrollTo(0,0); renderRoute(); });
  window.addEventListener("DOMContentLoaded", renderRoute);

  window.App = {state, api, params, loading, renderRoute, navigate, toast, esc, fmt, pct, time, pace, date, labels, years, options, yearFilters, bindFilters, searchField, bindSearch, kpi, card, plot, heatmap, tableEmpty, palette, $, $$};
})();
