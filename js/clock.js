/* =========================================================
   Horloge et salutation d'ÉcoSentinelle IoT — fuseau OFFICIEL « Africa/Djibouti » (UTC+3, sans heure d'été).
   Indépendant du fuseau du navigateur et du profil. Mise à jour chaque seconde, sans recharger la page.
   Éléments pris en charge (n'importe quelle page) :
     [data-clock-time]      heure « HH:mm:ss »
     [data-clock-greeting]  salutation ; data-name="Prénom" ajoute « , Prénom »
   Salutations : 05:00-11:29 Bonjour · 11:30-14:19 Bon midi · 14:20-17:59 Bon après-midi · 18:00-04:59 Bonsoir
   ========================================================= */
const EnviClock = (() => {
  const ZONE = 'Africa/Djibouti';
  const FMT = new Intl.DateTimeFormat('en-GB', { timeZone: ZONE, hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const FALLBACK = { morning: 'Bonjour', noon: 'Bon midi', afternoon: 'Bon après-midi', evening: 'Bonsoir' };

  /** Heure, minute, seconde à Djibouti pour l'instant donné (Date ou ms). */
  function parts(at = Date.now()) {
    const o = {};
    FMT.formatToParts(new Date(at)).forEach(p => { if (p.type !== 'literal') o[p.type] = Number(p.value); });
    return { h: o.hour % 24, m: o.minute, s: o.second };
  }
  const pad = n => String(n).padStart(2, '0');
  const time = at => { const p = parts(at); return `${pad(p.h)}:${pad(p.m)}:${pad(p.s)}`; };

  /** Période de la journée pour une heure et une minute données. */
  function period(h, m) {
    const mins = h * 60 + m;
    if (mins >= 5 * 60 && mins < 11 * 60 + 30) return 'morning';     // 05:00 - 11:29
    if (mins >= 11 * 60 + 30 && mins < 14 * 60 + 20) return 'noon';  // 11:30 - 14:19
    if (mins >= 14 * 60 + 20 && mins < 18 * 60) return 'afternoon';  // 14:20 - 17:59
    return 'evening';                                                // 18:00 - 04:59
  }
  const periodAt = at => { const p = parts(at); return period(p.h, p.m); };

  const tr = key => {
    try { if (typeof EnviI18n !== 'undefined') { const v = EnviI18n.t('clock.' + key); if (v && v !== 'clock.' + key) return v; } } catch { /* repli */ }
    return FALLBACK[key];
  };
  const greeting = at => tr(periodAt(at));

  function paint(at = Date.now()) {
    const t = time(at), g = greeting(at);
    document.querySelectorAll('[data-clock-time]').forEach(el => {
      if (el.textContent !== t) el.textContent = t;
      if (el.tagName === 'TIME') el.setAttribute('datetime', t);
    });
    document.querySelectorAll('[data-clock-greeting]').forEach(el => {
      const text = el.dataset.name ? `${g}, ${el.dataset.name}` : g;
      if (el.textContent !== text) el.textContent = text;
    });
  }

  let timer = null;
  function start() {
    if (timer) return;
    const tick = () => { paint(); timer = setTimeout(tick, 1000 - (Date.now() % 1000) + 5); }; // calé sur le début de chaque seconde
    tick();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) paint(); });  // rattrapage après un onglet en veille
    if (typeof EnviI18n !== 'undefined' && EnviI18n.onChange) EnviI18n.onChange(() => paint());
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  }
  return { ZONE, parts, time, period, periodAt, greeting, refresh: paint };
})();
if (typeof module !== 'undefined') module.exports = EnviClock;
