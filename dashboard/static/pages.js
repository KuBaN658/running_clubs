(() => {
  const A = window.App;
  const app = () => A.$("#app");

  function genderTraces(rows, {horizontal=false} = {}) {
    const ages = A.state.meta.age_bands.filter(band => band !== "unknown");
    return ["M","F","unknown"].filter(gender => rows.some(row => row.gender === gender)).map(gender => {
      const values = ages.map(age => rows.find(row => row.age_band === age && row.gender === gender)?.athletes || 0);
      return horizontal
        ? {type:"bar", orientation:"h", name:A.labels.genders[gender], y:ages.map(age => A.labels.ages[age]), x:values, hovertemplate:`%{y}<br>${A.labels.genders[gender]}: %{x:,} спортсменов<extra></extra>`}
        : {type:"bar", name:A.labels.genders[gender], x:ages.map(age => A.labels.ages[age]), y:values, hovertemplate:`%{x}<br>${A.labels.genders[gender]}: %{y:,} спортсменов<extra></extra>`};
    });
  }

  function axisTicks(values, reversed = false) {
    if (!values.length) return {};
    const min = Math.min(...values), max = Math.max(...values);
    if (min === max) return {tickvals:[min], ticktext:[A.time(min)], autorange:reversed ? "reversed" : true};
    const ticks = Array.from({length:5}, (_, index) => Math.round(min + (max - min) * index / 4));
    return {tickvals:ticks, ticktext:ticks.map(A.time), autorange:reversed ? "reversed" : true};
  }

  function latestAnnual(rows) {
    return rows.length ? rows[rows.length - 1] : {};
  }

  async function overview(isCurrent) {
    const state = A.state.overview;
    const data = await A.api("/api/overview", A.params(state, ["from","to","kind","distance_group","city","club_metric"]));
    if (!isCurrent()) return;
    const summary = data.summary;
    app().innerHTML = `
      <p class="page-intro">Как растёт беговое сообщество: масштаб участия, приток новых людей, география дистанций и возвращаемость. Эти показатели помогают отличать рост за счёт разовых стартов от устойчивого развития клубов.</p>
      <div class="filter-panel">
        ${A.yearFilters(state)}
        <div class="field"><label for="filter-kind">Формат</label><select id="filter-kind" data-filter="kind">${A.options(A.labels.kinds,state.kind)}</select></div>
        <div class="field"><label for="filter-distance">Дистанция</label><select id="filter-distance" data-filter="distance_group">${A.options(A.labels.distances,state.distance_group)}</select></div>
        <div class="field"><label for="filter-city">Город</label><select id="filter-city" data-filter="city"><option value="all">Все города</option>${A.state.meta.cities.map(city => `<option value="${A.esc(city)}" ${state.city === city ? "selected" : ""}>${A.esc(city)}</option>`).join("")}</select></div>
      </div>
      <div class="kpi-grid">
        ${A.kpi("Участия",A.fmt(summary.starts),`${A.fmt(summary.finishes)} с временем финиша`,true)}
        ${A.kpi("Уникальные спортсмены",A.fmt(summary.athletes),"Без командных строк эстафет")}
        ${A.kpi("Клубы",A.fmt(summary.clubs),"После объединения вариантов названий")}
        ${A.kpi("Старты-события",A.fmt(summary.races),"Уникальные события в календаре")}
        ${A.kpi("Доля финишей",A.pct(summary.finishes,summary.starts),"Доля строк с записанным временем")}
      </div>
      <div class="dashboard-grid">
        ${A.card("community-annual","Динамика участия и вовлечённости","Столбцы показывают число личных участий после удаления повторов раундов, линия — сколько разных людей стартовало. Разрыв между ними отражает частоту повторных стартов.",{wide:true,tag:"По годам"})}
        ${A.card("community-clubs","Ведущие клубы","Рейтинг можно переключать между участиями и уникальными спортсменами. Первый показатель отражает активность, второй — охват. Нажмите на строку клуба, чтобы открыть его профиль.",{wide:true,tag:"Топ 30",height:120+data.top_clubs.length*26,toolbar:`<select id="club-metric" aria-label="Метрика рейтинга"><option value="starts" ${state.club_metric === "starts" ? "selected" : ""}>По участиям</option><option value="athletes" ${state.club_metric === "athletes" ? "selected" : ""}>По спортсменам</option></select>`})}
        ${A.card("community-demographics","Возраст и пол сообщества","Количество уникальных спортсменов в возрастных группах за весь выбранный период. Помогает оценить аудиторию и найти слабо представленные группы для программ клуба.")}
        ${A.card("community-cohorts","Возвращаемость по когортам","Строка — год первого старта в выбранном срезе, столбец — год активности. Яркость показывает долю людей, которые снова стартовали; диагональ первого года всегда равна 100%.")}
        ${A.card("community-races","Участники по мероприятиям","Суммарное число участий в каждом мероприятии за выбранный период. Один человек учитывается в каждом году; в подсказке указано, сколько раз проводилось мероприятие.",{wide:true,height:Math.max(340,120+data.races.length*30),tag:"За выбранный период"})}
      </div>`;
    A.bindFilters(state, A.renderRoute);
    A.$("#club-metric").addEventListener("change", event => { state.club_metric = event.target.value; plotTopClubs(); });
    const years = data.annual.map(row => row.year);
    A.plot("community-annual",[
      {type:"bar",name:"Участия",x:years,y:data.annual.map(row => row.starts),marker:{color:"#b7df78"},hovertemplate:"%{x}<br>Участия: %{y:,}<extra></extra>"},
      {type:"scatter",mode:"lines+markers",name:"Уникальные спортсмены",x:years,y:data.annual.map(row => row.athletes),yaxis:"y2",line:{color:"#285a42",width:3},marker:{size:7},hovertemplate:"%{x}<br>Спортсмены: %{y:,}<extra></extra>"}
    ],{margin:{r:64},yaxis:{title:"Участия",rangemode:"tozero"},yaxis2:{title:"Спортсмены",overlaying:"y",side:"right",showgrid:false,rangemode:"tozero",automargin:true},xaxis:{dtick:1},bargap:.32,legend:{orientation:"h",y:1.12}});
    const openClub = event => {
      const id = event.points[0].customdata[0], name = event.points[0].y;
      A.state.club.id = id; A.state.club.name = name; A.state.club.performance_distance = ""; A.navigate("club");
    };
    const plotTopClubs = () => {
      const clubs = [...data.top_clubs].reverse();
      A.plot("community-clubs",[{type:"bar",orientation:"h",x:clubs.map(row => row[state.club_metric]),y:clubs.map(row => row.name),customdata:clubs.map(row => [row.id,row.starts,row.athletes]),marker:{color:"#5d8c46"},hovertemplate:"%{y}<br>Участия: %{customdata[1]:,}<br>Спортсмены: %{customdata[2]:,}<extra></extra>"}],{margin:{l:180,r:25,t:20,b:45},xaxis:{title:state.club_metric === "starts" ? "Участия" : "Уникальные спортсмены"},yaxis:{automargin:true}},openClub);
    };
    plotTopClubs();
    A.plot("community-demographics",genderTraces(data.demographics),{barmode:"group",yaxis:{title:"Уникальные спортсмены",rangemode:"tozero"},xaxis:{title:"Возраст"}});
    A.heatmap("community-cohorts",data.cohorts);
    const races = [...data.races].reverse();
    A.plot("community-races",[{type:"bar",orientation:"h",x:races.map(row => row.starts),y:races.map(row => row.race_title),customdata:races.map(row => row.editions),marker:{color:"#5d8c46"},hovertemplate:"%{y}<br>Участников: %{x:,}<br>Число проведений: %{customdata}<extra></extra>"}],{margin:{l:220,r:25,t:20,b:55},xaxis:{title:"Участники",rangemode:"tozero"},yaxis:{automargin:true}});
  }

  async function ensureClub() {
    const state = A.state.club;
    if (state.id) return;
    const preferred = await A.api("/api/clubs",{search:"Беговой клуб НИУ ВШЭ",limit:5});
    const match = preferred.find(item => item.name === "Беговой клуб НИУ ВШЭ") || preferred[0];
    if (match) { state.id = match.id; state.name = match.name; return; }
    const clubs = await A.api("/api/clubs",{limit:1});
    if (!clubs.length) throw new Error("В базе нет клубов");
    state.id = clubs[0].id; state.name = clubs[0].name;
  }

  async function club(isCurrent) {
    await ensureClub();
    if (!isCurrent()) return;
    const state = A.state.club;
    const data = await A.api("/api/club",A.params(state,["id","from","to","kind","gender","performance_distance"]));
    if (!isCurrent()) return;
    const summary = data.summary, latest = latestAnnual(data.annual);
    const oneYear = data.cohorts.filter(row => row.year === row.cohort + 1);
    const retention = oneYear.length ? oneYear[oneYear.length - 1].share : null;
    const distanceOptions = data.performance_options;
    app().innerHTML = `
      <p class="page-intro">Профиль <strong>${A.esc(data.club.name)}</strong>: рост состава, привлечение новичков, удержание, структура дистанций и спортивный уровень. Используйте фильтры, чтобы отделить устойчивую динамику от эффекта одного массового старта.</p>
      <div class="filter-panel">
        ${A.searchField("club-search",state.name,"Введите название клуба")}
        ${A.yearFilters(state)}
        <div class="field"><label for="filter-kind">Формат</label><select id="filter-kind" data-filter="kind">${A.options(A.labels.kinds,state.kind)}</select></div>
        <div class="field"><label for="filter-gender">Пол</label><select id="filter-gender" data-filter="gender"><option value="all">Весь состав</option><option value="M" ${state.gender === "M" ? "selected" : ""}>Мужчины</option><option value="F" ${state.gender === "F" ? "selected" : ""}>Женщины</option></select></div>
      </div>
      <div class="kpi-grid">
        ${A.kpi("Участия клуба",A.fmt(summary.starts),`${A.fmt(summary.races)} событий в календаре`,true)}
        ${A.kpi("Спортсмены",A.fmt(summary.athletes),`${A.fmt(latest.newcomers || 0)} новичков в ${latest.year || "—"}`)}
        ${A.kpi("Возвращаемость",retention === null ? "—" : `${retention}%`,"Последняя доступная когорта через год")}
        ${A.kpi("Финиши",A.pct(summary.finishes,summary.starts),`${A.fmt(summary.finishes)} результатов с временем`)}
        ${A.kpi("Пьедесталы",A.fmt(summary.podiums),`${A.fmt(summary.medalists)} призёров в клубе`)}
      </div>
      <div class="dashboard-grid">
        ${A.card("club-annual","Состав и активность по годам","Столбцы — все участия клуба, линия — уникальные спортсмены, зелёные точки — люди с первым стартом за клуб. Сравнение линий показывает, растёт ли база постоянных участников.",{wide:true})}
        ${A.card("club-top-events","События по числу спортсменов","Все беговые события, в которых участвовал хотя бы один спортсмен клуба. Значение — сумма уникальных спортсменов по всем годам: один человек внутри одного года считается один раз, но в разные годы засчитывается в каждый год.",{wide:true,tag:"Все события",height:Math.max(340,120+data.top_events.length*36)})}
        ${A.card("club-cohorts","Удержание когорт клуба","Первый год — дебют спортсмена в клубе в рамках текущих фильтров. Ячейки следующих лет показывают, какая доля продолжила выступать за клуб; смена команды не засчитывается как возвращение.",{wide:true})}
        ${A.card("club-demographics","Структура состава","Уникальные спортсмены по возрасту и полу за выбранный период. Это ориентир для тренировочных групп и коммуникации, а не число текущих членов клуба.")}
        ${A.card("club-distances","Специализация по дистанциям","Участия клуба по ключевым категориям: скоростные забеги до 1 км, 5, 10, 15 км, полумарафон, марафон и трейл («Лисья гора» и «Крылатский трейл» 2–8 км). Помогает увидеть основную специализацию и потенциал для освоения новых стартов.")}
        ${A.card("club-performance","Спортивный уровень по дистанции","Медианный темп финишеров выбранной дистанции по годам. Шкала перевёрнута: движение линии вверх означает улучшение. Состав участников меняется, поэтому это не темп прогресса одного спортсмена.",{wide:true,toolbar:`<select id="performance-distance" aria-label="Дистанция для темпа">${distanceOptions.map(row => `<option value="${row.bucket}" ${data.performance_distance === row.bucket ? "selected" : ""}>${A.labels.distances[row.bucket] || row.bucket}</option>`).join("")}</select>`})}
        <section class="card wide"><div class="card-head"><h3 class="card-title">Самые активные спортсмены</h3><span class="card-tag">Топ 25</span></div><p class="chart-note">Люди с наибольшим числом участий за клуб в выбранном срезе. Нажмите на строку, чтобы открыть личную историю и прогресс спортсмена.</p><div class="table-wrap"><table><thead><tr><th>Спортсмен</th><th class="numeric">≈ год рождения</th><th class="numeric">Участия</th><th class="numeric">Пьедесталы</th><th class="numeric">Лучшее место</th><th class="numeric">Последний старт</th></tr></thead><tbody>${data.roster.length ? data.roster.map(row => `<tr data-link data-athlete="${row.id}" data-name="${A.esc(row.name)}"><td><span class="table-link">${A.esc(row.name)}</span></td><td class="numeric">${row.birth_year || "—"}</td><td class="numeric">${A.fmt(row.starts)}</td><td class="numeric">${A.fmt(row.podiums)}</td><td class="numeric">${row.best_place || "—"}</td><td class="numeric">${row.last_year}</td></tr>`).join("") : A.tableEmpty(6)}</tbody></table></div></section>
      </div>`;
    const selectClub = (id,name) => { state.id=id; state.name=name; state.performance_distance=""; A.renderRoute(); };
    selectClub.display = () => state.name;
    A.bindSearch("club-search","club",selectClub);
    A.bindFilters(state,A.renderRoute);
    A.$("#performance-distance")?.addEventListener("change", async event => {
      state.performance_distance=event.target.value;
      try {
        const updated = await A.api("/api/club",A.params(state,["id","from","to","kind","gender","performance_distance"]));
        if (isCurrent()) plotPerformance(updated.performance);
      } catch (error) { A.toast(error.message,true); }
    });
    A.$$('[data-athlete]').forEach(row => row.addEventListener("click",() => {
      Object.assign(A.state.athlete,{id:row.dataset.athlete,name:row.dataset.name,progress_distance:"",selected_result:null,distance_group:"all"}); A.navigate("athlete");
    }));
    const years = data.annual.map(row => row.year);
    A.plot("club-annual",[
      {type:"bar",name:"Участия",x:years,y:data.annual.map(row => row.starts),marker:{color:"#b7df78"},hovertemplate:"%{x}<br>Участия: %{y:,}<extra></extra>"},
      {type:"scatter",mode:"lines+markers",name:"Спортсмены",x:years,y:data.annual.map(row => row.athletes),yaxis:"y2",line:{color:"#285a42",width:3},hovertemplate:"%{x}<br>Спортсмены: %{y:,}<extra></extra>"},
      {type:"scatter",mode:"markers",name:"Новички клуба",x:years,y:data.annual.map(row => row.newcomers),yaxis:"y2",marker:{color:"#efaa72",size:8},hovertemplate:"%{x}<br>Новички: %{y:,}<extra></extra>"}
    ],{margin:{r:64},xaxis:{dtick:1},yaxis:{title:"Участия",rangemode:"tozero"},yaxis2:{title:"Люди",overlaying:"y",side:"right",showgrid:false,rangemode:"tozero",automargin:true}});
    const topEvents = [...data.top_events].reverse();
    A.plot("club-top-events",[{type:"bar",orientation:"h",x:topEvents.map(row => row.athletes),y:topEvents.map(row => row.label),customdata:topEvents.map(row => row.starts),marker:{color:"#5d8c46"},hovertemplate:"%{y}<br>Спортсмены: %{x:,}<br>Участия: %{customdata:,}<extra></extra>"}],{margin:{l:250,r:25,t:20,b:55},xaxis:{title:"Уникальные спортсмены",rangemode:"tozero"},yaxis:{automargin:true}});
    A.heatmap("club-cohorts",data.cohorts,"Вернулись в клуб");
    A.plot("club-demographics",genderTraces(data.demographics),{barmode:"group",yaxis:{title:"Спортсмены",rangemode:"tozero"},xaxis:{title:"Возраст"}});
    const distances = [...data.distance_profile].sort((a, b) => a.starts - b.starts);
    A.plot("club-distances",[{type:"bar",orientation:"h",x:distances.map(row => row.starts),y:distances.map(row => A.labels.distances[row.bucket] || row.bucket),customdata:distances.map(row => row.athletes),marker:{color:distances.map((_, index) => A.palette[index % A.palette.length])},hovertemplate:"%{y}<br>Участия: %{x:,}<br>Спортсмены: %{customdata:,}<extra></extra>"}],{margin:{l:110,r:20,t:20,b:45},xaxis:{title:"Участия",rangemode:"tozero"}});
    const plotPerformance = rows => {
      const paceValues = rows.map(row => row.median_pace);
      A.plot("club-performance",[{type:"scatter",mode:"lines+markers",x:rows.map(row => row.year),y:paceValues,customdata:rows.map(row => row.finishers),line:{color:"#5d8c46",width:3},marker:{size:8},hovertemplate:"%{x}<br>Медианный темп: %{text}<br>Финишеров: %{customdata:,}<extra></extra>",text:paceValues.map(A.pace)}],{xaxis:{dtick:1,title:"Год"},yaxis:{title:"Медианный темп",...axisTicks(paceValues,true)}});
    };
    plotPerformance(data.performance);
  }

  async function findClub(name) {
    const found = await A.api("/api/clubs",{search:name,limit:5});
    return found.find(item => item.name === name) || null;
  }

  async function ensureCompare() {
    const state = A.state.compare;
    if (state.a && state.b) return;
    const [first, second] = await Promise.all([
      state.a ? null : findClub("Беговой клуб НИУ ВШЭ"),
      state.b ? null : findClub("ALROSA RUNNING CLUB")
    ]);
    if (!state.a && first) { state.a = first.id; state.a_name = first.name; }
    if (!state.b && second) { state.b = second.id; state.b_name = second.name; }
    if (state.a && state.b) return;
    const clubs = await A.api("/api/clubs",{limit:2});
    if (clubs.length < 2) throw new Error("Для сравнения нужны два клуба");
    if (!state.a) { const fallback = clubs.find(item => item.id !== state.b); if (fallback) { state.a=fallback.id; state.a_name=fallback.name; } }
    if (!state.b) { const fallback = clubs.find(item => item.id !== state.a); if (fallback) { state.b=fallback.id; state.b_name=fallback.name; } }
  }

  function oneYear(rows) {
    return rows.filter(row => row.year === row.cohort + 1).map(row => ({x:row.cohort,y:row.share,size:row.size}));
  }

  async function compare(isCurrent) {
    await ensureCompare();
    if (!isCurrent()) return;
    const state = A.state.compare;
    const data = await A.api("/api/compare",A.params(state,["a","b","from","to","kind","performance_distance"]));
    if (!isCurrent()) return;
    const first=data.first, second=data.second;
    const commonOptions = data.common_distances.map(key => `<option value="${key}" ${data.performance_distance === key ? "selected" : ""}>${A.labels.distances[key] || A.labels.distanceName(key)}</option>`).join("");
    app().innerHTML = `
      <p class="page-intro">Сравнение двух клубов на одинаковых фильтрах. Масштаб, удержание и скорость отвечают на разные вопросы: большой клуб не обязательно удерживает лучше, а быстрый состав не всегда означает широкий охват.</p>
      <div class="filter-panel">
        ${A.searchField("compare-a",state.a_name,"Первый клуб")}
        ${A.searchField("compare-b",state.b_name,"Второй клуб")}
        ${A.yearFilters(state)}
        <div class="field"><label for="filter-kind">Формат</label><select id="filter-kind" data-filter="kind">${A.options(A.labels.kinds,state.kind)}</select></div>
        <button class="button button-ghost" id="swap-clubs" type="button">⇄ Поменять</button>
      </div>
      <div class="compare-hero"><div class="club-badge"><small>КЛУБ A</small><strong>${A.esc(first.club.name)}</strong></div><div class="versus">VS</div><div class="club-badge second"><small>КЛУБ B</small><strong>${A.esc(second.club.name)}</strong></div></div>
      <section class="card wide" style="margin-bottom:18px"><div class="table-wrap"><table><thead><tr><th>Показатель</th><th class="numeric">${A.esc(first.club.name)}</th><th class="numeric">${A.esc(second.club.name)}</th></tr></thead><tbody>
        <tr><td>Участия</td><td class="numeric">${A.fmt(first.summary.starts)}</td><td class="numeric">${A.fmt(second.summary.starts)}</td></tr>
        <tr><td>Уникальные спортсмены</td><td class="numeric">${A.fmt(first.summary.athletes)}</td><td class="numeric">${A.fmt(second.summary.athletes)}</td></tr>
        <tr><td>События</td><td class="numeric">${A.fmt(first.summary.races)}</td><td class="numeric">${A.fmt(second.summary.races)}</td></tr>
        <tr><td>Доля финишей</td><td class="numeric">${A.pct(first.summary.finishes,first.summary.starts)}</td><td class="numeric">${A.pct(second.summary.finishes,second.summary.starts)}</td></tr>
        <tr><td>Пьедесталы</td><td class="numeric">${A.fmt(first.summary.podiums)}</td><td class="numeric">${A.fmt(second.summary.podiums)}</td></tr>
      </tbody></table></div></section>
      <div class="dashboard-grid">
        ${A.card("compare-annual","Динамика масштаба","Сопоставление клубов по участиям или уникальным спортсменам. Переключатель метрики позволяет отделить частоту стартов от размера активного состава.",{wide:true,toolbar:`<select id="annual-metric"><option value="starts" ${state.annual_metric === "starts" ? "selected" : ""}>Участия</option><option value="athletes" ${state.annual_metric === "athletes" ? "selected" : ""}>Спортсмены</option></select>`})}
        ${A.card("compare-retention","Возвращаемость через год","Доля каждой когорты, которая стартовала за тот же клуб в следующем году. Чем выше линия, тем лучше клуб сохраняет активных участников в доступных протоколах.")}
        ${A.card("compare-demographics","Возрастная структура","Число уникальных спортсменов в возрастных группах за весь период. Сравнение помогает увидеть различия целевых аудиторий клубов.")}
        ${A.card("compare-distances","Профиль дистанций","Участия по ключевым дистанциям: 5, 10, 15 км, полумарафон и марафон. Забеги до 1 км объединены в «Скорость», а старты «Лисьей горы» и «Крылатского трейла» (2–8 км) — в «Трейл». Показывает специализацию, а не спортивную силу.",{wide:true})}
        ${A.card("compare-performance","Медианный темп на общей дистанции","Сравниваются только дистанции, где есть финиши у обоих клубов. Перевёрнутая шкала: выше — быстрее. Число финишеров доступно при наведении.",{wide:true,toolbar:`<select id="compare-performance-distance">${commonOptions}</select>`})}
        <section class="card wide"><div class="card-head"><h3 class="card-title">Общие старты</h3><span class="card-tag">${data.shared_races.length} событий</span></div><p class="chart-note">События, в которых оба клуба представлены в текущем срезе. Таблица помогает оценить прямую конкуренцию по численности состава.</p><div class="table-wrap"><table><thead><tr><th>Дата</th><th>Событие</th><th class="numeric">A: участия</th><th class="numeric">A: люди</th><th class="numeric">B: участия</th><th class="numeric">B: люди</th></tr></thead><tbody>${data.shared_races.length ? data.shared_races.map(row => `<tr><td>${A.date(row.event_date)}</td><td>${A.esc(row.race_title)}</td><td class="numeric">${A.fmt(row.first_starts)}</td><td class="numeric">${A.fmt(row.first_athletes)}</td><td class="numeric">${A.fmt(row.second_starts)}</td><td class="numeric">${A.fmt(row.second_athletes)}</td></tr>`).join("") : A.tableEmpty(6,"Общих стартов не найдено")}</tbody></table></div></section>
      </div>`;
    const selectA=(id,name)=>{state.a=id;state.a_name=name;state.performance_distance="";A.renderRoute();};
    const selectB=(id,name)=>{state.b=id;state.b_name=name;state.performance_distance="";A.renderRoute();};
    selectA.display=()=>state.a_name; selectB.display=()=>state.b_name;
    A.bindSearch("compare-a","club",selectA); A.bindSearch("compare-b","club",selectB); A.bindFilters(state,A.renderRoute);
    A.$("#swap-clubs").addEventListener("click",()=>{[state.a,state.b]=[state.b,state.a];[state.a_name,state.b_name]=[state.b_name,state.a_name];state.performance_distance="";A.renderRoute();});
    A.$("#annual-metric").addEventListener("change",event=>{state.annual_metric=event.target.value;plotAnnual();});
    A.$("#compare-performance-distance")?.addEventListener("change",async event=>{
      state.performance_distance=event.target.value;
      try {
        const updated = await A.api("/api/compare",A.params(state,["a","b","from","to","kind","performance_distance"]));
        if (isCurrent()) plotPerformance(updated.first,updated.second);
      } catch (error) { A.toast(error.message,true); }
    });
    const plotAnnual = () => {
      const metric=state.annual_metric;
      A.plot("compare-annual",[[first,"#5d8c46","A"],[second,"#efaa72","B"]].map(([set,color,prefix])=>({type:"scatter",mode:"lines+markers",name:`${prefix} · ${set.club.name}`,x:set.annual.map(row=>row.year),y:set.annual.map(row=>row[metric]),line:{color,width:3},hovertemplate:`%{x}<br>${prefix}: %{y:,}<extra></extra>`})),{xaxis:{dtick:1},yaxis:{title:metric === "starts" ? "Участия" : "Спортсмены",rangemode:"tozero"}});
    };
    plotAnnual();
    A.plot("compare-retention",[[first,"#5d8c46","A"],[second,"#efaa72","B"]].map(([set,color,prefix])=>{const rows=oneYear(set.cohorts);return {type:"scatter",mode:"lines+markers",name:`${prefix} · ${set.club.name}`,x:rows.map(row=>row.x),y:rows.map(row=>row.y),customdata:rows.map(row=>row.size),line:{color,width:3},hovertemplate:`Когорта %{x}<br>${prefix}: %{y:.1f}%<br>Размер когорты: %{customdata:,}<extra></extra>`};}),{xaxis:{dtick:1,title:"Год первого старта"},yaxis:{title:"Вернулись через год, %",range:[0,105]}});
    const ageBands=A.state.meta.age_bands.filter(band=>band!=="unknown");
    A.plot("compare-demographics",[[first,"A · ","#5d8c46"],[second,"B · ","#efaa72"]].map(([set,prefix,color])=>({type:"bar",name:prefix+set.club.name,x:ageBands.map(band=>A.labels.ages[band]),y:ageBands.map(band=>set.demographics.filter(row=>row.age_band===band).reduce((sum,row)=>sum+row.athletes,0)),marker:{color},hovertemplate:"%{x}<br>"+prefix+"%{y:,} спортсменов<extra></extra>"})),{barmode:"group",yaxis:{title:"Спортсмены"},xaxis:{title:"Возраст"}});
    const profileLabels={speed:"Скорость","5":"5 км","10":"10 км","15":"15 км","21.1":"21,1 км","42.2":"42,2 км",trail:"Трейл"};
    const profileX=first.distance_profile.map(row=>profileLabels[row.bucket]);
    A.plot("compare-distances",[[first,"A · ","#5d8c46"],[second,"B · ","#efaa72"]].map(([set,prefix,color])=>({type:"bar",name:prefix+set.club.name,x:profileX,y:set.distance_profile.map(row=>row.starts),marker:{color},hovertemplate:"%{x}<br>"+prefix+"%{y:,} участий<extra></extra>"})),{barmode:"group",yaxis:{title:"Участия",rangemode:"tozero"},xaxis:{title:"Дистанция"}});
    const plotPerformance = (a,b) => {
      const firstPace=a.performance.map(row=>row.median_pace),secondPace=b.performance.map(row=>row.median_pace);
      A.plot("compare-performance",[[a,firstPace,"A","#5d8c46"],[b,secondPace,"B","#efaa72"]].map(([set,values,prefix,color])=>({type:"scatter",mode:"lines+markers",name:`${prefix} · ${set.club.name}`,x:set.performance.map(row=>row.year),y:values,text:values.map(A.pace),customdata:set.performance.map(row=>row.finishers),line:{color,width:3},hovertemplate:`%{x}<br>${prefix}: %{text}<br>Финишеров: %{customdata:,}<extra></extra>`})),{xaxis:{dtick:1,title:"Год"},yaxis:{title:"Медианный темп",...axisTicks([...firstPace,...secondPace],true)}});
    };
    plotPerformance(first,second);
  }

  async function ensureAthlete() {
    const state=A.state.athlete;
    if(state.id)return;
    const athletes=await A.api("/api/athletes",{limit:1});
    if(!athletes.length)throw new Error("В базе нет спортсменов");
    state.id=athletes[0].id;state.name=athletes[0].name;
  }

  async function showSplits(resultId) {
    const state=A.state.athlete;
    state.selected_result=resultId;
    A.$$('[data-result]').forEach(row=>row.classList.toggle("selected",Number(row.dataset.result)===Number(resultId)));
    const note = A.$("#splits-note");
    note.textContent="Загружаем отсечки выбранного результата…";
    try {
      const data=await A.api("/api/splits",{result_id:resultId});
      if(!note.isConnected || state.selected_result!==resultId)return;
      A.$("#splits-title").textContent=`Отсечки: ${data.result.race_title}`;
      const rows=data.splits;
      note.textContent=rows.length
        ? `${A.date(data.result.event_date)} · ${data.result.event_label}. При наведении видны время на отрезке, средний темп и место на его конце.`
        : "Для этого результата нет отсечек с известными расстоянием и временем.";
      if (!rows.length) {
        A.plot("athlete-splits",[]);
        return;
      }
      const km = new Intl.NumberFormat("ru-RU", {maximumFractionDigits:3});
      const formatKm = value => km.format(value === 42.195 ? 42.2 : value === 21.0975 ? 21.1 : value);
      const paces = rows.map(row => row.pace_seconds);
      const min = Math.min(...paces), max = Math.max(...paces);
      const padding = Math.max(3, (max - min) * 0.15);
      const lower = Math.max(0, Math.floor(min - padding));
      const upper = Math.ceil(max + padding);
      const {tickvals, ticktext} = axisTicks([lower, upper]);
      A.plot("athlete-splits", [{
        type:"bar",
        x:rows.map(row => `${formatKm(row.start_km)}–${formatKm(row.end_km)}`),
        y:paces.map(pace => pace - lower),
        base:lower,
        customdata:rows.map(row => [A.pace(row.pace_seconds), A.time(row.time_seconds), row.overall_place ?? "—"]),
        marker:{color:"#8dd9bc"},
        hovertemplate:"%{x} км<br>Темп: %{customdata[0]}<br>Время: %{customdata[1]}<br>Место: %{customdata[2]}<extra></extra>"
      }], {
        xaxis:{title:"Отрезок, км", type:"category", automargin:true},
        yaxis:{title:"Темп, мин/км", range:[lower, upper], fixedrange:true, tickvals, ticktext, automargin:true}
      });
    } catch(error) {
      if (!note.isConnected || state.selected_result !== resultId) return;
      note.textContent=error.message;
      A.plot("athlete-splits",[]);
    }
  }

  async function athlete(isCurrent) {
    await ensureAthlete();
    if (!isCurrent()) return;
    const state=A.state.athlete;
    const data=await A.api("/api/athlete",A.params(state,["id","from","to","distance_group"]));
    if (!isCurrent()) return;
    const info=data.athlete, results=data.results;
    const bucketOrder=["speed","5","10","15","21.1","42.2","trail","other","unknown"];
    const distanceBuckets=bucketOrder.filter(bucket=>results.some(row=>row.distance_group===bucket&&row.finish_time_seconds&&row.kind==="run"));
    if(!state.progress_distance||!distanceBuckets.includes(state.progress_distance))state.progress_distance=distanceBuckets.includes("10")?"10":distanceBuckets[0]||"";
    const progress=results.filter(row=>row.distance_group===state.progress_distance&&row.finish_time_seconds&&row.kind==="run");
    const progressValues=progress.map(row=>state.performance_metric==="pace"?row.pace_seconds:row.finish_time_seconds).filter(Boolean);
    const percentile=results.filter(row=>row.percentile!==null);
    app().innerHTML=`
      <p class="page-intro">Личная история <strong>${A.esc(info.name)}</strong>: календарь, дистанции, места и прогресс. Профиль собран по имени, полу и возрасту — сверяйте приблизительный год рождения и клубы, потому что постоянного ID спортсмена в источнике нет.</p>
      <div class="filter-panel">
        ${A.searchField("athlete-search",state.name,"Введите фамилию и имя")}
        ${A.yearFilters(state)}
        <div class="field"><label for="filter-distance">Дистанция</label><select id="filter-distance" data-filter="distance_group"><option value="all">Все дистанции</option>${distanceBuckets.map(key=>`<option value="${key}" ${state.distance_group===key?"selected":""}>${A.labels.distances[key]||key}</option>`).join("")}</select></div>
        <span class="filter-note">${info.gender==="M"?"Мужчина":info.gender==="F"?"Женщина":"Пол не указан"} · ${info.birth_year?`≈ ${info.birth_year} г.р.`:"год рождения не определён"} · ${A.esc(info.main_club||"клуб не указан")}</span>
      </div>
      <div class="kpi-grid">
        ${A.kpi("Участия",A.fmt(data.summary.starts),`${info.first_year}–${info.last_year} в полной базе`,true)}
        ${A.kpi("Финиши",A.fmt(data.summary.finishes),A.pct(data.summary.finishes,data.summary.starts)+" от выбранных стартов")}
        ${A.kpi("Пьедесталы",A.fmt(data.summary.podiums),"Места 1–3 в общем зачёте")}
        ${A.kpi("События",A.fmt(data.summary.races),"Уникальные старты-события")}
        ${A.kpi("Клубы",A.fmt(data.clubs.length),"По указанным в протоколах названиям")}
      </div>
      <div class="dashboard-grid">
        ${A.card("athlete-progress","Прогресс на дистанции",state.performance_metric==="pace"?"Темп каждого финиша на выбранной дистанции. Перевёрнутая шкала: вверх — быстрее. Точки позволяют увидеть личный прогресс и влияние конкретных событий.":"Время финиша на выбранной дистанции. Перевёрнутая шкала: вверх — лучше. При наведении видны событие и место.",{wide:true,toolbar:`<select id="athlete-distance">${distanceBuckets.map(key=>`<option value="${key}" ${state.progress_distance===key?"selected":""}>${A.labels.distances[key]||key}</option>`).join("")}</select><select id="performance-metric"><option value="pace" ${state.performance_metric==="pace"?"selected":""}>Темп</option><option value="time" ${state.performance_metric==="time"?"selected":""}>Время</option></select>`})}
        ${A.card("athlete-activity","Активность по годам","Все личные участия и пьедесталы по годам. Помогает увидеть регулярность, перерывы и наиболее успешные сезоны.")}
        ${A.card("athlete-percentile","Место относительно участников","Перцентиль: 90% означает результат лучше 90% участников того же протокола. Позволяет сравнивать выступления на стартах разного масштаба; выше — лучше.")}
        ${A.card("athlete-clubs","Клубы в протоколах","Число стартов с каждым указанным клубом. Переход между клубами виден по периодам в подсказках, но отсутствие клуба в протоколе не образует отдельную команду.",{wide:false})}
        <section class="card wide"><div class="card-head"><h3 class="card-title">История результатов</h3><span class="card-tag">${results.length} записей</span></div><p class="chart-note">Основной результат каждого соревнования без повторов отборов и финалов. Нажмите строку, чтобы загрузить отсечки ниже; ссылка открывает исходное событие на runc.run.</p><div class="table-wrap"><table><thead><tr><th>Дата</th><th>Событие</th><th>Дистанция</th><th>Клуб</th><th class="numeric">Время</th><th class="numeric">Темп</th><th class="numeric">Место</th><th class="numeric">Перцентиль</th></tr></thead><tbody>${results.length?[...results].reverse().map(row=>`<tr data-link data-result="${row.result_id}" class="${state.selected_result===row.result_id?"selected":""}"><td>${A.date(row.event_date)}</td><td><a class="table-link" href="https://results.runc.run/event/${encodeURIComponent(row.race_slug)}/overview/" target="_blank" rel="noopener">${A.esc(row.race_title)}</a><br><small>${A.esc(row.event_label)}</small></td><td>${A.esc(row.distance_name)}</td><td>${A.esc(row.club||"—")}</td><td class="numeric">${A.time(row.finish_time_seconds)}</td><td class="numeric">${A.pace(row.pace_seconds)}</td><td class="numeric">${row.overall_place?`${row.overall_place}${row.overall_total?` / ${row.overall_total}`:""}`:"—"}</td><td class="numeric">${row.percentile===null?"—":`<span class="pill ${row.percentile>=90?"good":""}">${row.percentile}%</span>`}</td></tr>`).join(""):A.tableEmpty(8)}</tbody></table></div></section>
        <section class="card wide"><div class="card-head"><h3 class="card-title" id="splits-title">Отсечки выбранного забега</h3><span class="card-tag">Детализация</span></div><p class="chart-note" id="splits-note">Выберите результат в таблице.</p><div class="chart" id="athlete-splits"></div></section>
      </div>`;
    const selectAthlete=(id,name)=>{Object.assign(state,{id,name,progress_distance:"",selected_result:null,distance_group:"all"});A.renderRoute();};
    selectAthlete.display=()=>state.name;
    A.bindSearch("athlete-search","athlete",selectAthlete);
    A.$('[data-filter="distance_group"]').addEventListener("change",()=>{state.selected_result=null;state.progress_distance="";});
    A.bindFilters(state,A.renderRoute);
    A.$("#athlete-distance")?.addEventListener("change",event=>{state.progress_distance=event.target.value;A.renderRoute();});
    A.$("#performance-metric").addEventListener("change",event=>{state.performance_metric=event.target.value;A.renderRoute();});
    A.$$('[data-result]').forEach(row=>row.addEventListener("click",()=>showSplits(Number(row.dataset.result))));
    A.$$('[data-result] a').forEach(link=>link.addEventListener("click",event=>event.stopPropagation()));
    A.plot("athlete-progress",[{type:"scatter",mode:"lines+markers",x:progress.map(row=>row.event_date),y:progress.map(row=>state.performance_metric==="pace"?row.pace_seconds:row.finish_time_seconds),text:progress.map(row=>state.performance_metric==="pace"?A.pace(row.pace_seconds):A.time(row.finish_time_seconds)),customdata:progress.map(row=>[row.race_title,row.overall_place]),line:{color:"#5d8c46",width:2.5},marker:{size:9},hovertemplate:"%{customdata[0]}<br>%{x|%d.%m.%Y}<br>Результат: %{text}<br>Место: %{customdata[1]}<extra></extra>"}],{xaxis:{title:"Дата"},yaxis:{title:state.performance_metric==="pace"?"Темп":"Время финиша",...axisTicks(progressValues,true)}});
    A.plot("athlete-activity",[{type:"bar",name:"Участия",x:data.annual.map(row=>row.year),y:data.annual.map(row=>row.starts),marker:{color:"#b7df78"},hovertemplate:"%{x}<br>Участия: %{y}<extra></extra>"},{type:"scatter",mode:"lines+markers",name:"Пьедесталы",x:data.annual.map(row=>row.year),y:data.annual.map(row=>row.podiums),yaxis:"y2",line:{color:"#efaa72",width:3},hovertemplate:"%{x}<br>Пьедесталы: %{y}<extra></extra>"}],{margin:{r:64},xaxis:{dtick:1},yaxis:{title:"Участия",dtick:1,rangemode:"tozero"},yaxis2:{title:"Пьедесталы",overlaying:"y",side:"right",showgrid:false,dtick:1,rangemode:"tozero",automargin:true}});
    A.plot("athlete-percentile",[{type:"scatter",mode:"markers",x:percentile.map(row=>row.event_date),y:percentile.map(row=>row.percentile),customdata:percentile.map(row=>[row.race_title,row.distance_name,row.overall_place,row.overall_total]),marker:{size:9,color:percentile.map(row=>row.percentile),colorscale:[[0,"#efaa72"],[1,"#4e853e"]],cmin:0,cmax:100,showscale:false},hovertemplate:"%{customdata[0]}<br>%{x|%d.%m.%Y}<br>%{customdata[1]}<br>Место: %{customdata[2]} / %{customdata[3]}<br>Перцентиль: %{y:.1f}%<extra></extra>"}],{xaxis:{title:"Дата"},yaxis:{title:"Перцентиль, %",range:[0,105]}});
    const clubs=[...data.clubs].reverse();
    A.plot("athlete-clubs",[{type:"bar",orientation:"h",x:clubs.map(row=>row.starts),y:clubs.map(row=>row.name),customdata:clubs.map(row=>[row.first_year,row.last_year]),marker:{color:"#8dd9bc"},hovertemplate:"%{y}<br>Участия: %{x}<br>Период: %{customdata[0]}–%{customdata[1]}<extra></extra>"}],{margin:{l:150,r:20,t:20,b:45},xaxis:{title:"Участия",rangemode:"tozero",nticks:10}});
    const selected=state.selected_result&&results.some(row=>row.result_id===state.selected_result)?state.selected_result:results.length?results[results.length-1].result_id:null;
    if(selected)await showSplits(selected);else A.plot("athlete-splits",[]);
  }

  window.Pages={overview,club,compare,athlete};
})();
