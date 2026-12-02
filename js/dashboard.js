/* =========================================================
   ÉcoSentinelle IoT – Logique du dashboard
   ========================================================= */
(async () => {
  'use strict';

  await EnviAuth.ready; // session lue auprès du serveur
  const session0 = EnviAuth.requireSession();
  if (!session0) return;

  const D = EnviData;
  const I = EnviI18n;
  const t = (k, v) => I.t(k, v);
  const loc = () => I.locale();
  const toast = EnviUI.toast;
  const esc = EnviUI.esc;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const pad = n => String(n).padStart(2, '0');
  const ic = (n, c = '') => `<svg class="ic ${c}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const initials = n => (n || '?').trim().split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase() || '?';
  const me = () => EnviAuth.getSession() || session0;
  const hasChart = () => typeof Chart !== 'undefined';
  const DAY = 864e5;

  /* Dates : instants UTC affichés dans le fuseau de l'utilisateur (profil, sinon navigateur) — voir EnviTime */
  const TP = ts => EnviTime.parts(ts);
  const TZ = o => EnviTime.opts(o);
  const fmtD = ts => { const p = TP(ts); return `${pad(p.d)}/${pad(p.mo)}/${p.y}`; };
  const fmtDT = ts => { const p = TP(ts); return `${pad(p.d)}/${pad(p.mo)}/${p.y} ${pad(p.h)}:${pad(p.mi)}`; };
  const fmtHM = ts => { const p = TP(ts); return `${pad(p.h)}:${pad(p.mi)}`; };
  const fmtHMS = ts => { const p = TP(ts); return `${pad(p.h)}:${pad(p.mi)}:${pad(p.s)}`; };
  const isoDate = ts => { const p = TP(ts); return `${p.y}-${pad(p.mo)}-${pad(p.d)}`; };
  const ago = ts => {
    const m = Math.round((Date.now() - ts) / 60000);
    if (m < 1) return t('ago.now');
    if (m < 60) return t('ago.min', { n: m });
    const h = Math.round(m / 60);
    return h < 24 ? t('ago.h', { n: h }) : t('ago.d', { n: Math.round(h / 24) });
  };
  const roleLabel = r => ({ Administrateur: t('role.admin'), Utilisateur: t('role.user') }[r] || r);

  /* =====================================================
     Unités : les mesures d'origine restent en °C ; conversion uniquement à l'affichage
     ===================================================== */
  const isF = () => D.settings().tempUnit === 'F';
  const cToF = c => c * 9 / 5 + 32;
  const fToC = f => (f - 32) * 5 / 9;
  const UNIT = { temp: () => (isF() ? '°F' : '°C'), hum: () => '%', aqi: () => 'AQI', press: () => 'hPa',
    wind: () => 'km/h', rain: () => 'mm', dir: () => '°' };
  const DP = { temp: 1, hum: 0, aqi: 0, press: 0, wind: 1, rain: 1, dir: 0 };
  const conv = (k, v) => (k === 'temp' && isF() ? cToF(v) : v);
  const has = v => v !== null && v !== undefined && !Number.isNaN(v); // null = aucune mesure (mode API)
  const fmtNum = (k, v) => (has(v) ? conv(k, v).toFixed(DP[k]) : '—');
  const fmtVal = (k, v) => (has(v) ? `${fmtNum(k, v)} ${UNIT[k]()}` : '—');
  const fmtRaw = (v, unit = '') => (has(v) ? `${v}${unit}` : '—');
  const chartVal = (k, v) => (has(v) ? +conv(k, v).toFixed(DP[k]) : null); // null = trou dans la courbe

  /* =====================================================
     Fenêtre de confirmation (déconnexion, restauration)
     ===================================================== */
  let cfResolve = null;
  function confirmBox({ title, text, ok, danger }) {
    return new Promise(res => {
      cfResolve = res;
      $('#cfTitle').textContent = title; $('#cfText').textContent = text;
      const b = $('#cfOk'); b.textContent = ok; b.className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
      $('#confirmDlg').showModal();
    });
  }
  $('#cfOk').addEventListener('click', () => { const r = cfResolve; cfResolve = null; $('#confirmDlg').close(); if (r) r(true); });
  $('#confirmDlg').addEventListener('close', () => { const r = cfResolve; cfResolve = null; if (r) r(false); });

  /* =====================================================
     Thème
     ===================================================== */
  function applyTheme(th) {
    document.documentElement.dataset.theme = th;
    try { localStorage.setItem('envimonitor_theme', th); } catch { /* ignore */ }
    $('#themeBtn').innerHTML = ic(th === 'dark' ? 'sun' : 'moon');
    $$('input[name=theme]').forEach(r => { r.checked = r.value === th; });
    recolorCharts();
  }
  $('#themeBtn').addEventListener('click', () => applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
  $$('input[name=theme]').forEach(r => r.addEventListener('change', () => { if (r.checked) applyTheme(r.value); }));
  const applyCompact = () => document.body.classList.toggle('compact', !!D.settings().compact);

  /* =====================================================
     En-tête utilisateur
     ===================================================== */
  const fullUser = me;
  // photo personnelle (data URL) ou photo fournie par Google/Facebook (https) ; rien d'autre
  const safePhoto = p => (typeof p === 'string' && (/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(p) || /^https:\/\/[^\s"'()\\]+$/.test(p))) ? p : '';
  function setAvatar(el, name, photo) {
    el.style.backgroundImage = photo ? `url("${photo}")` : '';
    el.textContent = photo ? '' : initials(name);
    el.classList.toggle('has-photo', !!photo);
  }
  function renderUser() {
    const u = me();
    const photo = safePhoto(fullUser().photo);
    setAvatar($('#acctAvatar'), u.name, photo); setAvatar($('#acctMenuAvatar'), u.name, photo);
    $('#acctName').textContent = $('#acctMenuName').textContent = u.name;
    $('#acctEmail').textContent = $('#acctMenuEmail').textContent = u.email;
    // salutation selon l'heure locale de l'utilisateur (fuseau du profil), mise à jour automatiquement par js/clock.js
    $('#greeting').dataset.name = u.name.split(' ')[0];
    EnviClock.refresh();
  }
  /* Interface adaptée aux permissions du compte (le serveur refait le contrôle et répond 403 sinon) */
  const can = perm => EnviAuth.can(perm);
  const applyPerms = () => $$('[data-perm]').forEach(el => { el.hidden = !can(el.dataset.perm); });
  applyPerms();
  const apiReq = async (method, url, body) => { try { return await EnviAuth.request(method, url, body); } catch { return { status: 0, error: t('common.serverErr') }; } };

  /* Déconnexion : confirmation, puis mécanisme existant */
  async function logout() {
    setAcct(false); $$('.dropdown.open').forEach(d => d.classList.remove('open'));
    const ok = await confirmBox({ title: t('logout.title'), text: t('logout.text'), ok: t('logout.ok'), danger: true });
    if (!ok) return;
    await EnviAuth.logout(); location.replace('index.html');
  }
  $('#logoutBtn').addEventListener('click', logout);
  $('#setLogout').addEventListener('click', logout);

  /* =====================================================
     Carte « Compte utilisateur » (bas de la sidebar) + fenêtres profil / compte
     ===================================================== */
  const acctMenu = $('#acctMenu'), acctBtn = $('#acctBtn');
  function setAcct(open) { acctMenu.classList.toggle('open', open); acctBtn.setAttribute('aria-expanded', String(open)); }
  acctBtn.addEventListener('click', e => { e.stopPropagation(); setAcct(!acctMenu.classList.contains('open')); if (acctMenu.classList.contains('open')) $('.acct-item', acctMenu).focus(); });
  document.addEventListener('click', e => { if (!e.target.closest('#acct')) setAcct(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && acctMenu.classList.contains('open')) { setAcct(false); acctBtn.focus(); } });
  $('#acctLogout').addEventListener('click', logout);
  $$('dialog.modal').forEach(d => {
    $$('[data-close]', d).forEach(b => b.addEventListener('click', () => d.close()));
    d.addEventListener('click', e => { if (e.target === d) d.close(); });
  });

  /* ---- Mon profil ---- */
  const pDlg = $('#profileDlg');
  let pending; // undefined = inchangée · null = supprimée · 'data:…' = nouvelle photo
  const pmMsg = (m, ok) => { const el = $('#pmMsg'); el.className = 'form-msg ' + (ok ? 'ok' : 'err'); el.textContent = m; };
  function pmRender() {
    const photo = pending === undefined ? safePhoto(fullUser().photo) : (pending || '');
    setAvatar($('#pmAvatar'), $('#pmName').value || me().name, photo);
    $('#pmPickLbl').textContent = t(photo ? 'pm.replace' : 'pm.add');
    $('#pmRemove').hidden = !photo;
    $('#pmHint').textContent = t(pending !== undefined ? 'pm.preview' : 'pm.hint');
  }
  function openProfile() {
    setAcct(false); document.body.classList.remove('nav-open');
    pending = undefined; $('#pmFile').value = '';
    $('#pmName').value = me().name; $('#pmEmail').value = me().email; $('#pmMsg').textContent = '';
    pmRender(); pDlg.showModal();
  }
  $('#acctProfile').addEventListener('click', openProfile);
  $('#pmName').addEventListener('input', pmRender);
  $('#pmPick').addEventListener('click', () => $('#pmFile').click());
  $('#pmRemove').addEventListener('click', () => { pending = null; $('#pmFile').value = ''; $('#pmMsg').textContent = ''; pmRender(); });
  $('#pmFile').addEventListener('change', e => {
    const file = e.target.files[0]; if (!file) return;
    $('#pmMsg').textContent = '';
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return pmMsg(t('pm.errFormat'));
    if (file.size > 5 * 1024 * 1024) return pmMsg(t('pm.errSize'));
    const url = URL.createObjectURL(file), img = new Image();
    img.onload = () => {
      const S = 256, c = document.createElement('canvas'), m = Math.min(img.width, img.height);
      c.width = c.height = S;
      c.getContext('2d').drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, 0, 0, S, S);
      URL.revokeObjectURL(url);
      pending = c.toDataURL('image/jpeg', .85); pmRender();
    };
    img.onerror = () => { URL.revokeObjectURL(url); pmMsg(t('pm.errRead')); };
    img.src = url;
  });
  $('#pmSave').addEventListener('click', async () => {
    const name = $('#pmName').value.trim();
    if (name.length < 2) return pmMsg(t('pm.errName'));
    const patch = { name };
    if (pending !== undefined) patch.photo = pending || '';
    let r;
    try { r = await EnviAuth.updateProfile(patch); } catch { return pmMsg(t('common.serverErr')); }
    if (!r.ok) return pmMsg(r.error);
    renderUser(); pDlg.close(); toast(t('pm.saved'), 'ok');
  });

  /* ---- Paramètres du compte ---- */
  const aDlg = $('#accountDlg');
  const pwErr = (id, m) => { $('#' + id + '-err').textContent = m; $('#' + id).toggleAttribute('aria-invalid', !!m); };
  const pwMsg = (m, ok) => { const el = $('#pwMsg'); el.className = 'form-msg ' + (ok ? 'ok' : 'err'); el.textContent = m; };
  $('#acctSettings').addEventListener('click', () => {
    setAcct(false); document.body.classList.remove('nav-open');
    const u = fullUser(), social = !u.has_password;
    $('#amEmail').textContent = u.email; $('#amRole').textContent = roleLabel(u.role);
    const prov = u.provider || t('am.external');
    $('#amProvider').textContent = social ? prov.charAt(0).toUpperCase() + prov.slice(1) : t('am.emailPw');
    $('#amSince').textContent = u.created ? new Date(u.created).toLocaleDateString(loc(), TZ({ day: 'numeric', month: 'long', year: 'numeric' })) : '—';
    $('#amLastLogin').textContent = u.lastLogin
      ? `${new Date(u.lastLogin).toLocaleString(loc(), TZ({ day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' }))}`
      : t('am.never');
    $('#amTz').textContent = EnviTime.zone().replace(/_/g, ' ') + (u.timezone ? '' : ` (${t('am.tzBrowser')})`);
    $('#pwForm').hidden = !!social; $('#pwSocial').hidden = !social;
    $('#pwForm').reset(); ['pwCur', 'pwNew', 'pwNew2'].forEach(i => pwErr(i, '')); $('#pwMsg').textContent = '';
    aDlg.showModal();
  });
  $('#pwForm').addEventListener('submit', async e => {
    e.preventDefault();
    const cur = $('#pwCur').value, nw = $('#pwNew').value, nw2 = $('#pwNew2').value;
    ['pwCur', 'pwNew', 'pwNew2'].forEach(i => pwErr(i, '')); $('#pwMsg').textContent = '';
    let ok = true;
    if (!cur) { pwErr('pwCur', t('am.errCur')); ok = false; }
    if (nw.length < 8) { pwErr('pwNew', t('auth.err.min8')); ok = false; }
    else if (nw === cur) { pwErr('pwNew', t('am.errSame')); ok = false; }
    if (nw2 !== nw) { pwErr('pwNew2', t('auth.err.mismatch')); ok = false; }
    if (!ok) return;
    const btn = $('#pwSubmit'); btn.disabled = true; btn.classList.add('loading');
    let r;
    try { r = await EnviAuth.changePassword(cur, nw); } catch { r = { ok: false, error: t('am.errLater') }; }
    btn.disabled = false; btn.classList.remove('loading');
    if (!r.ok) { if (r.field === 'current') pwErr('pwCur', r.error); else pwMsg(r.error); return; }
    $('#pwForm').reset(); pwMsg(t('am.pwOk'), true); toast(t('am.pwToast'), 'ok');
  });

  /* =====================================================
     Menus déroulants
     ===================================================== */
  function toggleDD(btn, panel) {
    const open = !panel.classList.contains('open');
    $$('.dropdown.open').forEach(d => d.classList.remove('open'));
    $$('[aria-expanded="true"]').forEach(b => b.setAttribute('aria-expanded', 'false'));
    if (open) { panel.classList.add('open'); btn.setAttribute('aria-expanded', 'true'); }
  }
  $('#bellBtn').addEventListener('click', e => { e.stopPropagation(); toggleDD($('#bellBtn'), $('#notifPanel')); });
  document.addEventListener('click', e => { if (!e.target.closest('.dd-wrap')) $$('.dropdown.open').forEach(d => d.classList.remove('open')); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { $$('.dropdown.open').forEach(d => d.classList.remove('open')); document.body.classList.remove('nav-open'); } });

  /* =====================================================
     Navigation entre les vues
     ===================================================== */
  const VIEWS = ['dashboard', 'realtime', 'history', 'stats', 'sensors', 'alerts', 'settings', 'users'];
  const inited = {};
  let currentView = 'dashboard';
  const isActive = name => $('#view-' + name).classList.contains('active');
  const setTitle = () => { document.title = t('nav.' + currentView) + ' · ÉcoSentinelle IoT'; };
  function showView(name) {
    // vue demandée par l'URL (#users…) sans la permission requise : retour au tableau de bord
    const VIEW_PERM = { users: 'users.manage', realtime: 'measures.view', history: 'history.view', stats: 'history.view',
      sensors: 'measures.view', alerts: 'notifications.view' };
    if (!VIEWS.includes(name) || (VIEW_PERM[name] && !can(VIEW_PERM[name]))) name = 'dashboard';
    currentView = name;
    $$('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + name));
    $$('.nav-item[data-view]').forEach(a => a.classList.toggle('active', a.dataset.view === name));
    if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
    document.body.classList.remove('nav-open');
    $$('.dropdown.open').forEach(d => d.classList.remove('open'));
    window.scrollTo({ top: 0 });
    if (name === 'realtime') { buildRT(); renderRT(); }
    if (name === 'history' && !inited.history) { inited.history = true; loadHist(); }
    if (name === 'stats') renderStats();
    if (name === 'sensors') renderSensors();
    if (name === 'alerts') renderAlertList();
    if (name === 'users') renderUsers();
    if (name === 'sensors' && can('stations.manage')) renderStationAdmin();
    if (name === 'settings') { loadServerThresholds(); if (can('settings.manage')) loadAppSettings(); }
    if (name === 'settings') fillProfile();
    setTitle();
  }
  document.addEventListener('click', e => {
    const a = e.target.closest('a[data-view]');
    if (a) { e.preventDefault(); showView(a.dataset.view); }
  });
  window.addEventListener('hashchange', () => showView(location.hash.slice(1)));
  $('#menuBtn').addEventListener('click', () => document.body.classList.toggle('nav-open'));
  $('#overlay').addEventListener('click', () => document.body.classList.remove('nav-open'));
  $('#alertThrBtn').addEventListener('click', e => {
    e.preventDefault(); showView('settings');
    $('#thrCard').scrollIntoView({ block: 'start' }); $('#s-tempMax').focus({ preventScroll: true });
  });

  /* =====================================================
     Horloge + heures du monde (heure réelle de l'appareil)
     ===================================================== */
  function tickClock() {
    const n = new Date();
    let d = n.toLocaleDateString(loc(), TZ({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }));
    d = d.charAt(0).toUpperCase() + d.slice(1);
    $('#dateLabel').textContent = d;
    $('#timeLabel').textContent = n.toLocaleTimeString(loc(), TZ());
    const chip = $('.clock-chip'), title = `${t('top.clockTitle')} · ${EnviTime.zone().replace(/_/g, ' ')}`;
    if (chip && chip.title !== title) chip.title = title;
    $$('#worldClocks [data-tz]').forEach(el => {
      const tz = el.dataset.tz;
      el.querySelector('.wc-time').textContent = n.toLocaleTimeString(loc(), { timeZone: tz, hour: '2-digit', minute: '2-digit' });
      const h = Number(n.toLocaleString('en-GB', { timeZone: tz, hour: '2-digit', hour12: false })) % 24;
      el.querySelector('.wc-day').textContent = t(h >= 6 && h < 19 ? 'wc.day' : 'wc.night');
    });
  }
  setInterval(tickClock, 1000);
  tickClock();

  /* =====================================================
     Périodes : 24 h, 7 j, 30 j ou personnalisée (données réellement disponibles uniquement)
     ===================================================== */
  const RANGE_KEYS = ['24h', '7j', '30j'];
  function period(id) {
    const v = $('#' + id).value;
    if (RANGE_KEYS.includes(v)) return { kind: v, data: D.series(v), title: t('range.' + v) };
    const f = $('#' + id + 'From').value, to = $('#' + id + 'To').value;
    if (!f || !to) return { kind: '7j', data: [], title: t('range.custom'), invalid: true };
    // bornes des jours choisis, interprétées dans le fuseau de l'utilisateur
    const [fy, fm, fd] = f.split('-').map(Number), [ty, tm, td] = to.split('-').map(Number);
    const from = EnviTime.fromLocal(fy, fm, fd), end = EnviTime.fromLocal(ty, tm, td, 23, 59, 59, 999);
    if (from > end) return { kind: '7j', data: [], title: t('range.custom'), invalid: true };
    const span = end - from;
    return { kind: span <= DAY ? '24h' : span <= 7 * DAY ? '7j' : '30j', data: D.seriesBetween(from, end), title: t('range.between', { from: fmtD(from), to: fmtD(end) }) };
  }
  function setupPeriod(id, onChange) {
    const sel = $('#' + id), box = $('#' + id + 'Custom'), from = $('#' + id + 'From'), to = $('#' + id + 'To');
    const now = Date.now();
    [from, to].forEach(i => { i.min = isoDate(now - 29 * DAY); i.max = isoDate(now); });
    from.value = isoDate(now - 2 * DAY); to.value = isoDate(now);
    const run = () => { if (sel.value === 'custom' && period(id).invalid) toast(t('range.invalid'), 'warn'); onChange(); };
    sel.addEventListener('change', () => { box.hidden = sel.value !== 'custom'; run(); });
    [from, to].forEach(i => i.addEventListener('change', run));
  }
  const setDisabled = (ids, off) => ids.forEach(id => { const b = document.getElementById(id); if (b) b.disabled = off; });

  /* =====================================================
     Graphiques
     ===================================================== */
  const charts = {};
  /* Les 7 grandeurs, chacune sur un axe adapté à son unité :
     y (gauche) = °C, %, AQI, km/h · y1 = hPa · yDir = ° (0-360) · yRain = mm */
  const SERIES = [
    { k: 'temp', color: '#ef4444' },
    { k: 'hum', color: '#2563eb' },
    { k: 'aqi', color: '#16a34a' },
    { k: 'press', color: '#7c3aed', axis: 'y1' },
    { k: 'wind', color: '#10b981' },
    { k: 'dir', color: '#f59e0b', axis: 'yDir' },
    { k: 'rain', color: '#0891b2', axis: 'yRain' }
  ];
  const seriesLabel = k => `${t('metric.' + k)} (${UNIT[k]()})`;
  /* Précipitations de l'historique : chaque point est le cumul (mm) de sa tranche (15 min sur 24 h, 1 h sur 7 j,
     6 h sur 30 j) ; la tranche est lue sur les horodatages réels, jamais supposée. */
  function stepOf(pts) {
    let m = Infinity;
    for (let i = 1; i < pts.length; i++) { const dt = pts[i].t - pts[i - 1].t; if (dt > 0 && dt < m) m = dt; }
    if (!Number.isFinite(m)) return '';
    const min = Math.round(m / 60000);
    return min < 60 ? `${min} min` : `${Math.round(min / 60)} h`;
  }
  const rainLabel = pts => { const s = stepOf(pts); return s ? t('chart.rainPer', { s }) : seriesLabel('rain'); };
  // direction : angle circulaire (359° voisin de 0°) -> points sans ligne, pour ne pas tracer de faux sauts
  const DIR_POINTS = { showLine: false, pointRadius: 2.5, pointHoverRadius: 5 };
  const dataset = (s, pts, extra) => ({
    $k: s.k, label: seriesLabel(s.k), yAxisID: s.axis || 'y',
    data: pts.map(p => chartVal(s.k, p[s.k])),
    borderColor: s.color, backgroundColor: s.color, ...extra, ...(s.k === 'dir' ? DIR_POINTS : {})
  });
  function chartColors() {
    const dark = document.documentElement.dataset.theme === 'dark';
    return { grid: dark ? 'rgba(148,163,184,.14)' : 'rgba(15,23,42,.07)', tick: dark ? '#8da0c2' : '#64748b', bg: dark ? '#111b30' : '#ffffff', text: dark ? '#e8eefc' : '#0f172a' };
  }
  /* Infobulles détaillées : date complète + valeur et unité de chaque mesure */
  const tipTitle = items => {
    const it = items[0]; if (!it) return '';
    const ts = it.chart.$ts && it.chart.$ts[it.dataIndex];
    return ts ? new Date(ts).toLocaleString(loc(), TZ({ weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })) : it.label;
  };
  const tipLabel = ctx => {
    const k = ctx.dataset.$k, dp = ctx.dataset.$dp !== undefined ? ctx.dataset.$dp : DP[k];
    if (k === 'dir') return ` ${t('metric.dir')} : ${Math.round(ctx.parsed.y)}° ${cardinal(ctx.parsed.y)}`;
    return ` ${t('metric.' + k)} : ${ctx.parsed.y.toFixed(dp)} ${UNIT[k]()}`;
  };
  function baseOpts(withPress = true) {
    const c = chartColors(), P = D.settings();
    const o = {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 8, padding: 18, color: c.tick } },
        tooltip: { padding: 10, cornerRadius: 10, callbacks: { title: tipTitle, label: tipLabel } }
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: c.tick, maxTicksLimit: window.innerWidth < 600 ? 4 : 9, maxRotation: 0 } },
        y: { suggestedMin: 0, suggestedMax: 100, grid: { color: c.grid }, ticks: { color: c.tick },
          title: { display: true, text: `${UNIT.temp()} · % · AQI · km/h`, color: c.tick } }
      }
    };
    if (withPress) {
      // axes de droite : pression, direction (0-360°) et précipitations, dans la couleur de leur courbe
      const side = (color, text, extra) => ({ position: 'right', grid: { drawOnChartArea: false }, ticks: { color }, title: { display: true, text, color }, ...extra });
      o.scales.y1 = side('#7c3aed', 'hPa');
      o.scales.yDir = side('#f59e0b', '°', { min: 0, max: 360, ticks: { color: '#f59e0b', stepSize: 90, callback: v => v + '°' } });
      o.scales.yRain = side('#0891b2', 'mm', { beginAtZero: true });
    }
    if (!P.chartAnim) o.animation = false;
    return o;
  }
  function recolorCharts() {
    if (!hasChart()) return;
    const c = chartColors();
    Object.values(charts).forEach(ch => {
      if (!ch) return;
      ['x', 'y'].forEach(a => { // axes de droite : couleur fixe de leur courbe
        const s = ch.options.scales && ch.options.scales[a];
        if (!s) return;
        s.ticks.color = c.tick;
        if (s.grid && s.grid.display !== false) s.grid.color = c.grid;
        if (s.title) s.title.color = c.tick;
      });
      if (ch.options.plugins.legend && ch.options.plugins.legend.labels) ch.options.plugins.legend.labels.color = c.tick;
      ch.update('none');
    });
  }
  function noChart(canvasId) {
    const box = document.getElementById(canvasId).parentElement;
    if (!box.querySelector('.chart-fallback')) box.insertAdjacentHTML('beforeend', `<div class="chart-fallback">${esc(t('chart.noLib'))}</div>`);
    document.getElementById(canvasId).style.display = 'none';
  }
  /* Indicateur de chargement / absence de données (le canvas n'est jamais modifié) */
  function chartMsg(canvasId, html) {
    const box = document.getElementById(canvasId).parentElement;
    let m = box.querySelector('.chart-msg');
    if (!html) { if (m) m.remove(); return; }
    if (!m) { m = document.createElement('div'); m.className = 'chart-msg'; box.appendChild(m); }
    m.innerHTML = html;
  }
  const showLoading = id => chartMsg(id, `<div><div class="spinner"></div>${esc(t('chart.loading'))}</div>`);
  const showEmpty = id => chartMsg(id, `<div>${esc(t('chart.noData'))}</div>`);
  const labelFor = (ts, kind) => {
    const d = new Date(ts);
    if (kind === '24h') return fmtHM(ts);
    const p = TP(ts);
    if (kind === '7j') return d.toLocaleDateString(loc(), TZ({ weekday: 'short' })) + ' ' + pad(p.h) + 'h';
    return `${pad(p.d)}/${pad(p.mo)}`;
  };

  let mainData = [], mainTok = 0;
  function buildMain() {
    const p = period('rangeSel');
    mainData = p.data;
    $('#mainTitle').textContent = t('chart.mainTitle', { range: p.title });
    setDisabled(['mainCsv'], !mainData.length);
    if (!hasChart()) { noChart('mainChart'); setDisabled(['mainPng'], true); return; }
    if (charts.main) { charts.main.destroy(); charts.main = null; }
    setDisabled(['mainPng'], true);
    if (!mainData.length) { showEmpty('mainChart'); return; }
    showLoading('mainChart');
    const tok = ++mainTok, data = mainData;
    setTimeout(() => {
      if (tok !== mainTok) return;
      chartMsg('mainChart', null);
      if (charts.main) charts.main.destroy();
      const P = D.settings();
      charts.main = new Chart($('#mainChart'), {
        type: 'line',
        data: {
          labels: data.map(x => labelFor(x.t, p.kind)),
          datasets: SERIES.map(s => dataset(s, data, { pointRadius: P.chartPoints && p.kind === '24h' ? 2.5 : 0, pointHoverRadius: 5, borderWidth: 2.2, tension: P.chartSmooth ? .4 : 0, ...(s.k === 'rain' ? { label: rainLabel(data) } : {}) }))
        },
        options: baseOpts()
      });
      charts.main.$ts = data.map(x => x.t);
      charts.main.$title = $('#mainTitle').textContent;
      setDisabled(['mainPng'], false);
    }, 40);
  }
  setupPeriod('rangeSel', buildMain);

  /* ---------- Temps réel ---------- */
  let rtPaused = false;
  // flux direct : les 7 grandeurs (précipitations = cumul de la dernière heure, axe « mm »)
  const RT_SERIES = SERIES;
  const rtLabel = k => (k === 'rain' ? t('csv.rainHour') : seriesLabel(k));
  function buildRT() {
    if (charts.rt) return;
    if (!hasChart()) { noChart('rtChart'); setDisabled(['rtPng'], true); return; }
    const live = D.live(), P = D.settings();
    const o = baseOpts(); o.animation = false;
    charts.rt = new Chart($('#rtChart'), {
      type: 'line',
      data: {
        labels: live.map(p => fmtHMS(p.t)),
        datasets: RT_SERIES.map(s => dataset(s, live, { pointRadius: 0, borderWidth: 2.2, tension: P.chartSmooth ? .35 : 0, label: rtLabel(s.k) }))
      },
      options: o
    });
    charts.rt.$ts = live.map(p => p.t);
    charts.rt.$title = t('rt.flow');
  }
  function updateRT() {
    if (!charts.rt || rtPaused) return;
    const live = D.live();
    charts.rt.data.labels = live.map(p => fmtHMS(p.t));
    charts.rt.$ts = live.map(p => p.t);
    charts.rt.data.datasets.forEach((ds, i) => { const k = RT_SERIES[i].k; ds.data = live.map(p => chartVal(k, p[k])); });
    charts.rt.update('none');
  }
  function rebuildRT() {
    if (charts.rt) { charts.rt.destroy(); charts.rt = null; }
    if (isActive('realtime')) { buildRT(); renderRT(); }
  }
  const RT = [
    { k: 'temp', min: 10, max: 50, c: '#ef4444', i: 'thermo' },
    { k: 'hum', min: 0, max: 100, c: '#2563eb', i: 'drop' },
    { k: 'aqi', min: 0, max: 200, c: '#16a34a', i: 'cloud' },
    { k: 'press', min: 980, max: 1040, c: '#7c3aed', i: 'gauge' },
    { k: 'wind', min: 0, max: 100, c: '#10b981', i: 'wind' },
    { k: 'dir', c: '#f59e0b', i: 'compass', compass: true },
    { k: 'rain', min: 0, max: 20, c: '#0891b2', i: 'rain' }   // /api/current : cumul (mm) de la dernière heure
  ];
  const rtUnit = k => (k === 'rain' ? t('env.rainUnit') : UNIT[k]());
  // direction : boussole (aiguille orientée vers la provenance du vent), jamais une barre de progression
  const rtCompass = v => `<svg class="rt-compass" viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="21"/>
    <text x="24" y="10">N</text><g${has(v) ? ` style="transform:rotate(${Math.round(v)}deg)"` : ' opacity=".25"'}><path d="M24 12 L28 25 L24 23 L20 25Z"/><path class="tail" d="M24 36 L28 25 L24 23 L20 25Z"/></g></svg>`;
  function renderRT() {
    const c = D.current();
    $('#rtTiles').innerHTML = RT.map(r => {
      const v = c[r.k];
      const head = `<div class="rt-top"><span class="rt-ic">${ic(r.i)}</span><span>${t('metric.' + r.k)}</span></div>`;
      if (r.compass) {
        const card = has(v) && typeof EnviEnv !== 'undefined' ? ` · ${t('env.c.' + EnviEnv.sectorOf(v))}` : '';
        return `<div class="card" style="--c:${r.c}">${head}<div class="rt-dir"><div class="rt-val">${fmtNum('dir', v)}${has(v) ? `°<small>${card.replace(' · ', '')}</small>` : ''}</div>${rtCompass(v)}</div></div>`;
      }
      const pct = has(v) ? Math.max(0, Math.min(100, (v - r.min) / (r.max - r.min) * 100)) : 0; // calculé sur la valeur d'origine
      return `<div class="card" style="--c:${r.c}">${head}<div class="rt-val">${fmtNum(r.k, v)}${has(v) ? `<small>${esc(rtUnit(r.k))}</small>` : ''}</div><div class="bar"><i style="width:${pct}%"></i></div></div>`;
    }).join('');
  }
  const renderRtToggle = () => { $('#rtToggle').innerHTML = `${ic(rtPaused ? 'play' : 'pause')}<span>${t(rtPaused ? 'rt.resume' : 'rt.pause')}</span>`; };
  $('#rtToggle').addEventListener('click', () => {
    rtPaused = !rtPaused;
    renderRtToggle();
    toast(t(rtPaused ? 'rt.paused' : 'rt.resumed'), 'info');
  });

  /* =====================================================
     Exports CSV (valeurs d'origine, UTF-8) et PNG (copie haute résolution)
     ===================================================== */
  function download(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }
  /* Historique complet (full) : 9 colonnes, dates dans le fuseau affiché, virgule décimale en français
     (Excel avec séparateur « ; »). Températures toujours en °C (valeurs d'origine de MySQL). */
  const HIST_CSV = ['temp', 'hum', 'aqi', 'press', 'wind', 'dir', 'rain'];
  function exportCSV(rows, scope, full = false, heads = {}) {
    if (!rows || !rows.length) { toast(t('export.noData'), 'warn', t('export.errTitle')); return; }
    try {
      let lines;
      if (full) {
        const comma = /^fr/i.test(loc());
        const cell = v => (has(v) ? (comma ? String(v).replace('.', ',') : String(v)) : ''); // vide : aucune mesure
        const head = [t('csv.datetime', { tz: EnviTime.zone() }), ...HIST_CSV.map(k => heads[k] || t('csv.' + k)), t('csv.status')];
        lines = [head, ...rows.map(p => [`${fmtD(p.t)} ${fmtHMS(p.t)}`, ...HIST_CSV.map(k => cell(p[k])), t(D.status(p).key)])];
      } else {
        const cell = v => (has(v) ? v : ''); // cellule vide : aucune mesure
        lines = [[t('csv.date'), t('csv.time'), t('csv.temp'), t('csv.hum'), t('csv.aqi'), t('csv.press')],
          ...rows.map(p => [fmtD(p.t), fmtHMS(p.t), cell(p.temp), cell(p.hum), cell(p.aqi), cell(p.press)])];
      }
      const csv = lines.map(l => l.join(';')).join('\r\n');
      download(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }), `ecosentinelle-${scope}-${isoDate(Date.now())}.csv`);
      toast(t('export.csvOk', { n: rows.length }), 'ok', t('export.csvOkTitle'));
    } catch { toast(t('export.csvErr'), 'err', t('export.errTitle')); }
  }
  function exportPNG(chart, scope) {
    if (!hasChart() || !chart) { toast(t('export.pngNone'), 'warn', t('export.errTitle')); return; }
    let tmp, holder;
    try {
      const src = chart.canvas, w = src.clientWidth || 900, h = src.clientHeight || 400, col = chartColors();
      holder = document.createElement('div');
      holder.style.cssText = `position:fixed;left:-10000px;top:0;width:${w}px;height:${h + 40}px`;
      const cv = document.createElement('canvas'); cv.width = w; cv.height = h + 40; holder.appendChild(cv); document.body.appendChild(holder);
      const opts = chart.config.options;
      tmp = new Chart(cv, {
        type: chart.config.type,
        data: { labels: [...chart.data.labels], datasets: chart.data.datasets.map((d, i) => ({ ...d, data: [...d.data], hidden: !chart.isDatasetVisible(i) })) },
        options: { ...opts, responsive: false, animation: false, devicePixelRatio: 2,
          plugins: { ...opts.plugins, tooltip: { enabled: false }, title: { display: true, text: chart.$title || 'ÉcoSentinelle IoT', color: col.text, font: { size: 16, weight: '700' }, padding: { bottom: 12 } } } },
        plugins: [{ id: 'bg', beforeDraw: c => { const x = c.ctx; x.save(); x.fillStyle = col.bg; x.fillRect(0, 0, c.width, c.height); x.restore(); } }]
      });
      tmp.canvas.toBlob(blob => {
        if (!blob) { toast(t('export.pngErr'), 'err', t('export.errTitle')); return; }
        download(blob, `ecosentinelle-${scope}-${isoDate(Date.now())}.png`);
        toast(t('export.pngOk'), 'ok', t('export.pngOkTitle'));
      }, 'image/png');
    } catch { toast(t('export.pngErr'), 'err', t('export.errTitle')); }
    finally { setTimeout(() => { if (tmp) tmp.destroy(); if (holder) holder.remove(); }, 0); }
  }
  $('#mainCsv').addEventListener('click', () => exportCSV(mainData, 'mesures', true, { rain: rainLabel(mainData) }));
  $('#mainPng').addEventListener('click', () => exportPNG(charts.main, 'graphique'));
  $('#rtCsv').addEventListener('click', () => exportCSV(D.live(), 'temps-reel', true, { rain: t('csv.rainHour') }));
  $('#rtPng').addEventListener('click', () => exportPNG(charts.rt, 'temps-reel'));

  /* =====================================================
     Cartes KPI + tableau des dernières mesures + bandeau de seuils
     ===================================================== */
  const KPIS = [
    { k: 'temp', cls: 'k-red', icon: 'thermo', label: 'kpi.temp' },
    { k: 'hum', cls: 'k-blue', icon: 'drop', label: 'kpi.hum' },
    { k: 'aqi', cls: 'k-green', icon: 'cloud', label: 'kpi.aqi' },
    { k: 'press', cls: 'k-purple', icon: 'gauge', label: 'kpi.press' },
    { k: 'wind', cls: 'k-teal', icon: 'wind', label: 'kpi.wind' },
    { k: 'dir', cls: 'k-amber', icon: 'compass', label: 'kpi.dir', noSpark: true }, // angle : pas de mini-courbe (359° voisin de 0°)
    { k: 'rain', cls: 'k-cyan', icon: 'rain', label: 'kpi.rain' }                   // cumul de la dernière heure (/api/current)
  ];
  const cardinal = v => (typeof EnviEnv !== 'undefined' ? t('env.c.' + EnviEnv.sectorOf(v)) : '');
  function spark(all) {
    const vals = all.filter(has);
    if (vals.length < 2) return '';
    const w = 130, h = 36, min = Math.min(...vals), max = Math.max(...vals), r = (max - min) || 1;
    const pts = vals.map((v, i) => [i / (vals.length - 1) * w, h - 5 - ((v - min) / r) * (h - 10)]);
    const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><path d="${d} L${w} ${h} L0 ${h}Z" fill="#fff" opacity=".16"/><path d="${d}" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
  function renderKPIs() {
    const cur = D.current();
    const ref = D.series('24h');
    const base = ref[ref.length - 5] || {};
    const live = D.live();
    const hit = new Set(D.breaches(cur).map(b => b.metric));
    $('#kpiGrid').innerHTML = KPIS.map(k => {
      const v = cur[k.k];
      let sub;
      if (!has(v)) sub = `<span class="kpi-pill">${esc(t('common.none'))}</span>`;
      else if (k.k !== 'aqi' && !has(base[k.k])) sub = ''; // pas de valeur de référence : pas d'évolution affichée
      else if (k.k === 'temp') { const d = (v - base.temp) * (isF() ? 9 / 5 : 1); sub = `<span class="kpi-delta">${d >= 0 ? '▲ +' : '▼ '}${d.toFixed(1)} ${UNIT.temp()}</span>`; }
      else if (k.k === 'hum') { const d = Math.round(v - base.hum); sub = `<span class="kpi-delta">${d >= 0 ? '▲ +' : '▼ '}${d} %</span>`; }
      else if (k.k === 'aqi') sub = `<span class="kpi-pill">${t(D.aqiInfo(v).key)}</span>`;
      else if (k.k === 'dir') sub = `<span class="kpi-pill">${esc(cardinal(v))}</span>`;
      else if (k.k === 'rain') sub = `<span class="kpi-pill">${esc(t('kpi.lastHour'))}</span>`;
      else if (k.k === 'wind') { const d = v - base.wind; sub = `<span class="kpi-delta">${d >= 0 ? '▲ +' : '▼ '}${d.toFixed(1)} km/h</span>`; }
      else { const d = v - base.press; sub = `<span class="kpi-pill">${t(Math.abs(d) < 2 ? 'kpi.stable' : d > 0 ? 'kpi.up' : 'kpi.down')}</span>`; }
      return `<article class="kpi ${k.cls}${hit.has(k.k) ? ' breach' : ''}"><div class="kpi-ic">${ic(k.icon)}</div><div><div class="kpi-label">${t(k.label)}</div><div class="kpi-val">${k.k === 'dir' && has(v) ? `${Math.round(v)}°` : fmtVal(k.k, v)}</div>${sub}</div><div class="kpi-spark">${k.noSpark ? '' : spark(live.map(p => p[k.k]))}</div></article>`;
    }).join('');
    $('#syncLabel').textContent = !D.CONFIG.USE_API ? t('dash.lastAt', { time: fmtHMS(cur.t) })
      : cur.t ? t('dash.lastAtApi', { time: fmtDT(cur.t) }) : t('dash.noMeasure');
  }
  function renderRecent() {
    $('#recentTable').innerHTML = D.recent(5).map(p => {
      const i = D.aqiInfo(p.aqi);
      return `<tr><td>${fmtDT(p.t)}</td><td>${fmtVal('temp', p.temp)}</td><td>${fmtRaw(p.hum, ' %')}</td><td><span class="pill ${i.cls}">${fmtRaw(p.aqi)}</span></td><td>${fmtVal('press', p.press)}</td><td>${fmtVal('wind', p.wind)}</td><td>${has(p.dir) ? `${Math.round(p.dir)}° ${esc(cardinal(p.dir))}` : '—'}</td><td>${fmtVal('rain', p.rain)}</td><td><span class="pill ${i.cls}">${t(i.key)}</span></td></tr>`;
    }).join('');
  }
  /* Alerte visuelle si une mesure disponible dépasse un seuil configuré (calcul local) */
  function renderBanner() {
    const b = D.breaches(D.current()), el = $('#thrBanner');
    if (!b.length) { el.hidden = true; el.innerHTML = ''; return; }
    const crit = b.some(x => x.level === 'critical');
    el.className = 'thr-banner' + (crit ? ' critical' : '');
    el.innerHTML = `${ic(crit ? 'octagon' : 'alert')}<div><b>${esc(t('thr.title'))}</b><ul>${b.map(x => `<li>${esc(t('thr.' + x.metric, { value: fmtVal(x.metric, x.value), limit: fmtVal(x.metric, x.limit) }))} — <b style="display:inline">${esc(t('level.' + x.level))}</b></li>`).join('')}</ul><small>${esc(t(D.CONFIG.USE_API ? 'thr.server' : 'thr.local'))}</small></div>`;
    el.hidden = false;
  }

  /* =====================================================
     Conseils santé + suivi d'hydratation
     ===================================================== */
  const TIPS = [{ i: 'cup', k: 'tip.1' }, { i: 'wind', k: 'tip.2' }, { i: 'sun', k: 'tip.3' }, { i: 'clock', k: 'tip.4' }];
  let tipIdx = 0;
  function pickTip() {
    const c = D.current();
    if (has(c.temp) && c.temp >= 33) return { cls: 'hot', i: 'thermo', t: t('tip.hot.t'), x: t('tip.hot.x', { value: fmtVal('temp', c.temp) }) };
    if (has(c.aqi) && c.aqi > 100) return { cls: 'air', i: 'cloud', t: t('tip.air.t'), x: t('tip.air.x', { value: c.aqi }) };
    if (has(c.hum) && c.hum < 35) return { cls: 'dry', i: 'drop', t: t('tip.dry.t'), x: t('tip.dry.x', { value: c.hum }) };
    const tp = TIPS[tipIdx % TIPS.length];
    return { cls: '', i: tp.i, t: t(tp.k + '.t'), x: t(tp.k + '.x') };
  }
  function renderTip() {
    const tp = pickTip();
    $('#tipCard').className = 'card tip ' + tp.cls;
    $('#tipIcon').innerHTML = ic(tp.i);
    $('#tipTitle').textContent = tp.t;
    $('#tipText').textContent = tp.x;
  }
  $('#tipNext').addEventListener('click', () => { tipIdx++; renderTip(); });
  setInterval(() => { tipIdx++; renderTip(); }, 20000);

  const todayKey = () => `envimonitor_water_${isoDate(Date.now())}`; // « aujourd'hui » dans le fuseau de l'utilisateur
  const getWater = () => { try { return Number(localStorage.getItem(todayKey())) || 0; } catch { return 0; } };
  const setWater = n => { try { localStorage.setItem(todayKey(), String(n)); } catch { /* ignore */ } };
  function renderWater() {
    const n = getWater();
    $('#waterGlasses').innerHTML = Array.from({ length: 8 }, (_, i) => `<button type="button" class="glass ${i < n ? 'full' : ''}" data-i="${i}" aria-label="${esc(t('water.glass', { n: i + 1 }))}" aria-pressed="${i < n}">${ic('cup')}</button>`).join('');
    $('#waterCount').textContent = t('water.count', { n });
    $('#waterMsg').textContent = n >= 8 ? t('water.done') : t('water.ml', { ml: n * 250 });
  }
  $('#waterGlasses').addEventListener('click', e => {
    const b = e.target.closest('.glass'); if (!b) return;
    const i = Number(b.dataset.i), n = getWater();
    setWater(i + 1 === n ? i : i + 1);
    renderWater();
    if (getWater() === 8) toast(t('water.goal'), 'ok', t('water.goalTitle'));
  });

  let waterTimer;
  function scheduleWater() {
    clearInterval(waterTimer);
    const s = D.settings();
    if (!s.waterReminder) return;
    waterTimer = setInterval(waterReminder, s.waterEvery * 60000);
  }
  function waterReminder() {
    const c = D.current(), hot = has(c.temp) && c.temp >= 32;
    const a = D.addAlert('Info', 'Rappel santé : ' + (hot ? `Il fait ${c.temp.toFixed(1)} °C : buvez un verre d’eau.` : 'Pensez à boire un verre d’eau.'), 'water',
      { level: 'info', source: 'local', key: hot ? 'alert.waterHot' : 'alert.water', vars: hot ? { m: 'temp', v: c.temp } : undefined });
    if (D.settings().browserNotif && 'Notification' in window && Notification.permission === 'granted') {
      try { new Notification('ÉcoSentinelle IoT', { body: alertText(a), icon: 'assets/logo.svg' }); } catch { /* ignore */ }
    }
  }
  $('#waterTest').addEventListener('click', waterReminder);

  /* =====================================================
     Capteurs : un capteur n'est « En ligne » qu'avec une communication réelle confirmée
     ===================================================== */
  const stateBadge = st => `<span class="st ${st}"><i></i>${esc(t('state.' + st))}</span>`;
  function renderSensorMini() {
    $('#sensorMini').innerHTML = D.sensors.map(s => { const st = D.sensorState(s); return `<div class="sm"><span style="color:#2563eb">${ic(s.icon)}</span><b>${esc(t(s.key))}</b><div style="margin:4px 0">${stateBadge(st)}</div><small>${esc(s.id)}${st !== 'unavailable' && s.lastSeen ? ` · ${fmtHMS(s.lastSeen)}` : ''}</small></div>`; }).join('');
  }
  // Précipitations : /api/current renvoie le cumul de la dernière heure (mm) ; direction : degrés + orientation cardinale
  const sensorVal = (m, v) => {
    if (m === 'dir' && has(v)) return `${Math.round(v)}°` + (typeof EnviEnv !== 'undefined' ? ` · ${t('env.c.' + EnviEnv.sectorOf(v))}` : '');
    return fmtVal(m, v);
  };
  const sensorUnit = m => (m === 'rain' ? t('env.rainUnit') : UNIT[m]());
  // signal / batterie : valeur réelle seulement, jamais « null % » ; un module virtuel ne les transmet pas
  const isVirtual = s => /virtuel/i.test(s.model);
  const sensorPct = (online, v, s) => (isVirtual(s) || s.unregistered ? t('sensors.nap') // ni Wi-Fi ni batterie transmis
    : !online ? '—' : (v === null || v === undefined || v === '' ? t('sensors.nap') : v + ' %'));
  const sensorModel = s => (s.unregistered ? t('sensors.unregistered') : s.model);
  function renderSensors() {
    const c = D.current();
    $('#sensorGrid').innerHTML = D.sensors.map(s => {
      const st = D.sensorState(s), hasVal = st !== 'unavailable', online = st === 'online';
      return `
      <article class="card">
        <div class="sc-top"><span class="sc-ic">${ic(s.icon)}</span><div><b>${esc(t(s.key))}</b><small>${esc(sensorModel(s))}</small></div></div>
        <div class="sc-val">${hasVal ? sensorVal(s.metric, c[s.metric]) : '—'}</div>
        <div class="sc-meta">
          <div>${esc(t('sensors.type'))}<b>${esc(t('metric.' + s.metric))}</b></div>
          <div>${esc(t('sensors.unit'))}<b>${esc(sensorUnit(s.metric))}</b></div>
          <div>${esc(t('sensors.updated'))}<b>${hasVal && (s.lastSeen || c.t) ? fmtHMS(s.lastSeen || c.t) : '—'}</b></div>
          <div>${esc(t('sensors.state'))}${stateBadge(st)}</div>
          <div>${esc(t('sensors.module'))}<b>${esc(s.id)}</b></div>
          <div>${esc(t('sensors.signal'))}<b>${esc(sensorPct(online, s.signal, s))}</b></div>
          <div>${esc(t('sensors.battery'))}<b>${esc(sensorPct(online, s.battery, s))}</b></div>
        </div>
        ${isVirtual(s) || s.unregistered ? '' : `<button type="button" class="btn btn-ghost btn-sm" disabled title="${esc(t('sensors.restartOff'))}">${ic('refresh')}${esc(t('sensors.restart'))}</button>`}
      </article>`;
    }).join('');
  }

  /* =====================================================
     Gestion des stations et capteurs ESP32 (stations.manage / sensors.manage, revérifiées par le serveur)
     ===================================================== */
  const ST_METRICS = ['temp', 'hum', 'aqi', 'press', 'wind', 'dir', 'rain'];
  async function renderStationAdmin() {
    const r = await apiReq('GET', '/api/stations');
    const list = Array.isArray(r.data) ? r.data : [];
    const sensorsOk = can('sensors.manage');
    $('#stationTable').innerHTML = list.length ? list.map(s => `
      <tr data-st="${esc(s.id)}">
        <td><code>${esc(s.id)}</code></td>
        <td><input class="inp" data-f="name" value="${esc(s.name)}" maxlength="80" aria-label="${esc(t('st.name'))}"></td>
        <td><input class="inp" data-f="location" value="${esc(s.location || '')}" maxlength="120" aria-label="${esc(t('st.location'))}"></td>
        <td>${s.sensors.map(c => `<span class="pill info" style="margin:2px">${esc(t('st.m.' + c.metric))} · ${esc(c.model)}${sensorsOk
          ? ` <button type="button" class="link-btn" data-del-sensor="${c.id}" aria-label="${esc(t('st.delSensor'))}">×</button>` : ''}</span>`).join('') || '—'}
          ${sensorsOk ? `<div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap">
            <select class="sel" data-new-metric aria-label="${esc(t('st.metric'))}">${ST_METRICS.filter(m => !s.sensors.some(c => c.metric === m))
              .map(m => `<option value="${m}">${esc(t('st.m.' + m))}</option>`).join('')}</select>
            <input class="inp" data-new-model placeholder="DHT22" maxlength="40" style="max-width:110px" aria-label="${esc(t('st.model'))}">
            <button type="button" class="btn btn-ghost btn-sm" data-add-sensor>${ic('plus')}${esc(t('st.addSensor'))}</button></div>` : ''}</td>
        <td><button type="button" class="btn btn-ghost btn-sm" data-save-st>${esc(t('st.save'))}</button>
          <button type="button" class="btn btn-danger btn-sm" data-del-st>${ic('trash')}${esc(t('common.delete'))}</button></td>
      </tr>`).join('') : `<tr><td colspan="5" class="empty">${esc(t('st.none'))}</td></tr>`;
  }
  const stMsg = (text, ok, html = false) => { const m = $('#stMsg'); m.className = 'form-msg ' + (ok ? 'ok' : 'err'); m[html ? 'innerHTML' : 'textContent'] = text; };
  $('#stationForm').addEventListener('submit', async e => {
    e.preventDefault();
    const r = await apiReq('POST', '/api/stations', { id: $('#stId').value.trim(), name: $('#stName').value.trim(), location: $('#stLoc').value.trim() });
    if (r.status !== 201) { stMsg(r.error || t('common.serverErr'), false); return; }
    // clé du module affichée une seule fois : seule son empreinte est stockée sur le serveur
    stMsg(`${esc(t('st.created', { id: r.station.id }))}<br><code style="user-select:all">${esc(r.deviceKey)}</code>`, true, true);
    e.target.reset(); renderStationAdmin();
  });
  $('#stationTable').addEventListener('click', async e => {
    const row = e.target.closest('tr[data-st]'); if (!row) return;
    const id = row.dataset.st;
    let r;
    if (e.target.closest('[data-save-st]')) {
      r = await apiReq('PATCH', `/api/stations/${encodeURIComponent(id)}`, { name: $('[data-f=name]', row).value, location: $('[data-f=location]', row).value });
      toast(r.status === 200 ? t('st.saved') : (r.error || t('common.serverErr')), r.status === 200 ? 'ok' : 'err');
    } else if (e.target.closest('[data-del-st]')) {
      const ok = await confirmBox({ title: t('st.delTitle'), text: t('st.delText', { id }), ok: t('common.delete'), danger: true });
      if (!ok) return;
      r = await apiReq('DELETE', `/api/stations/${encodeURIComponent(id)}`);
      toast(r.status === 200 ? t('st.deleted') : (r.error || t('common.serverErr')), r.status === 200 ? 'ok' : 'err');
    } else if (e.target.closest('[data-add-sensor]')) {
      const metric = $('[data-new-metric]', row).value;
      r = await apiReq('POST', `/api/stations/${encodeURIComponent(id)}/sensors`,
        { metric, model: $('[data-new-model]', row).value.trim(), name: `${t('st.sensorOf')} ${t('st.m.' + metric)}` });
      toast(r.status === 201 ? t('st.sensorAdded') : (r.error || t('common.serverErr')), r.status === 201 ? 'ok' : 'err');
    } else if (e.target.closest('[data-del-sensor]')) {
      r = await apiReq('DELETE', `/api/sensors/${e.target.closest('[data-del-sensor]').dataset.delSensor}`);
      toast(r.status === 200 ? t('st.sensorDeleted') : (r.error || t('common.serverErr')), r.status === 200 ? 'ok' : 'err');
    } else return;
    renderStationAdmin();
  });

  /* =====================================================
     Alertes : niveaux Information / Attention / Critique, origine locale / exemple / capteur
     ===================================================== */
  let alertFilter = 'all';
  const LV = { info: { ic: 'info', pill: 'info' }, warning: { ic: 'alert', pill: 'warn' }, critical: { ic: 'octagon', pill: 'crit' } };
  function alertText(a) {
    if (!a.key) return a.title;
    const v = { ...(a.vars || {}) };
    if (v.m !== undefined && v.v !== undefined) v.value = fmtVal(v.m, v.v);
    return t(a.key, v);
  }
  /* État d'un incident serveur : active -> acknowledged (pris en charge) -> resolved */
  const ST = { active: 'crit', acknowledged: 'warn', resolved: 'ok' };
  const isOpen = a => a.status === 'active' || a.status === 'acknowledged';
  const alertActions = a => {
    if (!a.status || !can('alerts.manage') || !D.CONFIG.USE_API) return '';
    const sid = esc(String(a.id).replace(/^s/, ''));
    return (a.status === 'active' ? `<button type="button" class="btn btn-ghost btn-sm" data-act="ack" data-aid="${sid}">${ic('check')}${esc(t('alerts.ack'))}</button>` : '') +
      (isOpen(a) ? `<button type="button" class="btn btn-ghost btn-sm" data-act="resolve" data-aid="${sid}">${ic('check')}${esc(t('alerts.resolve'))}</button>` : '');
  };
  const alertRow = (a, full) => {
    const lv = LV[a.level] || LV.info;
    const st = a.status ? `<span class="pill ${ST[a.status] || 'info'}" title="${esc(a.resolvedAt ? t('alerts.resolvedAt', { d: fmtDT(a.resolvedAt) }) : '')}">${esc(t('alerts.st.' + a.status))}</span>` : '';
    return `
    <div class="alert-row ${a.read ? '' : 'unread'}" data-id="${esc(a.id)}">
      <span class="lv-ic ${esc(a.level)}">${ic(lv.ic)}</span>
      <div class="alert-main"><b>${esc(alertText(a))}</b><small>${ago(a.t)} · ${fmtDT(a.t)}${a.device ? ' · ' + esc(a.device) : ''}<span class="src ${esc(a.source)}">${esc(t('src.' + a.source))}</span></small></div>
      <div class="alert-actions"><span class="pill ${lv.pill}">${esc(t('level.' + a.level))}</span>${full ? st : ''}${full ? alertActions(a) : ''}${full && !a.read ? `<button type="button" class="btn btn-ghost btn-sm">${ic('check')}${esc(t('alerts.markRead'))}</button>` : ''}</div>
    </div>`;
  };
  function renderAlertMini() {
    const list = D.alerts().slice(0, 3);
    $('#alertMini').innerHTML = list.length ? list.map(a => alertRow(a)).join('') : `<p class="empty">${esc(t('alerts.none'))}</p>`;
  }
  function renderAlertSum() {
    const all = D.alerts(), n = l => all.filter(a => a.level === l).length;
    const box = (cls, icn, num, key) => `<div class="sum"><span class="lv-ic ${cls}">${ic(icn)}</span><div><b>${num}</b><small>${esc(t(key))}</small></div></div>`;
    $('#alertSum').innerHTML = box('unread', 'bell', D.unread(), 'alerts.f.unread') + box('info', 'info', n('info'), 'level.info') + box('warning', 'alert', n('warning'), 'level.warning') + box('critical', 'octagon', n('critical'), 'level.critical');
  }
  function renderAlertList() {
    let list = D.alerts();
    if (alertFilter === 'unread') list = list.filter(a => !a.read);
    else if (alertFilter === 'open') list = list.filter(isOpen);
    else if (alertFilter === 'resolved') list = list.filter(a => a.status === 'resolved');
    else if (alertFilter !== 'all') list = list.filter(a => a.level === alertFilter);
    $('#alertList').innerHTML = list.length ? list.map(a => alertRow(a, true)).join('') : `<p class="empty">${esc(t('alerts.noneCat'))}</p>`;
    renderAlertSum();
  }
  $('#alertFilters').addEventListener('click', e => {
    const b = e.target.closest('.chip-f'); if (!b) return;
    alertFilter = b.dataset.f;
    $$('#alertFilters .chip-f').forEach(x => x.classList.toggle('active', x === b));
    renderAlertList();
  });
  /* Acquitter / résoudre (administrateur : alerts.manage). Le serveur revérifie la permission. */
  $('#alertList').addEventListener('click', async e => {
    const b = e.target.closest('[data-act][data-aid]');
    if (!b) return;
    e.stopPropagation();
    b.disabled = true;
    const r = await apiReq('POST', `/api/alerts/${encodeURIComponent(b.dataset.aid)}/${b.dataset.act === 'ack' ? 'ack' : 'resolve'}`);
    if (r.status !== 200) { b.disabled = false; toast(r.error || t('common.serverErr'), 'err'); return; }
    toast(t(b.dataset.act === 'ack' ? 'alerts.acked' : 'alerts.resolvedOk'), 'ok');
    await D.refresh();
    refreshAlerts();
  });
  document.addEventListener('click', e => {
    const row = e.target.closest('.alert-row[data-id]');
    if (row) { D.markRead(row.dataset.id); refreshAlerts(); }
  });
  function renderNotifs() {
    const list = D.alerts().slice(0, 6);
    const col = { info: '#3b82f6', warning: '#f97316', critical: '#ef4444' };
    $('#notifList').innerHTML = list.length ? list.map(a => `
      <div class="notif ${a.read ? '' : 'unread'}" data-nid="${esc(a.id)}">
        <span style="width:10px;height:10px;border-radius:50%;margin-top:6px;flex-shrink:0;background:${col[a.level] || col.info}"></span>
        <div><b style="font-weight:600">${esc(alertText(a))}</b><small>${ago(a.t)} · ${esc(t('level.' + a.level))} · ${esc(t('src.' + a.source))}</small></div>
      </div>`).join('') : `<p class="notif-empty">${esc(t('alerts.noNotif'))}</p>`;
  }
  $('#notifList').addEventListener('click', e => {
    const n = e.target.closest('[data-nid]'); if (!n) return;
    D.markRead(n.dataset.nid); refreshAlerts();
  });
  function updateBadges() {
    const n = D.unread();
    const nb = $('#navAlertBadge'), bb = $('#bellBadge');
    nb.hidden = bb.hidden = n === 0;
    nb.textContent = bb.textContent = n > 99 ? '99+' : n;
  }
  function refreshAlerts() { updateBadges(); renderAlertMini(); renderAlertList(); renderNotifs(); }
  function readAll() { D.markAllRead(); refreshAlerts(); }
  $('#alertReadAll').addEventListener('click', readAll);
  $('#notifReadAll').addEventListener('click', readAll);

  D.onAlert(a => {
    refreshAlerts();
    const type = a.level === 'critical' ? 'err' : a.level === 'warning' ? 'warn' : 'info';
    toast(alertText(a), type, t(a.level === 'info' ? 'alerts.notif' : 'alerts.new'));
    const s = D.settings();
    if (s.browserNotif && a.level !== 'info' && 'Notification' in window && Notification.permission === 'granted' && document.hidden) {
      try { new Notification(t('alerts.browserTitle'), { body: alertText(a), icon: 'assets/logo.svg' }); } catch { /* ignore */ }
    }
  });

  /* =====================================================
     Historique + export CSV
     ===================================================== */
  let histRows = [], histData = [], histShown = 0;
  function histRow(p) {
    const s = D.status(p);
    // 7 grandeurs reçues de /api/history ; « — » si la grandeur n'a pas été mesurée (aucune valeur inventée)
    return `<tr><td>${fmtDT(p.t)}</td><td>${fmtVal('temp', p.temp)}</td><td>${fmtRaw(p.hum, ' %')}</td><td>${fmtRaw(p.aqi)}</td><td>${fmtRaw(p.press, ' hPa')}</td>` +
      `<td>${fmtVal('wind', p.wind)}</td><td>${fmtVal('dir', p.dir)}</td><td>${fmtVal('rain', p.rain)}</td><td><span class="pill ${s.cls}">${t(s.key)}</span></td></tr>`;
  }
  function loadHist() {
    histData = period('histRange').data;
    histRows = histData.slice().reverse();
    histShown = 0;
    $('#histBody').innerHTML = histRows.length ? '' : `<tr><td colspan="9" class="empty">${esc(t('chart.noData'))}</td></tr>`;
    setDisabled(['histExport'], !histRows.length);
    moreHist();
  }
  function moreHist() {
    const next = histRows.slice(histShown, histShown + 20);
    histShown += next.length;
    $('#histBody').insertAdjacentHTML('beforeend', next.map(histRow).join(''));
    $('#histCount').textContent = t('hist.count', { n: histShown, total: histRows.length });
    $('#histMore').hidden = histShown >= histRows.length;
  }
  setupPeriod('histRange', loadHist);
  $('#histMore').addEventListener('click', moreHist);
  $('#histExport').addEventListener('click', () => exportCSV(histData, 'historique', true));

  /* =====================================================
     Statistiques : min, max, moyenne, dernière valeur
     ===================================================== */
  let statData = [];
  function renderStats() {
    const p = period('statRange');
    const data = statData = p.data;
    setDisabled(['statCsv'], !data.length);
    const none = k => `<div class="card stat"><h4>${esc(t('metric.' + k))}</h4><div class="stat-avg">—</div><div class="stat-mm"><span>${esc(t('chart.noData'))}</span></div></div>`;
    $('#statCards').innerHTML = ['temp', 'hum', 'aqi', 'press', 'wind', 'dir', 'rain'].map(k => {
      if (!data.length) return none(k);
      const v = data.map(x => x[k]).filter(has); // seules les mesures réellement disponibles
      if (!v.length) return none(k);
      const last = v[v.length - 1];
      if (k === 'dir') {
        // moyenne circulaire (somme des vecteurs unitaires) : 350° et 10° donnent 0°, pas 180°
        const x = v.reduce((s, a) => s + Math.cos(a * Math.PI / 180), 0), y = v.reduce((s, a) => s + Math.sin(a * Math.PI / 180), 0);
        const mean = (Math.round(Math.atan2(y, x) * 180 / Math.PI) + 360) % 360, steady = Math.hypot(x, y) / v.length;
        const n = {}; v.forEach(a => { const c = cardinal(a); n[c] = (n[c] || 0) + 1; });
        const dom = Object.keys(n).sort((a, b) => n[b] - n[a])[0];
        const avgTxt = steady < 0.1 ? '—' : `${mean}° <small>${esc(cardinal(mean))}</small>`; // vent trop variable : pas de moyenne significative
        return `<div class="card stat"><h4>${esc(t('metric.dir'))} · ${esc(t('stats.circMean'))}</h4><div class="stat-avg">${avgTxt}</div><div class="stat-mm"><span>${esc(t('stats.dominant'))} <b>${esc(dom)} (${Math.round(n[dom] / v.length * 100)} %)</b></span></div><div class="stat-mm" style="margin-top:6px"><span>${esc(t('stats.last'))} <b>${Math.round(last)}° ${esc(cardinal(last))}</b></span></div></div>`;
      }
      const mn = Math.min(...v), mx = Math.max(...v);
      if (k === 'rain') {
        // chaque point = cumul de sa tranche : le cumul de la période est leur somme
        const total = v.reduce((a, b) => a + b, 0), step = stepOf(data);
        return `<div class="card stat"><h4>${esc(t('metric.rain'))} · ${esc(t('stats.total'))}</h4><div class="stat-avg">${fmtNum('rain', total)} <small>mm</small></div><div class="stat-mm"><span>${esc(t('stats.maxPer', { s: step }))} <b>${fmtNum('rain', mx)} mm</b></span></div><div class="stat-mm" style="margin-top:6px"><span>${esc(t('stats.lastPer', { s: step }))} <b>${fmtVal('rain', last)}</b></span></div></div>`;
      }
      const av = v.reduce((a, b) => a + b, 0) / v.length;
      return `<div class="card stat"><h4>${esc(t('metric.' + k))} · ${esc(t('stats.avg'))}</h4><div class="stat-avg">${fmtNum(k, av)} <small>${UNIT[k]()}</small></div><div class="stat-mm"><span>${esc(t('stats.min'))} <b>${fmtNum(k, mn)}</b></span><span>${esc(t('stats.max'))} <b>${fmtNum(k, mx)}</b></span></div><div class="stat-mm" style="margin-top:6px"><span>${esc(t('stats.last'))} <b>${fmtVal(k, last)}</b></span></div></div>`;
    }).join('');
    if (!hasChart()) { noChart('statChart'); setDisabled(['statPng'], true); return; }
    if (charts.stat) { charts.stat.destroy(); charts.stat = null; }
    if (!data.length) { showEmpty('statChart'); setDisabled(['statPng'], true); $('#statTitle').textContent = t('stats.byDay'); return; }
    chartMsg('statChart', null);
    const groups = new Map();
    data.forEach(x => {
      const d = TP(x.t);
      const key = p.kind === '24h' ? pad(Math.floor(d.h / 3) * 3) + 'h' : `${pad(d.d)}/${pad(d.mo)}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(x);
    });
    /* Barres groupées par jour (graphique d'origine) + vent, direction et précipitations.
       Axes adaptés, valeurs réelles : gauche = °C/%/AQI/km/h, droite = hPa, ° et mm.
       Précipitations : cumul de la tranche ; direction : moyenne circulaire (vecteurs unitaires). */
    const agg = (arr, k) => {
      const v = arr.map(x => x[k]).filter(has);
      if (!v.length) return null;
      if (k === 'rain') return +v.reduce((s, x) => s + x, 0).toFixed(2);
      if (k === 'dir') {
        const x = v.reduce((s, a) => s + Math.cos(a * Math.PI / 180), 0), y = v.reduce((s, a) => s + Math.sin(a * Math.PI / 180), 0);
        return Math.hypot(x, y) / v.length < 0.1 ? null : (Math.round(Math.atan2(y, x) * 180 / Math.PI) + 360) % 360; // vent trop variable : pas de moyenne
      }
      return +conv(k, v.reduce((s, x) => s + x, 0) / v.length).toFixed(1);
    };
    const keys = [...groups.keys()];
    $('#statTitle').textContent = `${t(p.kind === '24h' ? 'stats.by3h' : 'stats.byDay')} · ${p.title}`;
    const STAT_SERIES = SERIES;
    const o = baseOpts(true);
    o.scales.y1.beginAtZero = true; // barres : même base qu'avant pour la pression
    const rainLbl = t('chart.rainPer', { s: t(p.kind === '24h' ? 'stats.slot3h' : 'stats.slotDay') });
    charts.stat = new Chart($('#statChart'), {
      type: 'bar',
      data: {
        labels: keys,
        datasets: STAT_SERIES.map(s => ({ $k: s.k, $dp: s.k === 'rain' ? 2 : s.k === 'dir' ? 0 : 1, label: s.k === 'rain' ? rainLbl : seriesLabel(s.k), yAxisID: s.axis || 'y',
          data: keys.map(k => agg(groups.get(k), s.k)), backgroundColor: s.color, borderRadius: 6 }))
      },
      options: o
    });
    charts.stat.$title = $('#statTitle').textContent;
    setDisabled(['statPng'], false);
  }
  setupPeriod('statRange', renderStats);
  $('#statCsv').addEventListener('click', () => exportCSV(statData, 'statistiques', true, { rain: rainLabel(statData) }));
  $('#statPng').addEventListener('click', () => exportPNG(charts.stat, 'statistiques'));

  /* =====================================================
     Paramètres + profil (seules des préférences non sensibles sont enregistrées)
     ===================================================== */
  function fillSettings() {
    const s = D.settings();
    $$('[data-set]').forEach(el => {
      const k = el.dataset.set;
      if (el.type === 'checkbox') el.checked = !!s[k];
      else if (el.dataset.unit === 'temp') {
        el.min = isF() ? 50 : 10; el.max = isF() ? 140 : 60; el.step = isF() ? 1 : 0.5;
        el.value = isF() ? +cToF(s[k]).toFixed(1) : s[k];
      } else el.value = s[k];
    });
    $$('input[name=tempUnit]').forEach(r => { r.checked = r.value === s.tempUnit; });
    $$('input[name=lang]').forEach(r => { r.checked = r.value === I.lang(); });
    $$('input[name=theme]').forEach(r => { r.checked = r.value === document.documentElement.dataset.theme; });
    $$('.u-temp').forEach(u => { u.textContent = UNIT.temp(); });
  }
  /* Seuils d'alerte : en mode API ils sont ceux du serveur ; seul un administrateur (thresholds.manage) les modifie */
  // réglage local -> [grandeur, borne] du serveur (GET/PUT /api/thresholds)
  const THR_FIELDS = { tempMax: ['temp', 'max'], humMin: ['hum', 'min'], aqiMax: ['aqi', 'max'], windMax: ['wind', 'max'],
    rainMax: ['rain', 'max'], pressMin: ['press', 'min'], pressMax: ['press', 'max'] };
  const THR_KEYS = Object.keys(THR_FIELDS);
  const serverThr = r => Object.fromEntries(THR_KEYS.map(k => [k, r[THR_FIELDS[k][0]] && r[THR_FIELDS[k][0]][THR_FIELDS[k][1]]])
    .filter(([, v]) => typeof v === 'number'));
  function lockThresholds() {
    const ro = D.CONFIG.USE_API && !can('thresholds.manage');
    THR_KEYS.forEach(k => { const el = $(`[data-set="${k}"]`); if (el) el.disabled = ro; });
    $('#thrRo').hidden = !ro;
  }
  async function loadServerThresholds() {
    lockThresholds();
    if (!D.CONFIG.USE_API) return;
    const r = await apiReq('GET', '/api/thresholds');
    if (r.status !== 200) return;
    D.saveSettings(serverThr(r));
    fillSettings(); renderBanner(); renderKPIs();
  }
  async function saveServerThreshold(k, v) {
    const field = THR_FIELDS[k];
    const r = await apiReq('PUT', '/api/thresholds', { [field[0]]: { [field[1]]: v } });
    if (r.status !== 200) { fillSettings(); toast(r.error || t('common.serverErr'), 'err'); return; }
    D.saveSettings(serverThr(r));
    fillSettings(); renderBanner(); renderKPIs();
    toast(t('set.thr.savedServer'), 'ok');
  }

  /* Paramètres de l'application (settings.manage) */
  async function loadAppSettings() {
    const r = await apiReq('GET', '/api/settings');
    if (r.status !== 200) return;
    $('#asAllowReg').checked = !!r.allow_registration.value;
    $('#asOnline').value = r.sensor_online_max_age.value;
    $('#asRepeat').value = r.alert_repeat_minutes.value;
    if (r.alert_email_level) $('#asEmail').value = r.alert_email_level.value;
  }
  $('#asSave').addEventListener('click', async () => {
    const msg = $('#asMsg');
    const body = { allow_registration: $('#asAllowReg').checked, sensor_online_max_age: Number($('#asOnline').value),
      alert_repeat_minutes: Number($('#asRepeat').value), alert_email_level: $('#asEmail').value };
    const r = await apiReq('PUT', '/api/settings', body);
    msg.className = 'form-msg ' + (r.status === 200 ? 'ok' : 'err');
    msg.textContent = r.status === 200 ? t('as.saved') : (r.error || t('common.serverErr'));
    if (r.status === 200) loadAppSettings();
  });

  function bindSettings() {
    $$('[data-set]').forEach(el => {
      const k = el.dataset.set;
      el.addEventListener('change', () => {
        let v;
        if (el.type === 'checkbox') v = el.checked;
        else if (el.type === 'number') {
          v = Number(el.value);
          if (el.value === '' || Number.isNaN(v) || v < Number(el.min) || v > Number(el.max)) { fillSettings(); toast(t('set.range', { min: el.min, max: el.max }), 'warn'); return; }
          if (el.dataset.unit === 'temp' && isF()) v = +fToC(v).toFixed(1); // enregistré en °C
        }
        else v = k === 'waterEvery' ? Number(el.value) : el.value;
        if (k === 'browserNotif' && v) {
          if (!('Notification' in window)) { el.checked = false; toast(t('set.n.unsupported'), 'warn'); return; }
          Notification.requestPermission().then(p => { if (p !== 'granted') { el.checked = false; D.saveSettings({ browserNotif: false }); toast(t('set.n.denied'), 'warn'); } });
        }
        if (THR_KEYS.includes(k) && D.CONFIG.USE_API) { saveServerThreshold(k, v); return; } // seuils : serveur
        D.saveSettings({ [k]: v });
        if (k.startsWith('water')) scheduleWater();
        if (k.startsWith('chart')) rebuildCharts();
        if (k === 'compact') applyCompact();
        if (['tempMax', 'humMin', 'aqiMax'].includes(k)) { renderBanner(); renderKPIs(); }
        toast(t('set.saved'), 'ok');
      });
    });
    $$('input[name=tempUnit]').forEach(r => r.addEventListener('change', () => {
      if (!r.checked) return;
      D.saveSettings({ tempUnit: r.value });
      rerenderAll();
      toast(t('set.saved'), 'ok');
    }));
    $$('input[name=lang]').forEach(r => r.addEventListener('change', () => { if (r.checked) I.setLang(r.value); }));
    $('#resetPrefs').addEventListener('click', async () => {
      const ok = await confirmBox({ title: t('reset.title'), text: t('reset.text'), ok: t('reset.ok') });
      if (!ok) return;
      D.resetSettings();
      applyTheme('light'); applyCompact(); scheduleWater();
      if (I.lang() !== 'fr') I.setLang('fr'); else rerenderAll();
      toast(t('reset.done'), 'ok');
    });
  }
  /* ---- Mon profil (page Paramètres) : lecture seule ↔ modification ---- */
  const DEF_TZ = 'Africa/Djibouti', DEF_COUNTRY = 'DJ';
  // Codes ISO 3166-1 alpha-2 (249) ; noms affichés via Intl.DisplayNames dans la langue active.
  const COUNTRIES = ('AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ ' +
    'CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR ' +
    'GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP ' +
    'KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ ' +
    'NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW ' +
    'SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ ' +
    'UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW').split(' ');
  const validTz = tz => { try { new Intl.DateTimeFormat('en', { timeZone: tz }); return true; } catch { return false; } };
  const validCountry = c => COUNTRIES.includes(c);
  let profEditing = false, profSaving = false, tzSingle = false;
  /* Fuseaux IANA par pays : GET /api/auth/timezones (base tzdata du serveur), sinon Intl.Locale du navigateur. */
  let TZ_MAP = null;
  function intlZones(cc) {
    try { const l = new Intl.Locale('und-' + cc); const z = typeof l.getTimeZones === 'function' ? l.getTimeZones() : l.timeZones; return Array.isArray(z) && z.length ? z : null; }
    catch { return null; }
  }
  /** Fuseaux du pays cc (liste vide si inconnus). */
  const zonesFor = cc => ((TZ_MAP && TZ_MAP[cc]) || intlZones(cc) || []).filter(validTz).filter((z, i, a) => a.indexOf(z) === i);
  /** Pays d'un fuseau (ex. « Europe/Paris » -> « FR ») d'après la table chargée. */
  const countryOfTz = tz => (TZ_MAP && Object.keys(TZ_MAP).find(cc => TZ_MAP[cc].includes(tz))) || null;
  /** Décalage actuel du fuseau, ex. « UTC+3 » (tient compte de l'heure d'été). */
  function tzOffset(z) {
    try {
      const v = new Intl.DateTimeFormat('en-US', { timeZone: z, timeZoneName: 'shortOffset' }).formatToParts(new Date()).find(p => p.type === 'timeZoneName').value;
      return v === 'GMT' ? 'UTC' : v.replace('GMT', 'UTC');
    } catch { return ''; }
  }
  const tzLabel = (z, many) => {
    const city = z.split('/').slice(1).join(' / ').replace(/_/g, ' ') || z;
    return `${many ? city : z.replace(/_/g, ' ')} (${tzOffset(z)})`;
  };
  if (!EnviAuth.DEMO) {
    apiReq('GET', '/api/auth/timezones').then(r => {
      if (r && r.countries && typeof r.countries === 'object') { TZ_MAP = r.countries; fillProfile(); }
      else console.error('[profil] GET /api/auth/timezones : réponse inattendue', r);
    });
  }
  function readProfile() {
    // Le nom, le pays et le fuseau font foi dans le compte (base MySQL, GET /api/auth/me) ;
    // aucun pays choisi : fuseau du navigateur, et pays déduit de ce fuseau pour pré-remplir la liste.
    const u = me();
    const tz = validTz(u.timezone) ? u.timezone : (EnviTime.browser() || DEF_TZ);
    return { name: u.name, tz, country: validCountry(u.country) ? u.country : (countryOfTz(tz) || DEF_COUNTRY) };
  }
  const profValues = () => ({ name: $('#profName').value.trim(), tz: $('#profTz').value.trim(), country: $('#profCountry').value });
  // pays jamais enregistré : la valeur pré-remplie (déduite du navigateur) peut être confirmée telle quelle
  const profChanged = () => { const s = readProfile(), c = profValues(); return c.name !== s.name || c.tz !== s.tz || c.country !== (me().country || ''); };
  /** Noms des pays dans la langue active, triés alphabétiquement (sans doublon). */
  function countryOptions() {
    let dn = null;
    try { dn = new Intl.DisplayNames([I.locale()], { type: 'region' }); } catch {
      try { dn = new Intl.DisplayNames(['fr'], { type: 'region' }); } catch { /* noms indisponibles : codes affichés */ }
    }
    const coll = new Intl.Collator(I.locale(), { sensitivity: 'base' });
    return COUNTRIES.map(code => ({ code, name: (dn && dn.of(code)) || code })).sort((a, b) => coll.compare(a.name, b.name));
  }
  /** Fuseaux proposés pour le pays cc : ceux du pays (choix de la ville s'il y en a plusieurs), sinon tous les
   *  fuseaux IANA. Garde `keep` s'il appartient à la liste, sinon sélectionne le premier fuseau du pays. */
  function renderTzOptions(cc, keep) {
    const tSel = $('#profTz');
    let zones = zonesFor(cc);
    const many = zones.length > 1;
    if (!zones.length) {
      try { zones = Intl.supportedValuesOf('timeZone'); } catch { /* ancien navigateur */ }
      zones = [...new Set([...zones, DEF_TZ, 'UTC'])].sort();
    }
    tSel.innerHTML = zones.map(z => `<option value="${esc(z)}">${esc(tzLabel(z, many))}</option>`).join('');
    tSel.value = keep && zones.includes(keep) ? keep : zones[0];
    tzSingle = zones.length === 1; // un seul fuseau : rempli automatiquement, pas de choix à faire
    tSel.disabled = !profEditing || tzSingle;
  }
  function renderProfSelects() {
    const cSel = $('#profCountry'), tSel = $('#profTz');
    const keepC = cSel.value, keepT = tSel.value;
    cSel.innerHTML = countryOptions().map(c => `<option value="${c.code}">${esc(c.name)}</option>`).join('');
    if (keepC) { cSel.value = keepC; renderTzOptions(keepC, keepT); if (keepT) setTzValue(keepT); }
  }
  function setTzValue(tz) {
    const tSel = $('#profTz');
    if (![...tSel.options].some(o => o.value === tz)) tSel.add(new Option(tzLabel(tz, false), tz));
    tSel.value = tz;
  }
  // Un seul message à la fois : { zone, clé i18n (ou texte brut), succès } — retraduit au changement de langue.
  const PROF_ZONES = { form: '#profMsg', name: '#profNameErr', tz: '#profTzErr' };
  const PROF_FIELDS = { name: '#profName', tz: '#profTz' };
  let profNote = null;
  function renderProfNote() {
    Object.entries(PROF_ZONES).forEach(([z, sel]) => {
      const el = $(sel), on = !!profNote && profNote.zone === z;
      el.className = 'form-msg ' + (on && profNote.ok ? 'ok' : 'err');
      el.textContent = on ? (profNote.raw || t(profNote.key)) : '';
    });
    Object.entries(PROF_FIELDS).forEach(([z, sel]) => {
      if (profNote && !profNote.ok && profNote.zone === z) $(sel).setAttribute('aria-invalid', 'true');
      else $(sel).removeAttribute('aria-invalid');
    });
  }
  function profMsg(key, ok, zone = 'form', raw = '') {
    profNote = key || raw ? { key, ok: !!ok, zone, raw } : null;
    renderProfNote();
  }
  /* Message de succès : carte fixe en haut à gauche (distincte des toasts existants), un seul à la fois. */
  let profToastEl = null, profToastKey = null, profToastTimer = 0;
  function hideProfToast() {
    const el = profToastEl;
    clearTimeout(profToastTimer); profToastEl = profToastKey = null;
    if (!el) return;
    el.classList.add('out');
    setTimeout(() => el.remove(), 300);
  }
  function renderProfToast() {
    if (profToastEl && profToastKey) $('p', profToastEl).textContent = t(profToastKey);
  }
  function showProfToast(key) {
    if (profToastEl) profToastEl.remove(); // remplace l'ancien message
    clearTimeout(profToastTimer);
    const el = document.createElement('div');
    el.id = 'profToast'; el.className = 'toast ok'; el.setAttribute('role', 'status');
    el.innerHTML = '<span class="toast-ic"><svg class="ic" aria-hidden="true"><use href="#i-check"/></svg></span><div><p></p></div>';
    el.addEventListener('click', hideProfToast);
    document.body.appendChild(el);
    profToastEl = el; profToastKey = key; renderProfToast();
    profToastTimer = setTimeout(hideProfToast, 3000);
  }
  function setProfEditing(on) {
    profEditing = on;
    $('#profName').readOnly = !on;
    $('#profCountry').disabled = !on; // listes : pas d'attribut readonly
    $('#profTz').disabled = !on || tzSingle; // second choix seulement pour un pays à plusieurs fuseaux
    $('#profCard')?.classList.toggle('editing', on);
    $('#profEdit').disabled = on;
    $('#profCancel').hidden = $('#profSave').hidden = !on;
    syncProfSave();
  }
  function syncProfSave() { $('#profSave').disabled = !profEditing || profSaving || !profChanged(); }
  function fillProfile() {
    const u = me();
    $('#profRole').value = roleLabel(u.role);
    $('#profEmail').value = u.email;
    renderProfSelects(); // noms des pays dans la langue active
    renderProfNote(); renderProfToast(); // retraduit les messages affichés
    if (profEditing) return syncProfSave(); // garde la saisie en cours (changement de langue…)
    const s = readProfile();
    $('#profName').value = s.name; $('#profCountry').value = s.country;
    renderTzOptions(s.country, s.tz); setTzValue(s.tz); // fuseau enregistré conservé même hors de la liste du pays
    setProfEditing(false);
  }
  $('#profEdit').addEventListener('click', () => {
    profMsg('');
    setProfEditing(true);
    $('#profName').focus();
  });
  $('#profCancel').addEventListener('click', () => {
    if (profSaving) return;
    profMsg('');
    setProfEditing(false);
    fillProfile();
    $('#profEdit').focus();
  });
  // Changement de pays : fuseau déterminé automatiquement (unique, ou ville à choisir si le pays en a plusieurs)
  $('#profCountry').addEventListener('change', () => renderTzOptions($('#profCountry').value, $('#profTz').value));
  ['#profName', '#profTz', '#profCountry'].forEach(sel => ['input', 'change'].forEach(ev => $(sel).addEventListener(ev, () => {
    if (profNote && !profNote.ok) profMsg('');
    syncProfSave();
  })));
  $('#profSave').addEventListener('click', async () => {
    if (!profEditing || profSaving || !profChanged()) return; // rien à enregistrer : ni message, ni écriture
    const { name, tz, country } = profValues();
    if (!name) { profMsg('set.prof.nameErr', false, 'name'); return $('#profName').focus(); }
    if (!validTz(tz)) { profMsg('set.prof.tzErr', false, 'tz'); return $('#profTz').focus(); }
    if (!validCountry(country)) return $('#profCountry').focus();
    profSaving = true; syncProfSave();
    try {
      const patch = {};
      if (name !== me().name) patch.name = name;
      if (!EnviAuth.DEMO && tz !== me().timezone) patch.timezone = tz; // fuseau enregistré dans le profil (serveur)
      if (!EnviAuth.DEMO && country !== me().country) patch.country = country; // pays de résidence (serveur)
      const tzChanged = 'timezone' in patch;
      if (Object.keys(patch).length) {
        let r;
        try { r = await EnviAuth.updateProfile(patch); } catch { return profMsg('common.serverErr'); }
        if (!r.ok) return profMsg('', false, 'form', r.error);
        renderUser();
      }
      if (tzChanged) setTimeout(rerenderAll, 0); // toutes les dates passent au nouveau fuseau
      profMsg('');
      setProfEditing(false);
      fillProfile();
      showProfToast('set.prof.saved');
      $('#profEdit').focus();
    } finally {
      profSaving = false; syncProfSave();
    }
  });

  /* =====================================================
     Utilisateurs (administrateur)
     ===================================================== */
  async function renderUsers() {
    let list;
    try { list = await EnviAuth.users(); } catch { toast(t('users.loadErr'), 'err'); return; }
    const prov = { email: 'E-mail', google: 'Google', microsoft: 'Microsoft', facebook: 'Facebook' };
    const self = u => u.id === me().id;
    const active = u => u.active !== false;
    $('#userTable').innerHTML = list.map(u => `
      <tr>
        <td><div class="u-cell"><span class="avatar">${esc(initials(u.name))}</span><div><b>${esc(u.name)}</b><small>${esc(u.email)}</small></div></div></td>
        <td>${self(u) || EnviAuth.DEMO
          ? `<span class="pill ${u.role === 'Administrateur' ? 'info' : 'ok'}">${esc(roleLabel(u.role))}</span>`
          : `<select class="sel" data-role="${esc(u.id)}" aria-label="${esc(t('set.prof.role'))}">${['Utilisateur', 'Administrateur'].map(r =>
            `<option value="${r}"${u.role === r ? ' selected' : ''}>${esc(roleLabel(r))}</option>`).join('')}</select>`}</td>
        <td>${prov[u.provider] || 'E-mail'}</td>
        <td>${new Date(u.created).toLocaleDateString(loc(), TZ())}</td>
        <td><span class="pill ${active(u) ? 'ok' : 'bad'}">${esc(t(active(u) ? 'users.active' : 'users.inactive'))}</span></td>
        <td>${self(u) ? `<span class="muted small">${esc(t('users.you'))}</span>` : `
          ${EnviAuth.DEMO ? '' : `<button type="button" class="btn btn-ghost btn-sm" data-active="${esc(u.id)}" data-to="${active(u) ? 'false' : 'true'}">${esc(t(active(u) ? 'users.disable' : 'users.enable'))}</button>`}
          <button type="button" class="btn btn-danger btn-sm" data-del="${esc(u.id)}">${ic('trash')}${esc(t('users.remove'))}</button>`}</td>
      </tr>`).join('');
  }
  /* Rôle et activation : le serveur refuse son propre compte et le retrait du dernier administrateur actif */
  $('#userTable').addEventListener('change', async e => {
    const s = e.target.closest('[data-role]'); if (!s) return;
    const r = await EnviAuth.updateUser(s.dataset.role, { role: s.value }).catch(() => ({ ok: false, error: t('common.serverErr') }));
    toast(r.ok ? t('users.roleChanged') : r.error, r.ok ? 'ok' : 'err');
    renderUsers();
  });
  $('#userTable').addEventListener('click', async e => {
    const a = e.target.closest('[data-active]');
    if (a) {
      const r = await EnviAuth.updateUser(a.dataset.active, { active: a.dataset.to === 'true' }).catch(() => ({ ok: false, error: t('common.serverErr') }));
      toast(r.ok ? t(r.user.active ? 'users.enabled' : 'users.disabled') : r.error, r.ok ? 'ok' : 'err');
      renderUsers();
      return;
    }
    const b = e.target.closest('[data-del]'); if (!b) return;
    let r;
    try { r = await EnviAuth.removeUser(b.dataset.del); } catch { toast(t('common.serverErr'), 'err'); return; }
    if (!r.ok) { toast(r.error, 'err'); return; }
    renderUsers(); toast(t('users.removed'), 'ok');
  });
  $('#inviteForm').addEventListener('submit', async e => {
    e.preventDefault();
    const name = $('#invName').value.trim(), email = $('#invEmail').value.trim();
    const msg = $('#invMsg');
    const bad = m => { msg.className = 'form-msg err'; msg.textContent = m; };
    if (name.length < 2) return bad(t('users.errName'));
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return bad(t('auth.err.email'));
    let r;
    try { r = await EnviAuth.addUser({ name, email, role: $('#invRole').value }); } catch { return bad(t('common.serverErr')); }
    if (!r.ok) return bad(r.error);
    msg.className = 'form-msg ok';
    msg.textContent = t('users.created', { temp: r.temp });
    e.target.reset(); renderUsers();
  });

  /* =====================================================
     Connexion Internet de l'appareil (n'indique PAS l'état des capteurs)
     ===================================================== */
  function setConn() {
    const on = navigator.onLine;
    // appareil en ligne mais serveur injoignable (ex. Flask arrêté) : signalé, la reconnexion est automatique
    const server = !D.CONFIG.USE_API || D.link().ok !== false;
    $('#connChip').classList.toggle('off', !on || !server);
    $('#connLabel').textContent = t(!on ? 'top.offline' : server ? 'top.online' : 'top.serverDown');
  }
  window.addEventListener('online', setConn);
  window.addEventListener('offline', setConn);
  if (D.onLink) D.onLink(setConn);

  /* =====================================================
     Re-rendu complet (langue, unités, préférences) sans recharger la page
     ===================================================== */
  function rebuildCharts() {
    buildMain(); rebuildRT();
    if (isActive('stats')) renderStats();
  }
  function rerenderAll() {
    fillSettings(); renderUser(); setConn(); tickClock();
    renderKPIs(); renderRecent(); renderTip(); renderWater(); renderSensorMini(); renderBanner();
    refreshAlerts(); renderRtToggle(); rebuildCharts();
    if (inited.history) loadHist();
    if (isActive('sensors')) renderSensors();
    if (isActive('users')) renderUsers();
    if (isActive('sensors') && can('stations.manage')) renderStationAdmin();
    if (isActive('settings')) fillProfile();
    setTitle();
  }
  I.onChange(rerenderAll);

  D.onTick(() => {
    renderKPIs(); renderRecent(); renderSensorMini(); renderBanner();
    if (isActive('realtime')) { renderRT(); updateRT(); }
    if (isActive('sensors')) renderSensors();
    if (D.CONFIG.USE_API) refreshAlerts(); // notifications du serveur (état lu / non lu)
    const tp = pickTip(); if (tp.cls) renderTip();
  });
  /* Mode API : les historiques arrivent du serveur après le premier affichage */
  if (D.onSeries) D.onSeries(() => {
    buildMain(); renderKPIs(); renderRecent();
    if (isActive('realtime') && !rtPaused) rebuildRT(); // en pause : le flux affiché reste figé
    if (inited.history) loadHist();
    if (isActive('stats')) renderStats();
  });
  /* Mode API : les textes « simulation » des vues décrivent désormais les données du serveur */
  if (D.CONFIG.USE_API) {
    [['rt.sub', 'rt.subApi']].forEach(([from, to]) =>
      $$(`[data-i18n="${from}"]`).forEach(el => el.setAttribute('data-i18n', to)));
    // note « alerte locale / de démonstration » : sans objet avec les alertes du serveur
    $$('.sim-note').forEach(el => { el.style.display = 'none'; });
    I.apply();
  }

  /* =====================================================
     Démarrage
     ===================================================== */
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light');
  applyCompact();
  renderUser(); setConn(); renderRtToggle();
  renderKPIs(); renderRecent(); renderTip(); renderWater(); renderSensorMini(); renderBanner();
  refreshAlerts(); fillSettings(); bindSettings(); scheduleWater();
  loadServerThresholds(); // seuils du serveur (lecture seule sans la permission thresholds.manage)
  buildMain();
  showView(location.hash.slice(1) || 'dashboard');
  D.start(4000);
  setInterval(() => { renderNotifs(); renderAlertMini(); }, 60000);
})();
