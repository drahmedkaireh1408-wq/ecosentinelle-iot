/* =========================================================
   ÉcoSentinelle IoT – Couche de données
   - CONFIG.USE_API = false : mesures SIMULÉES (démonstration).
   - CONFIG.USE_API = true  : mesures réelles du backend Flask + MySQL (dossier backend/).
     API_BASE relatif (« /api ») : même origine que la page, quel que soit le port (5001…).
   ========================================================= */
const EnviData = (() => {
  'use strict';

  const CONFIG = { USE_API: true, API_BASE: '/api' };
  const API = CONFIG.USE_API;
  const LS_SET = 'envimonitor_settings';
  const LS_ALERTS = API ? 'envimonitor_alerts_api' : 'envimonitor_alerts'; // les alertes de démo ne se mélangent pas aux vraies

  /* ---------- Paramètres ---------- */
  const defaults = {
    tempMax: 35, humMin: 30, aqiMax: 100,
    // seuils serveur supplémentaires (vent, pluie par mesure, pression) : modifiables par l'administrateur
    windMax: 50, rainMax: 5, pressMin: 990, pressMax: 1030,
    notifTemp: true, notifHum: true, notifAir: true,
    waterReminder: true, waterEvery: 60, browserNotif: false,
    // préférences d'affichage (non sensibles) : les mesures restent stockées en °C
    tempUnit: 'C', chartSmooth: true, chartPoints: true, chartAnim: true, compact: false
  };
  let settings = (() => {
    try { return { ...defaults, ...JSON.parse(localStorage.getItem(LS_SET) || '{}') }; } catch { return { ...defaults }; }
  })();
  function saveSettings(patch) {
    settings = { ...settings, ...patch };
    try { localStorage.setItem(LS_SET, JSON.stringify(settings)); } catch { /* stockage indisponible */ }
    return settings;
  }
  function resetSettings() {
    settings = { ...defaults };
    try { localStorage.setItem(LS_SET, JSON.stringify(settings)); } catch { /* stockage indisponible */ }
    return settings;
  }

  /* ---------- Génération de séries réalistes ---------- */
  function mulberry(a) {
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      let t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  function point(ts, r) {
    const d = new Date(ts);
    const h = d.getHours() + d.getMinutes() / 60;
    const day = Math.sin((h - 9) / 24 * 2 * Math.PI);
    const temp = 28.5 + 4.2 * day + (r() - .5) * 1.2;
    const hum = 64 - 9 * day + (r() - .5) * 4;
    const aqi = 38 + 9 * Math.sin((h - 6) / 12 * Math.PI) + (r() - .5) * 8;
    const press = 1012 + 2.5 * Math.sin(h / 24 * 4 * Math.PI) + (r() - .5) * .8;
    return { t: ts, temp: +temp.toFixed(1), hum: Math.round(hum), aqi: Math.max(8, Math.round(aqi)), press: Math.round(press) };
  }
  const RANGES = { '24h': [48, 30], '7j': [168, 60], '30j': [120, 360] };

  /* ---------- Mode API : lecture du backend (aucune valeur inventée ; null = pas de mesure) ---------- */
  const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const METRIC_KEYS = ['temp', 'hum', 'aqi', 'press', 'wind', 'dir', 'rain'];
  const pointOf = p => { const o = { t: Number(p.t) }; METRIC_KEYS.forEach(k => { o[k] = num(p[k]); }); return o; };
  const EMPTY = { t: null, temp: null, hum: null, aqi: null, press: null, wind: null, dir: null, rain: null };
  const cache = { '24h': [], '7j': [], '30j': [] };   // historiques reçus de GET /api/history
  const apiRoot = () => String(CONFIG.API_BASE || '').replace(/\/+$/, '').replace(/\/api$/, '');
  async function getJSON(path) {
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 5000);
    try {
      const r = await fetch(apiRoot() + path, { credentials: 'same-origin', headers: { Accept: 'application/json' }, signal: ctl.signal });
      if (!r.ok) { const e = new Error(`HTTP ${r.status} : ${path}`); e.status = r.status; throw e; }
      return await r.json();
    } finally { clearTimeout(timer); }
  }
  /* Requêtes partagées : une même URL demandée par plusieurs modules (cartes, graphiques, tableau de bord)
     n'est envoyée qu'une fois ; la réponse est réutilisée pendant maxAge ms. */
  const inflight = new Map(), fresh = new Map();
  function cachedJSON(path, maxAge = 0) {
    const c = fresh.get(path);
    if (c && Date.now() - c.at < maxAge) return Promise.resolve(c.data);
    if (inflight.has(path)) return inflight.get(path);
    const p = getJSON(path).then(d => { fresh.set(path, { at: Date.now(), data: d }); return d; })
      .finally(() => inflight.delete(path));
    inflight.set(path, p);
    return p;
  }
  /* État de la liaison avec le serveur (indépendant de la connexion Internet de l'appareil) */
  const link = { ok: null, lastOk: null, lastError: null };
  const linkListeners = [];
  function setLink(ok) {
    const prev = link.ok;
    link.ok = ok; if (ok) link.lastOk = Date.now(); else link.lastError = Date.now();
    if (prev !== ok) linkListeners.forEach(f => { try { f({ ...link }); } catch (e) { console.error(e); } });
  }

  /** Démo : série générée. API : historique reçu de GET /api/history?range=24h|7j|30j */
  function series(range = '24h') {
    if (API) return (cache[range] || []).slice();
    const [n, stepMin] = RANGES[range] || RANGES['24h'];
    const seed = [...range].reduce((s, c) => s * 31 + c.charCodeAt(0), 7);
    const r = mulberry(seed);
    const now = Date.now(), out = [];
    for (let i = n - 1; i >= 0; i--) out.push(point(now - i * stepMin * 60000, r));
    return out;
  }
  /** Période personnalisée : filtre la série disponible la plus fine qui couvre le début demandé.
      Aucune valeur n'est créée pour combler un manque. API : GET /history?from=…&to=… */
  function seriesBetween(from, to) {
    const age = Date.now() - from, H = 3600000;
    const src = age <= 24 * H ? '24h' : age <= 7 * 24 * H ? '7j' : '30j';
    return series(src).filter(p => p.t >= from && p.t <= to);
  }

  /* ---------- Mesures en direct ---------- */
  let live = API ? [] : series('24h').slice(-30);
  let current = API ? { ...EMPTY } : { ...live[live.length - 1], t: Date.now() };
  const tickListeners = [], alertListeners = [], seriesListeners = [];

  /** 5 dernières mesures (la plus récente d'abord). API : derniers points de l'historique 24 h. */
  function recent(n = 5) {
    if (API) return cache['24h'].slice(-n).reverse();
    const r = mulberry(4242);
    const out = []; let c = current;
    for (let i = 0; i < n; i++) {
      if (i === 0) { out.push({ ...current }); continue; }
      c = { t: current.t - i * 300000, temp: +(c.temp + (r() - .5) * .6).toFixed(1), hum: Math.round(c.hum + (r() - .5) * 3), aqi: Math.max(8, Math.round(c.aqi + (r() - .5) * 6)), press: c.press };
      out.push(c);
    }
    return out;
  }

  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  /** API : GET /current */
  function tick() {
    const c = current;
    const walk = (v, s, min, max) => clamp(v + (Math.random() - .5) * s, min, max);
    current = {
      t: Date.now(),
      temp: +walk(c.temp, .5, 15, 48).toFixed(1),
      hum: Math.round(walk(c.hum, 2.5, 12, 96)),
      aqi: Math.round(walk(c.aqi, 5, 8, 230)),
      press: Math.round(walk(c.press, .8, 995, 1030))
    };
    live.push(current);
    if (live.length > 40) live.shift();
    checkThresholds(current);
    tickListeners.forEach(f => f(current));
  }
  /* Mode API : cadences de sondage. Les historiques 7 j / 30 j sont agrégés par heure : inutile de les recharger
     chaque minute. Onglet masqué : aucun sondage ; retour sur l'onglet ou du réseau : actualisation immédiate. */
  const LIVE_MS = 10000, HIST_MS = { '24h': 60000, '7j': 5 * 60000, '30j': 15 * 60000 };
  const histAt = { '24h': 0, '7j': 0, '30j': 0 };
  let liveRun = null, histRun = null, started = false;
  const safe = (name, fn) => fn().then(() => true, e => { console.warn(`[EnviData] ${name} :`, e.message || e); return false; });
  function live10() {
    if (liveRun) return liveRun;
    liveRun = Promise.all([safe('current', pollCurrent), safe('sensors', pollSensors), safe('notifications', pollNotifications)])
      .then(r => { setLink(r[0]); tickListeners.forEach(f => f(current)); }).finally(() => { liveRun = null; });
    return liveRun;
  }
  function hist(force = false) {
    if (histRun) return histRun;
    histRun = safe('history', () => pollHistory(force)).then(ok => { if (ok) seriesListeners.forEach(f => f()); })
      .finally(() => { histRun = null; });
    return histRun;
  }
  const hidden = () => typeof document !== 'undefined' && document.hidden;
  function start(ms = 4000) {
    if (!API) return setInterval(tick, ms);
    if (started) return null;
    started = true;
    hist(true); live10();
    setInterval(() => { if (!hidden()) live10(); }, LIVE_MS);
    const resume = () => { if (!hidden()) { live10(); hist(); } };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('online', resume);
    return setInterval(() => { if (!hidden()) hist(); }, HIST_MS['24h']);
  }
  /** Actualisation immédiate (ex. après l'acquittement d'une alerte). */
  const refresh = () => { if (!API) return Promise.resolve(); fresh.clear(); return Promise.all([live10(), hist()]); };

  /* ---------- Sondage du backend (mode API) ---------- */
  let currentRaw = null;   // dernière réponse brute de /api/current (réutilisée par js/env-data.js : pas de doublon)
  async function pollCurrent() {
    const j = await cachedJSON('/api/current', 2000);
    currentRaw = j;
    const c = { ...pointOf({ ...j, t: j.t }), t: num(j.t) };
    if (c.t && c.t !== current.t) { live.push(c); if (live.length > 40) live.shift(); }
    current = c;
    const s = j.sensors && typeof j.sensors === 'object' ? j.sensors : {};
    sensors.forEach(x => { if (s[x.metric]) x.lastSeen = num(s[x.metric].lastSeen); });
  }
  async function pollHistory(force = false) {
    for (const range of Object.keys(cache)) {
      if (!force && Date.now() - histAt[range] < HIST_MS[range] - 1000) continue;
      const rows = await cachedJSON('/api/history?range=' + encodeURIComponent(range), 5000);
      if (Array.isArray(rows)) { cache[range] = rows.filter(p => p && Number.isFinite(Number(p.t))).map(pointOf).sort((a, b) => a.t - b.t); histAt[range] = Date.now(); }
    }
    // flux direct complété par l'historique antérieur (la 1re mesure directe arrive souvent avant l'historique) ;
    // « rain » y est un cumul par tranche de 15 min, alors que /api/current donne le cumul de la dernière heure :
    // ces points n'ont donc pas de précipitations (pas de mélange de périodes)
    if (live.length < 30) {
      const first = live.length ? live[0].t : Infinity;
      live = [...cache['24h'].filter(p => p.t < first).slice(-(30 - live.length)).map(p => ({ ...p, rain: null })), ...live];
    }
  }
  const ICONS = { temp: 'thermo', hum: 'drop', aqi: 'cloud', press: 'gauge', wind: 'wind', dir: 'compass', rain: 'rain' };
  async function pollSensors() {
    const rows = await cachedJSON('/api/sensors', 2000);
    if (!Array.isArray(rows)) return;
    // grandeurs connues de ce tableau de bord (vent, direction et pluie inclus : page Capteurs)
    const list = rows.filter(r => ICONS[r.metric]).map(r => ({
      id: r.id, name: r.name, model: r.model, metric: r.metric, icon: ICONS[r.metric], key: 'sensor.' + r.metric,
      signal: r.signal, battery: r.battery, status: r.status, lastSeen: num(r.lastSeen)
    }));
    // Les 7 grandeurs sont toujours affichées. Grandeur sans capteur enregistré (table « sensors ») : carte
    // « capteur non enregistré » sans modèle inventé ; si un seul module existe, c'est lui qui envoie la mesure.
    const devices = [...new Set(list.map(s => s.id))], one = devices.length === 1 ? list[0] : null;
    METRIC_KEYS.filter(m => !list.some(s => s.metric === m)).forEach(m => list.push({
      id: one ? one.id : '—', name: '', model: '', metric: m, icon: ICONS[m], key: 'sensor.' + m,
      signal: null, battery: null, status: one ? one.status : 'unavailable', lastSeen: one ? one.lastSeen : null, unregistered: true
    }));
    list.sort((a, b) => METRIC_KEYS.indexOf(a.metric) - METRIC_KEYS.indexOf(b.metric)); // ordre des 7 mesures
    sensors.splice(0, sensors.length, ...list); // même tableau : dashboard.js garde sa référence
  }
  /* Alertes du serveur (GET /api/alerts) + état lu / non lu de l'utilisateur (GET /api/notifications).
     Une alerte antérieure à l'inscription n'a pas de notification : elle est affichée comme déjà lue. */
  const LEVEL = { info: 'info', warning: 'warning', critical: 'critical', vigilance: 'warning', danger: 'critical' };
  let serverAlerts = [], notifLoaded = false;
  async function pollNotifications() {
    const [rows, j] = await Promise.all([cachedJSON('/api/alerts', 2000), cachedJSON('/api/notifications', 2000)]);
    const byAlert = new Map((j.notifications || []).filter(n => n && n.alert).map(n => [n.alert.id, n]));
    const list = (Array.isArray(rows) ? rows : []).filter(a => a && a.id).map(a => {
      const n = byAlert.get(a.id);
      return { ...a, id: 's' + String(a.id).replace(/^s/, ''), nid: n ? n.id : null, read: n ? !!n.read : true,
        level: LEVEL[a.level] || 'info', source: 'sensor' };
    });
    const known = new Set(serverAlerts.map(a => a.id));
    const fresh = notifLoaded ? list.filter(a => !known.has(a.id)) : []; // pas de rafale au premier chargement
    serverAlerts = list; notifLoaded = true;
    fresh.forEach(a => alertListeners.forEach(f => f(a)));
  }
  const post = url => (typeof EnviAuth !== 'undefined' && EnviAuth.request ? EnviAuth.request('POST', url).catch(e => console.warn('[EnviData]', e)) : null);

  /* ---------- Alertes ---------- */
  const ago = m => Date.now() - m * 60000;
  const nid = () => 'a' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  /* Niveaux : info | warning (Attention) | critical (Critique).
     Origine : 'local' = calculée dans ce navigateur (seuils × mesures simulées),
               'demo'  = exemple fourni avec la démonstration,
               'sensor' = transmise par un vrai capteur (après intégration ESP32 / API). */
  const SEED_KEYS = { a1: 'alert.seed.tempHigh', a2: 'alert.seed.sensorBack', a3: 'alert.seed.airOk', a4: 'alert.seed.mqtt', a5: 'alert.seed.humLow' };
  const levelOf = type => (type === 'Alerte' ? 'warning' : 'info');
  const normalize = a => ({
    ...a,
    level: a.level || levelOf(a.type),
    source: a.source || (SEED_KEYS[a.id] ? 'demo' : 'local'),
    key: a.key || SEED_KEYS[a.id]
  });
  let alerts = (() => {
    try { const s = JSON.parse(localStorage.getItem(LS_ALERTS) || 'null'); if (Array.isArray(s)) return s.map(normalize); } catch { /* ignore */ }
    if (API) return []; // mode API : aucune alerte d'exemple
    return [
      { id: 'a1', type: 'Alerte', title: 'Température élevée détectée', metric: 'temp', t: ago(140), read: false },
      { id: 'a2', type: 'Info', title: 'Capteur reconnecté', metric: 'sys', t: ago(262), read: false },
      { id: 'a3', type: 'Normal', title: 'Qualité de l’air normale', metric: 'aqi', t: ago(371), read: false },
      { id: 'a4', type: 'Info', title: 'Synchronisation MQTT rétablie', metric: 'sys', t: ago(905), read: true },
      { id: 'a5', type: 'Alerte', title: 'Humidité basse détectée', metric: 'hum', t: ago(1500), read: true }
    ].map(normalize);
  })();
  const persist = () => { try { localStorage.setItem(LS_ALERTS, JSON.stringify(alerts)); } catch { /* ignore */ } };
  /** API : GET /alerts — extra : { level, source, key, vars } (key/vars = message traduisible) */
  function addAlert(type, title, metric = 'sys', extra = {}) {
    const a = normalize({ id: nid(), type, title, metric, t: Date.now(), read: false, source: 'local', ...extra });
    alerts.unshift(a); alerts = alerts.slice(0, 60); persist();
    alertListeners.forEach(f => f(a));
    return a;
  }
  function markRead(id) {
    const s = serverAlerts.find(x => x.id === id);
    if (s) { if (!s.read && s.nid) { s.read = true; post(`/api/notifications/${s.nid}/read`); } return; }
    const a = alerts.find(x => x.id === id); if (a && !a.read) { a.read = true; persist(); }
  }
  function markAllRead() {
    alerts.forEach(a => { a.read = true; }); persist();
    if (serverAlerts.some(a => !a.read)) { serverAlerts.forEach(a => { a.read = true; }); post('/api/notifications/read-all'); }
  }
  /** Démo : alertes locales. API : alertes du serveur + rappels santé locaux, du plus récent au plus ancien. */
  const allAlerts = () => (API ? [...alerts, ...serverAlerts].sort((a, b) => b.t - a.t) : alerts);

  const fired = {};
  function fire(key, type, title, metric, extra) {
    const now = Date.now();
    if (fired[key] && now - fired[key] < 10 * 60000) return;
    fired[key] = now;
    addAlert(type, title, metric, extra);
  }
  /** Dépassements de seuils de la mesure c. Critique = dépassement marqué
      (température > seuil + 5 °C, humidité < seuil − 10 %, AQI > 1,5 × seuil). */
  function breaches(c, s = settings) {
    const out = [];
    if (!c) return out;
    const has = v => v !== null && v !== undefined && !Number.isNaN(v); // pas de mesure : pas de dépassement
    if (has(c.temp) && c.temp > s.tempMax) out.push({ metric: 'temp', value: c.temp, limit: s.tempMax, level: c.temp > s.tempMax + 5 ? 'critical' : 'warning' });
    if (has(c.hum) && c.hum < s.humMin) out.push({ metric: 'hum', value: c.hum, limit: s.humMin, level: c.hum < s.humMin - 10 ? 'critical' : 'warning' });
    if (has(c.aqi) && c.aqi > s.aqiMax) out.push({ metric: 'aqi', value: c.aqi, limit: s.aqiMax, level: c.aqi > s.aqiMax * 1.5 ? 'critical' : 'warning' });
    return out;
  }
  const BREACH = {
    temp: ['notifTemp', 'alert.tempHigh', c => `Température élevée : ${c.temp.toFixed(1)} °C`],
    hum: ['notifHum', 'alert.humLow', c => `Humidité basse : ${c.hum} %`],
    aqi: ['notifAir', 'alert.aqiHigh', c => `Qualité de l’air dégradée : AQI ${c.aqi}`]
  };
  function checkThresholds(c) {
    if (API) return; // mode API : les alertes de seuils sont produites par le serveur
    breaches(c).forEach(b => {
      const [flag, key, title] = BREACH[b.metric];
      if (!settings[flag]) return;
      fire(b.metric + '-' + b.level, 'Alerte', title(c), b.metric, { level: b.level, source: 'local', key, vars: { m: b.metric, v: b.value } });
    });
  }

  /* ---------- Capteurs ---------- */
  /** API : GET /sensors
      signal, battery et status sont des valeurs d'exemple : elles ne sont PAS affichées comme réelles
      tant qu'aucune communication matérielle n'est confirmée (voir sensorState). */
  const sensors = API ? [] : [ // mode API : rempli par GET /api/sensors
    { id: 'ESP32-01', name: 'Capteur température', model: 'ESP32 · DHT22', metric: 'temp', icon: 'thermo', signal: 92, battery: 96, status: 'online', key: 'sensor.temp' },
    { id: 'ESP32-01', name: 'Capteur humidité', model: 'ESP32 · DHT22', metric: 'hum', icon: 'drop', signal: 92, battery: 96, status: 'online', key: 'sensor.hum' },
    { id: 'ESP32-02', name: 'Capteur qualité de l’air', model: 'ESP32 · MQ-135', metric: 'aqi', icon: 'cloud', signal: 81, battery: 88, status: 'online', key: 'sensor.aqi' },
    { id: 'ESP32-03', name: 'Capteur pression', model: 'ESP32 · BMP280 (optionnel)', metric: 'press', icon: 'gauge', signal: 74, battery: 71, status: 'online', key: 'sensor.press' }
  ];
  /** État de connexion d'un capteur : 'online' | 'offline' | 'unavailable'.
      'online' exige une communication réelle récente (lastSeen fourni par l'API, < 2 min).
      En simulation (USE_API = false) aucun module n'est connecté : 'offline'. */
  function sensorState(s) {
    const v = current && current[s.metric];
    if (v === undefined || v === null || Number.isNaN(v)) return 'unavailable';
    if (!CONFIG.USE_API || !s.lastSeen) return 'offline';
    return Date.now() - s.lastSeen < 2 * 60000 ? 'online' : 'offline';
  }

  /* ---------- Libellés d'état (key = clé de traduction, js/i18n.js) ---------- */
  function aqiInfo(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return { label: '—', cls: 'mid', key: 'common.none' };
    if (v <= 50) return { label: 'Bon', cls: 'ok', key: 'aqi.good' };
    if (v <= 100) return { label: 'Modéré', cls: 'mid', key: 'aqi.moderate' };
    if (v <= 150) return { label: 'Médiocre', cls: 'bad', key: 'aqi.poor' };
    return { label: 'Mauvais', cls: 'bad', key: 'aqi.bad' };
  }
  function status(p) {
    const s = settings;
    if (breaches(p, s).length) return { label: 'Alerte', cls: 'bad', key: 'status.alert' };
    if (p.aqi > 50 || p.temp > 32) return { label: 'Modéré', cls: 'mid', key: 'status.moderate' };
    return { label: 'Bon', cls: 'ok', key: 'status.good' };
  }

  return {
    CONFIG, defaults,
    settings: () => settings, saveSettings, resetSettings,
    series, seriesBetween, recent, live: () => live, current: () => current,
    tick, start, refresh, cachedJSON,
    currentRaw: () => currentRaw,
    link: () => ({ ...link }),
    onLink: f => linkListeners.push(f),
    onTick: f => tickListeners.push(f),
    onAlert: f => alertListeners.push(f),
    onSeries: f => seriesListeners.push(f), // mode API : historiques rechargés
    alerts: allAlerts, unread: () => allAlerts().filter(a => !a.read).length,
    addAlert, markRead, markAllRead, breaches,
    sensors, sensorState, aqiInfo, status
  };
})();
