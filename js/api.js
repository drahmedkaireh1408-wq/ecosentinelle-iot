/* =========================================================
   ÉcoSentinelle IoT – Couche d'accès aux données (phase 6)
   Chaque fonction retourne une promesse.
   - Mode démonstration (EnviData.CONFIG.USE_API === false) : données simulées
     de js/data.js (température, humidité, signal MQ-135, alertes) complétées
     par js/env-data.js (vent, direction, précipitations, prévisions).
   - Mode API : fetch avec délai maximum de 5 s vers la base du serveur
     (API_BASE sans son suffixe /api) suivie de :
       /api/current, /api/history?range=, /api/forecast?horizon=, /api/alerts
   Le backend n'est pas codé ici.
   Dépend de : EnviData, EnviEnv (chargés avant).
   ========================================================= */
const EnviApi = (() => {
  'use strict';

  const D = EnviData;
  const TIMEOUT_MS = 5000;
  const RANGES = ['1h', '6h', '24h', '7j', '30j'];
  const HORIZONS = ['1h', '6h', '24h', '3j', '7j'];
  const KEYS = ['temp', 'hum', 'aqi', 'wind', 'dir', 'rain', 'press'];

  /** Erreur réseau typée : kind = 'timeout' | 'network' | 'http' | 'format' | 'param'. */
  class ApiError extends Error {
    constructor(kind, message, status) { super(message); this.name = 'ApiError'; this.kind = kind; this.status = status; }
  }

  /** http://localhost:5000/api → http://localhost:5000 (les routes ajoutent /api). */
  const root = () => String(D.CONFIG.API_BASE || '').replace(/\/+$/, '').replace(/\/api$/, '');
  const url = path => root() + path;
  const demoDelay = ms => new Promise(r => setTimeout(r, ms)); // laisse apparaître l'état « chargement »

  /** GET JSON partagé avec EnviData (même URL = une seule requête, réponse réutilisée maxAge ms). */
  async function sharedJSON(path, maxAge) {
    if (typeof D.cachedJSON !== 'function') return getJSON(path);
    try { return await D.cachedJSON(path, maxAge); } catch (e) {
      if (e && e.name === 'AbortError') throw new ApiError('timeout', `Délai de ${TIMEOUT_MS / 1000} s dépassé : ${path}`);
      if (e && e.status) throw new ApiError('http', `HTTP ${e.status} : ${path}`, e.status);
      if (e instanceof SyntaxError) throw new ApiError('format', `Réponse non JSON : ${path}`);
      throw new ApiError('network', `Serveur injoignable : ${path}`);
    }
  }

  /** GET JSON avec délai maximum de 5 s. */
  async function getJSON(path) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
    let res;
    try {
      res = await fetch(url(path), { signal: ctl.signal, credentials: 'same-origin', /* comme js/auth.js */ headers: { Accept: 'application/json' } });
    } catch (e) {
      throw e && e.name === 'AbortError'
        ? new ApiError('timeout', `Délai de ${TIMEOUT_MS / 1000} s dépassé : ${path}`)
        : new ApiError('network', `Serveur injoignable : ${path}`);
    } finally { clearTimeout(timer); }
    if (!res.ok) throw new ApiError('http', `HTTP ${res.status} : ${path}`, res.status);
    try { return await res.json(); } catch { throw new ApiError('format', `Réponse non JSON : ${path}`); }
  }

  /** Point de mesure normalisé : nombres ou null (jamais de chaîne). */
  function point(p) {
    const o = { t: Number(p.t) };
    KEYS.forEach(k => { const v = p[k]; o[k] = v === null || v === undefined || v === '' ? null : Number(v); });
    return o;
  }
  const validPoint = p => p && typeof p === 'object' && Number.isFinite(Number(p.t));

  /* ---------- Fonctions de données ---------- */

  /** Réponse brute de /api/current -> instantané normalisé (aussi utilisé par EnviEnv, sans nouvelle requête). */
  function normalizeCurrent(j) {
    if (!j || typeof j !== 'object' || Array.isArray(j)) throw new ApiError('format', 'Format inattendu : /api/current');
    return { ...point({ ...j, t: j.t ?? Date.now() }), simulated: false, sensors: j.sensors && typeof j.sensors === 'object' ? j.sensors : {} };
  }

  /** Mesures actuelles. */
  async function getCurrentMeasures() {
    if (!D.CONFIG.USE_API) { await demoDelay(350); return EnviEnv.demo.snapshot(); }
    return normalizeCurrent(await sharedJSON('/api/current', 2000));
  }

  /** Historique des mesures pour une période ('1h' | '6h' | '24h' | '7j' | '30j'), ordre chronologique. */
  async function getMeasureHistory(periode = '24h', maxAge = 5000) {
    if (!RANGES.includes(periode)) throw new ApiError('param', 'Période inconnue : ' + periode);
    if (!D.CONFIG.USE_API) { await demoDelay(250); return EnviEnv.demo.history(periode); }
    const rows = await sharedJSON('/api/history?range=' + encodeURIComponent(periode), maxAge);
    if (!Array.isArray(rows)) throw new ApiError('format', 'Format inattendu : /api/history');
    return rows.filter(validPoint).map(point).sort((a, b) => a.t - b.t);
  }

  /** Prévisions pour un horizon ('1h' | '6h' | '24h' | '3j' | '7j'). */
  async function getForecasts(horizon = '24h') {
    if (!HORIZONS.includes(horizon)) throw new ApiError('param', 'Horizon inconnu : ' + horizon);
    if (!D.CONFIG.USE_API) { await demoDelay(300); return EnviEnv.demo.forecast(horizon); }
    const j = await getJSON('/api/forecast?horizon=' + encodeURIComponent(horizon));
    if (!j || !Array.isArray(j.points)) throw new ApiError('format', 'Format inattendu : /api/forecast');
    return { horizon, generatedAt: Number(j.generatedAt) || Date.now(), model: j.model || null, simulated: false, points: j.points.filter(validPoint).map(point).sort((a, b) => a.t - b.t) };
  }

  /**
   * Alertes. Démo : alertes existantes de js/data.js (inchangées).
   * API : tableau { id, type, level, source, t, ... } — les types rain | wind | storm
   * alimentent aussi le centre de notifications météo (voir updateNotifications).
   */
  async function getAlerts() {
    if (!D.CONFIG.USE_API) { await demoDelay(100); return D.alerts().slice(); }
    const rows = await getJSON('/api/alerts');
    if (!Array.isArray(rows)) throw new ApiError('format', 'Format inattendu : /api/alerts');
    return rows.filter(a => a && typeof a === 'object');
  }

  return { getCurrentMeasures, getMeasureHistory, getForecasts, getAlerts, normalizeCurrent, ApiError, RANGES, HORIZONS, url, TIMEOUT_MS };
})();

