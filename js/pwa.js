/* =========================================================
   ÉcoSentinelle IoT – Enregistrement du service worker (PWA)
   Le navigateur n'autorise les service workers que dans un contexte sécurisé :
   https://… ou http://localhost / 127.0.0.1. Ailleurs (ex. http://192.168.x.x), l'application
   fonctionne normalement, sans installation ni mode hors ligne.
   ========================================================= */
(() => {
  'use strict';
  if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' })
      .then(reg => { reg.update().catch(() => {}); })
      .catch(err => console.warn('[PWA] service worker non enregistré :', err && err.message ? err.message : err));
  });
})();
