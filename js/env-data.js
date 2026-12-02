/* =========================================================
   ÉcoSentinelle IoT – Données environnementales (SIMULÉES)
   Ajoute vent, direction du vent et précipitations, absents de data.js.
   Température, humidité et signal MQ-135 viennent de EnviData (data.js).
   Mode démonstration : EnviData.CONFIG.USE_API === false → données fictives (ce fichier).
   Mode API : tous les appels réseau passent par js/api.js (EnviApi).
   ========================================================= */
const EnviEnv = (() => {
  'use strict';

  const D = EnviData;
  const KEYS = ['temp', 'hum', 'aqi', 'wind', 'dir', 'rain'];
  /** Secteurs de la rose des vents (SO/O/NO = français ; l'affichage est traduit par i18n). */
  const SECTORS = ['N', 'NE', 'E', 'SE', 'S', 'SO', 'O', 'NO'];
  const ONLINE_MAX_AGE = 2 * 60000; // même règle que EnviData.sensorState

  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const normDeg = d => ((d % 360) + 360) % 360;
  const sectorOf = deg => SECTORS[Math.round(normDeg(deg) / 45) % 8];

  /** Générateur pseudo-aléatoire reproductible (même algorithme que data.js). */
  function rng(a) {
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      let t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }

  /* ---------- Simulation (mode démonstration) ---------- */
  const sim = { wind: 14, dir: 70, rain: 0 };

  /** Historique 24 h (un point par heure) du vent, de la direction et de la pluie. Calculé une fois. */
  const hist24 = (() => {
    const r = rng(20260);
    const now = Date.now(), out = [];
    let w = 12, d = 60, rain = 0;
    for (let i = 23; i >= 0; i--) {
      w = clamp(w + (r() - .5) * 8, 2, 45);
      d = normDeg(d + (r() - .5) * 50);
      rain = r() > .93 ? +(r() * 3).toFixed(1) : +clamp(rain * .5 - .1, 0, 5).toFixed(1);
      out.push({ t: now - i * 3600000, wind: +w.toFixed(1), dir: Math.round(d), rain });
    }
    return out;
  })();

  /** Avance la simulation d'un pas (appelé à chaque tick de EnviData). */
  function stepSim() {
    sim.wind = clamp(sim.wind + (Math.random() - .5) * 3, 0, 80);
    sim.dir = normDeg(sim.dir + (Math.random() - .5) * 14);
    sim.rain = +clamp(sim.rain + (Math.random() - .6) * .15, 0, 40).toFixed(1);
  }

  /** Instantané des 7 mesures en mode démonstration. */
  function demoSnapshot() {
    const c = D.current();
    return {
      t: c.t, temp: c.temp, hum: c.hum, aqi: c.aqi, press: c.press,
      wind: +sim.wind.toFixed(1), dir: Math.round(sim.dir), rain: sim.rain,
      simulated: true,
      // Aucune communication matérielle en simulation → hors ligne (cf. EnviData.sensorState)
      sensors: {}
    };
  }

  /* ---------- État courant et abonnés ---------- */
  let snapshot = null;
  const listeners = [];
  const notify = () => listeners.forEach(f => { try { f(snapshot); } catch (e) { console.error(e); } });

  /** Charge les mesures actuelles (démo ou GET /api/current via EnviApi), puis prévient les abonnés. */
  async function load() {
    snapshot = await EnviApi.getCurrentMeasures();
    notify();
    return snapshot;
  }

  /** État du capteur : 'online' seulement si une communication récente est confirmée (mode API). */
  function sensorState(key) {
    const all = (snapshot && snapshot.sensors) || {};
    let s = all[key];
    // grandeur sans capteur enregistré mais mesurée : si un seul module existe, c'est lui qui l'envoie
    // (même règle que la page Capteurs, js/data.js)
    if (!s && snapshot && Number.isFinite(snapshot[key])) {
      const devs = [...new Set(Object.values(all).map(x => x && x.device))];
      if (devs.length === 1) s = Object.values(all)[0];
    }
    if (!D.CONFIG.USE_API || !s || !s.lastSeen) return 'offline';
    return Date.now() - s.lastSeen < ONLINE_MAX_AGE ? 'online' : 'offline';
  }

  /* ---------- Statistiques de la période (24 h) ---------- */
  const seriesOf = {
    temp: () => D.series('24h').map(p => p.temp),
    hum: () => D.series('24h').map(p => p.hum),
    aqi: () => D.series('24h').map(p => p.aqi),
    press: () => D.series('24h').map(p => p.press),
    wind: () => hist24.map(p => p.wind),
    dir: () => hist24.map(p => p.dir),
    rain: () => hist24.map(p => p.rain)
  };

  /** Résume une série : min, max, et selon la mesure direction dominante / cumul. */
  function summarize(key, vals, cur) {
    const v = vals.filter(Number.isFinite);
    // pluie : « cur » est le cumul de la dernière heure, déjà inclus dans les intervalles -> jamais ajouté (double comptage)
    if (key !== 'rain' && cur !== undefined && Number.isFinite(cur)) v.push(cur);
    if (!v.length) return null;
    if (key === 'dir') {
      // Minimum/maximum en degrés n'ont pas de sens (cercle) : on donne le secteur dominant.
      const n = {};
      v.forEach(d => { const s = sectorOf(d); n[s] = (n[s] || 0) + 1; });
      const top = Object.keys(n).sort((a, b) => n[b] - n[a])[0];
      return { dominant: top };
    }
    const out = { min: Math.min(...v), max: Math.max(...v) };
    // cumul 24 h = somme de tous les intervalles de la période (l'API renvoie la somme par intervalle de 15 min)
    if (key === 'rain') out.total = +v.reduce((s, x) => s + x, 0).toFixed(1);
    return out;
  }

  /** Statistiques de la période (24 h) pour une mesure. Retourne une promesse. */
  async function stats(key) {
    const cur = snapshot ? snapshot[key] : undefined;
    if (!D.CONFIG.USE_API) return summarize(key, seriesOf[key](), cur);
    const rows = await EnviApi.getMeasureHistory('24h');
    return summarize(key, rows.map(p => Number(p[key])), cur);
  }

  /* ---------- Métadonnées d'affichage partagées (phases 2 et 3) ---------- */
  const META = {
    temp: { icon: 'thermo', color: '#ef4444', dp: 1 },
    hum: { icon: 'drop', color: '#0ea5e9', dp: 0 },
    aqi: { icon: 'cloud', color: '#7c3aed', dp: 0 },
    wind: { icon: 'wind', color: '#10b981', dp: 1 },
    dir: { icon: 'compass', color: '#f59e0b', dp: 0 },
    rain: { icon: 'rain', color: '#2563eb', dp: 1 },
    press: { icon: 'gauge', color: '#0f766e', dp: 1 }
  };
  const isF = () => D.settings().tempUnit === 'F';
  /** Valeur formatée (température convertie si l'utilisateur a choisi °F). */
  const fmt = (key, v) => (key === 'temp' && isF() ? v * 9 / 5 + 32 : v).toFixed(META[key].dp);
  /** Unité courte affichée (texte traduit pour le signal MQ-135 : jamais « AQI »). */
  const unit = key => ({ temp: isF() ? '°F' : '°C', hum: '%', aqi: EnviI18n.t('env.aqiUnit'), wind: 'km/h', dir: '°', rain: 'mm', press: 'hPa' }[key]);

  /* ---------- Prévisions (simulées) ---------- */
  const HORIZONS = { '1h': 3600e3, '6h': 6 * 3600e3, '24h': 24 * 3600e3, '3j': 3 * 864e5, '7j': 7 * 864e5 };
  const FC_POINTS = 12;
  const hash = s => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) | 0, 17);
  const dayCurve = ts => { const d = new Date(ts); return Math.sin((d.getHours() + d.getMinutes() / 60 - 9) / 24 * 2 * Math.PI); };

  /** Prévision fictive : continue la mesure actuelle avec le cycle jour/nuit et un bruit reproductible. */
  function demoForecast(horizon) {
    const span = HORIZONS[horizon];
    if (!span) throw new Error('Horizon inconnu : ' + horizon);
    const c = snapshot || demoSnapshot(), r = rng(hash(horizon)), now = Date.now();
    let wind = c.wind, dir = c.dir, aqi = c.aqi;
    const points = [];
    for (let i = 1; i <= FC_POINTS; i++) {
      const ts = now + span * i / FC_POINTS, dd = dayCurve(ts) - dayCurve(now);
      wind = clamp(wind + (r() - .5) * 8, 0, 80);
      dir = normDeg(dir + (r() - .5) * 60);
      aqi = clamp(aqi + (r() - .5) * 10, 8, 230);
      points.push({
        t: ts,
        temp: +(c.temp + 4.2 * dd + (r() - .5)).toFixed(1),
        hum: Math.round(clamp(c.hum - 9 * dd + (r() - .5) * 4, 12, 96)),
        aqi: Math.round(aqi), wind: +wind.toFixed(1), dir: Math.round(dir),
        rain: r() > .85 ? +(r() * 6).toFixed(1) : 0
      });
    }
    return { horizon, generatedAt: now, simulated: true, points };
  }

  /** Prévisions pour un horizon ('1h' | '6h' | '24h' | '3j' | '7j') via EnviApi. Retourne une promesse. */
  const forecast = horizon => EnviApi.getForecasts(horizon);

  /* ---------- Historique pour les graphiques (phase 3) ---------- */
  /** [nombre de points, pas en minutes] par période. */
  const HIST = { '1h': [12, 5], '6h': [36, 10], '24h': [48, 30], '7j': [84, 120], '30j': [120, 360] };

  /** Historique fictif : part de la mesure actuelle et remonte le temps (le dernier point = maintenant). */
  function demoHistory(range) {
    const cfg = HIST[range];
    if (!cfg) throw new Error('Période inconnue : ' + range);
    const [n, step] = cfg, r = rng(hash('h' + range)), now = Date.now();
    const c = snapshot || demoSnapshot();
    let wind = c.wind, dir = c.dir, aqi = c.aqi;
    const out = [];
    for (let i = 0; i < n; i++) {
      const ts = now - i * step * 60000, dd = dayCurve(ts) - dayCurve(now), noise = i ? 1 : 0;
      out.unshift({
        t: ts,
        temp: +(c.temp + 4.2 * dd + (r() - .5) * noise).toFixed(1),
        hum: Math.round(clamp(c.hum - 9 * dd + (r() - .5) * 4 * noise, 12, 96)),
        aqi: Math.round(aqi), wind: +wind.toFixed(1), dir: Math.round(dir),
        press: Number.isFinite(c.press) ? +(c.press + 2.5 * Math.sin(ts / 864e5 * 4 * Math.PI) - 2.5 * Math.sin(now / 864e5 * 4 * Math.PI)).toFixed(1) : null,
        // cumul (mm) sur l'intervalle du point : averses rares et courtes
        rain: r() > .9 ? +(r() * 4 * Math.min(1, step / 60)).toFixed(1) : 0
      });
      wind = clamp(wind + (r() - .5) * 5, 0, 80);
      dir = normDeg(dir + (r() - .5) * 40);
      aqi = clamp(aqi + (r() - .5) * 6, 8, 230);
    }
    return out;
  }

  /** Historique pour une période ('1h' | '6h' | '24h' | '7j' | '30j') via EnviApi. Retourne une promesse.
      maxAge : réutilise une réponse récente déjà obtenue (ex. par EnviData) au lieu d'une nouvelle requête. */
  const history = (range, maxAge) => EnviApi.getMeasureHistory(range, maxAge);

  /* ---------- Cycle de vie ---------- */
  D.onTick(() => {
    if (D.CONFIG.USE_API) return; // en mode API le rafraîchissement est géré par le sondage ci-dessous
    stepSim();
    if (snapshot) { snapshot = demoSnapshot(); notify(); }
  });
  if (D.CONFIG.USE_API) {
    // Aucune requête supplémentaire : on réutilise la réponse /api/current déjà obtenue par EnviData (toutes les 10 s)
    D.onTick(() => {
      const j = D.currentRaw();
      if (!j) return;
      snapshot = EnviApi.normalizeCurrent(j);
      notify();
    });
  }

  return {
    KEYS, SECTORS, sectorOf, META, HORIZONS, HIST, fmt, unit,
    load, stats, sensorState, forecast, history,
    /** Générateurs fictifs utilisés par api.js en mode démonstration. */
    demo: { snapshot: demoSnapshot, forecast: demoForecast, history: demoHistory },
    current: () => snapshot,
    onUpdate: f => listeners.push(f)
  };
})();