/* ---------- Raccourcis globaux demandés par la spécification ---------- */
const getCurrentMeasures = () => EnviApi.getCurrentMeasures();
const getMeasureHistory = periode => EnviApi.getMeasureHistory(periode);
const getForecasts = horizon => EnviApi.getForecasts(horizon);
const getAlerts = () => EnviApi.getAlerts();

/* =========================================================
   Fonctions de mise à jour (à appeler après connexion du backend,
   ou depuis la console : updateCards(), updateCharts()…).
   Chaque module gère lui-même ses états chargement / erreur / données ;
   ces fonctions ne rejettent jamais (la page n'est jamais bloquée).
   ========================================================= */
const safeUpdate = (name, fn) => Promise.resolve().then(fn).then(() => true, e => { console.warn(`[${name}]`, e); return false; });

/** Recharge les six cartes environnementales. */
function updateCards() { return safeUpdate('updateCards', () => typeof EnviCards !== 'undefined' && EnviCards.refresh()); }
/** Recharge les graphiques (période actuellement choisie). */
function updateCharts() { return safeUpdate('updateCharts', () => typeof EnviCharts !== 'undefined' && EnviCharts.refresh()); }
/** Recharge les prévisions (horizon actuellement choisi). */
function updateForecasts() { return safeUpdate('updateForecasts', () => typeof EnviForecast !== 'undefined' && EnviForecast.refresh()); }
/**
 * Met à jour le centre de notifications météo : alertes du serveur (types rain | wind | storm),
 * mesures actuelles et prévisions. L'anti-répétition de 10 minutes s'applique.
 */
function updateNotifications() {
  return safeUpdate('updateNotifications', async () => {
    if (typeof EnviNotify === 'undefined') return;
    const N = EnviNotify;
    const [alerts, fc] = await Promise.allSettled([getAlerts(), getForecasts(NOTIFY_THRESHOLDS.forecastHorizon)]);
    if (alerts.status === 'fulfilled') {
      alerts.value.forEach(a => {
        if (!N.TYPES.includes(a.type) || !N.LEVELS.includes(a.level)) return; // autres alertes : page « Alertes »
        N.create({ type: a.type, level: a.level }, N.SOURCES.includes(a.source) ? a.source : 'measured');
      });
    }
    N.check(EnviEnv.current());
    if (fc.status === 'fulfilled') N.checkForecast(fc.value);
    if (typeof EnviNotifyCenter !== 'undefined') EnviNotifyCenter.render();
    if (alerts.status === 'rejected') throw alerts.reason;
  });
}
