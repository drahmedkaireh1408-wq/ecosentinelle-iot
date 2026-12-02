/* =========================================================
   ÉcoSentinelle IoT – Cartes environnementales (phase 1)
   Trois états : chargement, erreur, données affichées.
   Dépend de : EnviI18n, EnviData, EnviEnv.
   ========================================================= */
const EnviCards = (() => {
  'use strict';

  const I = EnviI18n, D = EnviData, E = EnviEnv;
  const t = (k, v) => I.t(k, v);
  const grid = document.getElementById('envGrid');
  if (!grid) return { refresh() {} };

  const isF = () => D.settings().tempUnit === 'F';
  const cToF = c => c * 9 / 5 + 32;

  /** Définition des six cartes. fmt(v) → texte de la valeur ; unit() → unité affichée. */
  const DEFS = [
    { key: 'temp', icon: 'thermo', color: '#ef4444', unit: () => (isF() ? '°F' : '°C'), val: v => (isF() ? cToF(v) : v).toFixed(1) },
    { key: 'hum', icon: 'drop', color: '#0ea5e9', unit: () => '%', val: v => Math.round(v) },
    { key: 'aqi', icon: 'cloud', color: '#7c3aed', unit: () => t('env.aqiUnit'), val: v => Math.round(v), note: 'env.aqiNote' },
    { key: 'wind', icon: 'wind', color: '#10b981', unit: () => 'km/h', val: v => v.toFixed(1) },
    { key: 'dir', icon: 'compass', color: '#f59e0b', unit: () => '°', val: v => Math.round(v), compass: true },
    { key: 'rain', icon: 'rain', color: '#2563eb', unit: () => t('env.rainUnit'), val: v => v.toFixed(1) },
    { key: 'press', icon: 'gauge', color: '#0f766e', unit: () => 'hPa', val: v => v.toFixed(1) }
  ];

  const ic = n => `<svg class="ic" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const fmtDate = ts => new Date(ts).toLocaleString(I.locale(), EnviTime.opts({ day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }));

  let status = 'loading'; // 'loading' | 'error' | 'ready'
  const open = new Set();   // cartes dont le panneau est ouvert (conservé entre les rendus)
  const panels = {};        // dernier état de chaque panneau : { state, data }

  /* ---------- Rendu des trois états ---------- */
  function renderLoading() {
    grid.removeAttribute('aria-busy');
    grid.setAttribute('aria-busy', 'true');
    grid.innerHTML = DEFS.map(() => '<div class="env-card env-skel" aria-hidden="true"><i></i><i></i><i></i></div>').join('') +
      `<p class="env-state" role="status">${esc(t('env.loading'))}</p>`;
  }
  function renderError() {
    grid.removeAttribute('aria-busy');
    const msg = D.CONFIG.USE_API ? t('env.errorApi') : t('env.error');
    grid.innerHTML = `<div class="env-state err" role="alert">${ic('alert')}<p>${esc(msg)}</p>` +
      `<button type="button" class="btn btn-sm" id="envRetry">${ic('refresh')}<span>${esc(t('env.retry'))}</span></button></div>`;
    grid.querySelector('#envRetry').addEventListener('click', start);
  }

  /** Construit la structure des cartes (une fois, puis à chaque changement de langue). */
  function buildCards() {
    grid.removeAttribute('aria-busy');
    grid.innerHTML = DEFS.map(d => `
      <article class="env-card" data-key="${d.key}" tabindex="0" role="button" aria-expanded="false" aria-controls="envp-${d.key}" style="--c:${d.color}">
        <div class="env-top">
          <span class="env-ic">${ic(d.icon)}</span>
          <div class="env-name"><h3>${esc(t('env.' + d.key))}</h3><small>${esc(t('env.s.' + d.key))}</small></div>
          <span class="sim-badge" data-sim title="${esc(t('env.simTitle'))}">${esc(t('env.sim'))}</span>
        </div>
        <div class="env-val"><b data-v>—</b><span data-u></span></div>
        ${d.note ? `<p class="env-note">${esc(t(d.note))}</p>` : ''}
        ${d.key === 'rain' ? '<p class="env-note" data-rx hidden></p>' : ''}
        <div class="env-meta">
          <span class="env-time"><small>${esc(t('env.lastMeasure'))}</small><time data-t>—</time></span>
          <span class="pill" data-s title="${esc(t('env.stateTitle'))}"></span>
        </div>
        <div class="env-panel" id="envp-${d.key}" hidden></div>
      </article>`).join('');
    grid.querySelectorAll('.env-card').forEach(card => {
      const key = card.dataset.key;
      card.addEventListener('click', e => { if (!e.target.closest('.env-panel')) toggle(key); });
      card.addEventListener('keydown', e => {
        if (e.target === card && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(key); }
      });
    });
    open.forEach(k => setOpen(k, true));
  }

  /** Met à jour les valeurs sans reconstruire le DOM (garde le focus et l'état des panneaux). */
  function updateValues(snap) {
    DEFS.forEach(d => {
      const card = grid.querySelector(`[data-key="${d.key}"]`);
      if (!card) return;
      const v = snap[d.key];
      const has = Number.isFinite(v);
      card.querySelector('[data-v]').textContent = has ? (d.compass ? `${t('env.c.' + E.sectorOf(v))} · ${d.val(v)}` : d.val(v)) : t('env.noValue');
      card.querySelector('[data-u]').textContent = has ? (d.compass ? '°' : d.unit()) : '';
      const rx = card.querySelector('[data-rx]');
      if (rx) { // pluie : intensité et dernière mesure, seulement si le serveur les a calculées
        const parts = [];
        if (Number.isFinite(snap.rainRate)) parts.push(t('env.rainRate', { v: snap.rainRate.toFixed(1) }));
        if (Number.isFinite(snap.rainInterval)) parts.push(t('env.rainInterval', { v: snap.rainInterval.toFixed(1) }));
        rx.textContent = parts.join(' · ');
        rx.hidden = !parts.length;
      }
      const time = card.querySelector('[data-t]');
      time.textContent = fmtDate(snap.t);
      time.dateTime = new Date(snap.t).toISOString();
      const on = E.sensorState(d.key) === 'online';
      const pill = card.querySelector('[data-s]');
      pill.className = 'pill ' + (on ? 'ok' : 'bad');
      pill.textContent = t(on ? 'env.online' : 'env.offline');
      pill.title = t('env.stateTitle') + (on ? '' : ' — ' + t('env.offlineHint'));
      card.querySelector('[data-sim]').hidden = !snap.simulated;
    });
    open.forEach(renderPanel);
  }

  /* ---------- Panneau de détail (minimum / maximum) ---------- */
  function setOpen(key, on) {
    const card = grid.querySelector(`[data-key="${key}"]`);
    if (!card) return;
    card.setAttribute('aria-expanded', String(on));
    card.classList.toggle('open', on);
    card.querySelector('.env-panel').hidden = !on;
    if (on) loadPanel(key);
  }
  function toggle(key) {
    if (open.has(key)) open.delete(key); else open.add(key);
    setOpen(key, open.has(key));
  }

  /** Charge les statistiques une fois par ouverture (promesse), puis affiche. */
  function loadPanel(key) {
    panels[key] = { state: 'loading' };
    renderPanel(key);
    E.stats(key).then(data => { panels[key] = { state: data ? 'ready' : 'empty', data }; })
      .catch(() => { panels[key] = { state: 'error' }; })
      .finally(() => { if (open.has(key)) renderPanel(key); });
  }

  function renderPanel(key) {
    const d = DEFS.find(x => x.key === key);
    const el = document.getElementById('envp-' + key);
    const p = panels[key];
    if (!el || !p) return;
    const fmt = v => (d.compass ? `${t('env.c.' + E.sectorOf(v))} · ${d.val(v)}°` : `${d.val(v)} ${d.unit()}`);
    let body;
    if (p.state === 'loading') body = `<p class="muted">${esc(t('env.panelLoading'))}</p>`;
    else if (p.state === 'error') body = `<p class="env-perr">${esc(t('env.panelError'))}</p>`;
    else if (p.state === 'empty') body = `<p class="muted">${esc(t('env.panelEmpty'))}</p>`;
    else {
      const s = p.data;
      const rows = s.dominant !== undefined
        ? [[t('env.dominant'), `${t('env.c.' + s.dominant)}`]]
        : [[t('env.min'), fmt(s.min)], [t('env.max'), fmt(s.max)]];
      if (s.total !== undefined) rows.push([t('env.total24'), `${s.total.toFixed(1)} mm`]);
      body = `<dl>${rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>`;
    }
    el.innerHTML = `<h4>${esc(t('env.details'))} <small>${esc(t('env.period24'))}</small></h4>${body}`;
  }

  /* ---------- Chargement et cycle de vie ---------- */
  function start() {
    status = 'loading'; renderLoading();
    return E.load().then(snap => { status = 'ready'; buildCards(); updateValues(snap); })
      .catch(err => {
        console.warn('[env] chargement impossible :', err);
        status = 'error';
        renderError();
      });
  }

  E.onUpdate(snap => { if (status === 'ready') updateValues(snap); });
  I.onChange(() => {
    if (status === 'ready') { buildCards(); updateValues(E.current()); } else if (status === 'error') renderError();
    else renderLoading();
  });
  start();

  return { refresh: start, status: () => status };
})();
