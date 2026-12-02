/* =========================================================
   ÉcoSentinelle IoT – Service worker (PWA)
   Règles de sécurité et de fraîcheur :
   - /api/* et /auth/* : JAMAIS mis en cache (mesures, sessions, codes) : réseau uniquement.
   - Réponses « Cache-Control: no-store » (tableau de bord et ses scripts, réservés aux sessions) : jamais en cache.
   - Pages publiques : réseau d'abord, copie locale si le réseau est coupé, sinon page « hors ligne »
     qui se recharge seule (reconnexion automatique).
   - Scripts et styles publics : réseau d'abord, copie locale si le réseau est coupé.
   - Autres fichiers statiques publics (images, manifeste) : copie locale immédiate, mise à jour en arrière-plan.
   - Ressources d'autres origines (Chart.js, polices, cartes) : non interceptées.
   ========================================================= */
const VERSION = 'ecosentinelle-v7'; // v7 : scripts/styles réseau d'abord (traductions toujours à jour)
const SHELL = ['/index.html', '/css/common.css', '/css/auth.css', '/js/i18n.js', '/js/auth.js', '/js/pwa.js',
  '/assets/logo.svg', '/assets/icons/icon-192.png', '/manifest.webmanifest'];

const OFFLINE_HTML = `<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="15">
<title>Hors ligne · ÉcoSentinelle IoT</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0a2147;color:#e2e8f0;font-family:system-ui,sans-serif;text-align:center;padding:24px}
h1{color:#10b981;font-size:1.4rem}p{max-width:420px;line-height:1.5}</style></head>
<body><main><h1>ÉcoSentinelle IoT</h1><p>Connexion au serveur impossible pour le moment.<br>
Nouvel essai automatique toutes les 15 secondes.</p><p lang="en"><small>Server unreachable — retrying automatically.</small></p></main></body></html>`;

self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const cacheable = res => res && res.ok && res.type === 'basic' && !/no-store|private/i.test(res.headers.get('Cache-Control') || '');

async function store(req, res) {
  if (!cacheable(res)) return;
  const c = await caches.open(VERSION);
  await c.put(req, res.clone());
}

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/auth/')) return;  // jamais en cache

  if (req.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const res = await fetch(req);
        store(req, res).catch(() => {});
        return res;
      } catch {
        return (await caches.match(req)) ||
          new Response(OFFLINE_HTML, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
      }
    })());
    return;
  }

  // scripts et styles (traductions comprises) : réseau d'abord, copie locale seulement hors ligne,
  // pour qu'une mise à jour soit visible dès le premier chargement (jamais de clés de traduction manquantes)
  if (/\.(js|css)$/.test(url.pathname)) {
    event.respondWith(fetch(req).then(res => { store(req, res).catch(() => {}); return res; })
      .catch(async () => (await caches.match(req)) || Response.error()));
    return;
  }

  event.respondWith((async () => {
    const cached = await caches.match(req);
    const network = fetch(req).then(res => { store(req, res).catch(() => {}); return res; });
    if (cached) { event.waitUntil(network.catch(() => {})); return cached; }
    return network;
  })());
});
