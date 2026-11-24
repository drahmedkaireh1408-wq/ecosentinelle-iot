/* =========================================================
   ÉcoSentinelle IoT – Graphiques interactifs (Chart.js 4.4.1 déjà chargé)
   - Température + humidité (deux axes), signal MQ-135, vitesse du vent,
     direction du vent (barres par secteur), précipitations (histogramme), pression atmosphérique.
   - Filtre 1 h / 6 h / 24 h / 7 j / 30 j.
   - Actualisation automatique toutes les 60 s sans recharger la page : mise à jour SUR PLACE des courbes
     (aucun clignotement), rien n'est redessiné si aucune nouvelle mesure n'est arrivée, aucune requête quand
     l'onglet est masqué, réponse partagée avec EnviData quand elle est récente (pas de doublon).
   Dépend de : Chart, EnviI18n, EnviData, EnviEnv.
   ========================================================= */
const EnviCharts = (() => {
  'use strict';

  const I = EnviI18n, D = EnviData, E = EnviEnv;
  const t = (k, v) => I.t(k, v);
  const section = document.getElementById('chSection');
  if (!section) return { refresh() {} };

  const IDS = ['chTH', 'chAqi', 'chWind', 'chDir', 'chRain', 'chPress'].filter(id => document.getElementById(id));
  const LS_RANGE = 'ecosentinelle.chartRange';
  const RANGES = Object.keys(E.HIST);
  const AUTO_MS = 60000;
  const charts = {};       // id du canvas → instance Chart
  let data = null, range = '24h', req = 0, sig = '', lastOk = 0, stale = false;

  try { const r = localStorage.getItem(LS_RANGE); if (RANGES.includes(r)) range = r; } catch { /* stockage indisponible */ }

  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pad = n => String(n).padStart(2, '0');
  const small = () => window.innerWidth < 600;

  /** Couleurs des axes selon le thème (mêmes valeurs que les graphiques existants). */
  function colors() {
    const dark = document.documentElement.dataset.theme === 'dark';
    return { grid: dark ? 'rgba(148,163,184,.14)' : 'rgba(15,23,42,.07)', tick: dark ? '#8da0c2' : '#64748b' };
  }

  // dates affichées dans le fuseau de l'utilisateur (EnviTime, js/auth.js)
  const label = ts => {
    const p = EnviTime.parts(ts);
    if (range === '30j') return pad(p.d) + '/' + pad(p.mo) + ' ' + pad(p.h) + 'h';
    if (range === '7j') return new Date(ts).toLocaleDateString(I.locale(), EnviTime.opts({ weekday: 'short' })) + ' ' + pad(p.h) + 'h';
    return pad(p.h) + ':' + pad(p.mi);
  };
  const fullDate = ts => new Date(ts).toLocaleString(I.locale(), EnviTime.opts({ weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }));
  const clock = ts => new Date(ts).toLocaleTimeString(I.locale(), EnviTime.opts({ hour: '2-digit', minute: '2-digit', second: '2-digit' }));

  /* ---------- États (chargement / erreur) : surcouche .chart-msg existante ---------- */
  function overlay(html) {
    IDS.forEach(id => {
      const box = document.getElementById(id).parentElement;
      let m = box.querySelector('.chart-msg');
      if (!html) { if (m) m.remove(); return; }
      if (!m) { m = document.createElement('div'); m.className = 'chart-msg'; box.appendChild(m); }
      m.innerHTML = html;
    });
  }
  const errBox = document.getElementById('chError');
  const updBox = document.getElementById('chUpdated');
  function showError(msg) {
    overlay(`<div>${esc(t('ch.unavailable'))}</div>`);
    errBox.hidden = false;
    errBox.innerHTML = `<svg class="ic" aria-hidden="true"><use href="#i-alert"/></svg><p>${esc(msg)}</p>` +
      `<button type="button" class="btn btn-sm" id="chRetry"><svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg><span>${esc(t('env.retry'))}</span></button>`;
    errBox.querySelector('#chRetry').addEventListener('click', () => refresh());
  }
  /** « Mis à jour à 14:32:05 · dernière mesure … » ou « connexion perdue ». */
  function renderUpdated() {
    if (!updBox) return;
    updBox.classList.toggle('stale', stale);
    if (stale) { updBox.textContent = t('ch.stale'); return; }
    if (!lastOk) { updBox.textContent = ''; return; }
    const last = data && data.length ? data[data.length - 1].t : null;
    updBox.textContent = t('ch.updated', { time: clock(lastOk), last: last ? fullDate(last) : '—' });
  }

  /* ---------- Options communes ---------- */
  function baseOpts(axes) {
    const c = colors();
    const o = {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      animation: D.settings().chartAnim === false ? false : { duration: 400 },
      plugins: {
        legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 8, padding: small() ? 10 : 16, color: c.tick, font: { size: small() ? 11 : 12 } } },
        tooltip: {
          padding: 10, cornerRadius: 10,
          callbacks: {
            title: items => (items[0] && items[0].chart.$ts ? fullDate(items[0].chart.$ts[items[0].dataIndex]) : items[0] ? items[0].label : ''),
            label: ctx => (ctx.parsed.y === null ? ` ${ctx.dataset.label} : —` : ` ${ctx.dataset.label} : ${ctx.parsed.y.toFixed(ctx.dataset.$dp ?? 1)} ${ctx.dataset.$unit}`)
          }
        }
      },
      scales: { x: { grid: { display: false }, ticks: { color: c.tick, maxTicksLimit: small() ? 4 : 8, maxRotation: 0, autoSkip: true } } }
    };
    axes.forEach(([id, title, extra]) => {
      o.scales[id] = { grid: { color: c.grid, display: id === 'y' }, ticks: { color: c.tick }, title: { display: true, text: title, color: c.tick }, ...extra };
    });
    return o;
  }
  const line = (lbl, vals, color, extra) => ({
    label: lbl, data: vals, borderColor: color, backgroundColor: color + '22', borderWidth: 2, spanGaps: false,
    pointRadius: vals.length > 40 ? 0 : 2, tension: D.settings().chartSmooth === false ? 0 : .35, ...extra
  });

  /** Crée le graphique, ou (inPlace) remplace seulement ses données : pas de clignotement ni de perte du survol. */
  function make(id, cfg, ts, inPlace) {
    const cv = document.getElementById(id);
    if (!cv) return;
    const cur = charts[id] || Chart.getChart(cv);
    if (inPlace && cur && cur.config.type === cfg.type && cur.data.datasets.length === cfg.data.datasets.length) {
      cur.data.labels = cfg.data.labels;
      cfg.data.datasets.forEach((ds, i) => { Object.assign(cur.data.datasets[i], { data: ds.data, label: ds.label, pointRadius: ds.pointRadius }); });
      cur.$ts = ts || null;
      cur.update('none');
      charts[id] = cur;
      return;
    }
    if (cur) cur.destroy();
    charts[id] = new Chart(cv, cfg);
    charts[id].$ts = ts || null;
  }

  /* ---------- Construction des six graphiques ---------- */
  function build(inPlace = false) {
    if (!data) return;
    const ts = data.map(p => p.t), labels = ts.map(label);
    const M = E.META, F = D.settings().tempUnit === 'F';
    // null conservé : un intervalle sans mesure reste un trou dans la courbe (aucune valeur inventée)
    const col = k => data.map(p => (p[k] === null || p[k] === undefined || !Number.isFinite(Number(p[k])) ? null : +E.fmt(k, Number(p[k]))));
    const tU = F ? '°F' : '°C';

    make('chTH', {
      type: 'line',
      data: {
        labels, datasets: [
          line(`${t('env.temp')} (${tU})`, col('temp'), M.temp.color, { yAxisID: 'y', $unit: tU, $dp: 1 }),
          line(`${t('env.hum')} (%)`, col('hum'), M.hum.color, { yAxisID: 'y1', $unit: '%', $dp: 0 })
        ]
      },
      options: baseOpts([['y', tU, { position: 'left' }], ['y1', '%', { position: 'right', suggestedMin: 0, suggestedMax: 100 }]])
    }, ts, inPlace);

    const aU = t('env.aqiUnit');
    make('chAqi', {
      type: 'line',
      data: { labels, datasets: [line(t('ch.aqiLegend'), col('aqi'), M.aqi.color, { fill: true, $unit: aU, $dp: 0 })] },
      options: baseOpts([['y', aU, { suggestedMin: 0 }]])
    }, ts, inPlace);

    make('chWind', {
      type: 'line',
      data: { labels, datasets: [line(`${t('env.wind')} (km/h)`, col('wind'), M.wind.color, { fill: true, $unit: 'km/h', $dp: 1 })] },
      options: baseOpts([['y', 'km/h', { suggestedMin: 0 }]])
    }, ts, inPlace);

    // Direction : part des mesures (%) dans chaque secteur de la rose des vents
    const counts = E.SECTORS.map(() => 0);
    data.forEach(p => { if (p.dir !== null && Number.isFinite(Number(p.dir))) counts[E.SECTORS.indexOf(E.sectorOf(Number(p.dir)))]++; });
    const total = counts.reduce((s, x) => s + x, 0) || 1;
    const dirOpts = baseOpts([['y', '%', { suggestedMin: 0, suggestedMax: 50 }]]);
    dirOpts.interaction = { mode: 'nearest', intersect: true };
    dirOpts.plugins.tooltip.callbacks.title = items => (items[0] ? `${items[0].label}` : '');
    dirOpts.plugins.tooltip.callbacks.label = ctx => ` ${t('ch.dirTip', { v: ctx.parsed.y.toFixed(0) })}`;
    make('chDir', {
      type: 'bar',
      data: {
        labels: E.SECTORS.map(s => t('env.c.' + s)),
        datasets: [{ label: t('ch.dirLegend'), data: counts.map(n => +(n / total * 100).toFixed(1)), backgroundColor: M.dir.color, borderRadius: 6, $unit: '%', $dp: 0 }]
      },
      options: dirOpts
    }, null, inPlace);

    const rainOpts = baseOpts([['y', 'mm', { suggestedMin: 0, suggestedMax: 2 }]]);
    make('chRain', {
      type: 'bar',
      data: { labels, datasets: [{ label: t('ch.rainLegend'), data: col('rain'), backgroundColor: M.rain.color, borderRadius: 4, $unit: 'mm', $dp: 1 }] },
      options: rainOpts
    }, ts, inPlace);

    make('chPress', {
      type: 'line',
      data: { labels, datasets: [line(t('ch.pressLegend'), col('press'), M.press.color, { $unit: 'hPa', $dp: 1 })] },
      options: baseOpts([['y', 'hPa', {}]])
    }, ts, inPlace);

    document.getElementById('chSim').hidden = !data.simulated;
  }

  /* ---------- Chargement ---------- */
  /** silent : actualisation automatique (pas d'écran de chargement ; en cas d'échec, les courbes restent). */
  function refresh({ silent = false } = {}) {
    const id = ++req;
    if (typeof Chart === 'undefined') { showError(t('ch.noLib')); return Promise.resolve(); }
    if (!silent) { errBox.hidden = true; overlay(`<div><div class="spinner"></div>${esc(t('ch.loading'))}</div>`); }
    // 24 h / 7 j / 30 j : réponse d'EnviData réutilisée si elle a moins de 55 s ; 1 h / 6 h : requête dédiée
    return E.history(range, silent ? 55000 : 5000).then(rows => {
      if (id !== req) return;
      lastOk = Date.now(); stale = false;
      if (!rows.length) { data = null; sig = ''; overlay(`<div>${esc(t('env.panelEmpty'))}</div>`); renderUpdated(); return; }
      const s = range + '|' + rows.length + '|' + JSON.stringify(rows[rows.length - 1]) + '|' + JSON.stringify(rows[0]);
      const changed = s !== sig || !silent || !errBox.hidden;
      data = rows; data.simulated = !D.CONFIG.USE_API; sig = s;
      errBox.hidden = true; overlay(null);
      if (changed) build(silent && Object.keys(charts).length > 0);
      renderUpdated();
    }).catch(err => {
      if (id !== req) return;
      console.warn('[graphiques] chargement impossible :', err);
      if (silent && data) { stale = true; renderUpdated(); return; }   // on garde les dernières courbes
      data = null; sig = '';
      showError(D.CONFIG.USE_API ? t('ch.errorApi') : t('ch.error'));
    });
  }

  /* ---------- Filtre temporel ---------- */
  section.querySelectorAll('input[name="chRange"]').forEach(inp => {
    inp.checked = inp.value === range;
    inp.addEventListener('change', () => {
      if (!inp.checked) return;
      range = inp.value; sig = '';
      try { localStorage.setItem(LS_RANGE, range); } catch { /* stockage indisponible */ }
      refresh();
    });
  });

  // Langue et thème : reconstruction à partir des données déjà chargées
  I.onChange(() => { if (data) { build(); renderUpdated(); } else if (!errBox.hidden) refresh(); });
  new MutationObserver(() => { if (data) build(); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  /* ---------- Actualisation automatique (mode API) et reconnexion ---------- */
  if (D.CONFIG.USE_API) {
    setInterval(() => { if (!document.hidden) refresh({ silent: true }); }, AUTO_MS);
    const resume = () => { if (!document.hidden && Date.now() - lastOk > AUTO_MS) refresh({ silent: true }); };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('online', resume);
    setInterval(renderUpdated, 30000); // libellé « dernière mesure » à jour même sans nouvelle donnée
  }

  refresh();
  return { refresh, range: () => range, charts };
})();
