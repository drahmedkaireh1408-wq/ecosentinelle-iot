/* =========================================================
   ÉcoSentinelle IoT – Prévisions environnementales (phase 2)
   Horizons : 1 h, 6 h, 24 h, 3 j, 7 j. Trois états : chargement, erreur, données.
   Le bandeau « Prévisions simulées » reste affiché en permanence (HTML statique).
   Dépend de : EnviI18n, EnviData, EnviEnv.
   ========================================================= */
const EnviForecast = (() => {
  'use strict';

  const I = EnviI18n, E = EnviEnv;
  const t = (k, v) => I.t(k, v);
  const grid = document.getElementById('fcGrid');
  const sel = document.getElementById('fcHorizon');
  const badge = document.getElementById('fcSim');
  if (!grid || !sel) return { refresh() {} };

  /** Écart minimal entre début et fin pour parler de hausse ou de baisse. */
  const TREND_MIN = { temp: .5, hum: 3, aqi: 3, wind: 2, rain: .2 };

  const ic = n => `<svg class="ic" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const val = (k, v) => (k === 'dir' ? `${t('env.c.' + E.sectorOf(v))} · ${E.fmt(k, v)}°` : `${E.fmt(k, v)} ${E.unit(k)}`);
  const fmtDate = ts => new Date(ts).toLocaleString(I.locale(), EnviTime.opts({ weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }));

  /** Tendance d'une série : 'up' | 'down' | 'flat'. */
  function trendOf(key, first, last) {
    const d = last - first;
    if (Math.abs(d) < TREND_MIN[key]) return 'flat';
    return d > 0 ? 'up' : 'down';
  }

  /** Mini-courbe SVG (pas de Chart.js ici : 6 petites courbes légères). */
  function spark(vals, color) {
    const min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
    const pts = vals.map((v, i) => `${(i / (vals.length - 1) * 100).toFixed(1)},${(28 - (v - min) / span * 24).toFixed(1)}`).join(' ');
    return `<svg class="fc-spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
  }

  function card(key, fc, cur) {
    const m = E.META[key];
    const vals = fc.points.map(p => Number(p[key])).filter(Number.isFinite);
    if (!vals.length) return '';
    const first = Number.isFinite(cur) ? cur : vals[0], last = vals[vals.length - 1];
    let trend, main, extra;
    if (key === 'dir') {
      const a = E.sectorOf(first), b = E.sectorOf(last);
      trend = a === b ? 'flat' : 'turn';
      main = `${t('env.c.' + a)} → ${t('env.c.' + b)}`;
      extra = `<span>${esc(t('fc.end'))} : <b>${esc(val(key, last))}</b></span>`;
    } else {
      trend = trendOf(key, first, last);
      main = `${E.fmt(key, first)} → ${E.fmt(key, last)} <small>${esc(E.unit(key))}</small>`;
      extra = key === 'rain'
        ? `<span>${esc(t('fc.peak'))} : <b>${esc(val(key, Math.max(...vals)))}</b></span><span>${esc(t('fc.total'))} : <b>${vals.reduce((s, x) => s + x, 0).toFixed(1)} mm</b></span>`
        : `<span>${esc(t('env.min'))} : <b>${esc(val(key, Math.min(...vals)))}</b></span><span>${esc(t('env.max'))} : <b>${esc(val(key, Math.max(...vals)))}</b></span>`;
    }
    const arrow = { up: '↗', down: '↘', flat: '→', turn: '↻' }[trend];
    return `
      <article class="fc-card" style="--c:${m.color}">
        <div class="fc-top"><span class="env-ic">${ic(m.icon)}</span><h3>${esc(t('env.' + key))}</h3></div>
        <p class="fc-main">${main}</p>
        <p class="fc-trend ${trend}"><span aria-hidden="true">${arrow}</span> ${esc(t('fc.t.' + trend))}</p>
        ${key === 'dir' ? '' : spark(vals, m.color)}
        <div class="fc-extra">${extra}</div>
      </article>`;
  }

  let req = 0, last = null;

  function renderLoading() {
    grid.setAttribute('aria-busy', 'true');
    grid.innerHTML = E.KEYS.map(() => '<div class="env-card env-skel" aria-hidden="true"><i></i><i></i><i></i></div>').join('') +
      `<p class="env-state" role="status">${esc(t('fc.loading'))}</p>`;
  }
  function renderError() {
    grid.removeAttribute('aria-busy');
    const msg = EnviData.CONFIG.USE_API ? t('fc.errorApi') : t('fc.error');
    grid.innerHTML = `<div class="env-state err" role="alert">${ic('alert')}<p>${esc(msg)}</p>` +
      `<button type="button" class="btn btn-sm" id="fcRetry">${ic('refresh')}<span>${esc(t('env.retry'))}</span></button></div>`;
    grid.querySelector('#fcRetry').addEventListener('click', refresh);
  }
  function renderData(fc) {
    grid.removeAttribute('aria-busy');
    const snap = E.current();
    const end = fc.points[fc.points.length - 1];
    grid.innerHTML = E.KEYS.map(k => card(k, fc, snap ? snap[k] : undefined)).join('') +
      `<p class="fc-foot muted">${esc(t('fc.until', { d: fmtDate(end.t) }))}</p>`;
    if (badge) badge.hidden = !fc.simulated;
  }

  /** Charge la prévision de l'horizon choisi ; ignore les réponses arrivées après un nouveau choix. */
  function refresh() {
    const id = ++req, h = sel.value;
    last = null;
    renderLoading();
    return E.forecast(h).then(fc => {
      if (id !== req) return;
      if (!fc.points || !fc.points.length) throw new Error('Prévision vide');
      last = fc; renderData(fc);
    }).catch(err => {
      if (id !== req) return;
      console.warn('[prévisions] chargement impossible :', err);
      last = null; renderError();
    });
  }

  sel.addEventListener('change', refresh);
  I.onChange(() => {
    if (last) renderData(last);
    else if (grid.hasAttribute('aria-busy')) renderLoading();
    else renderError();
  });
  refresh();

  return { refresh, current: () => last };
})();
