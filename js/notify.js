/* =========================================================
   ÉcoSentinelle IoT – Notifications météorologiques
   Phase 4 : moteur (types, niveaux, seuils, messages, source, API Notification).
   Phase 5 : centre de notifications (voir plus bas).
   Indépendant de la page « Alertes » et du réglage browserNotif existants.
   Dépend de : EnviI18n, EnviData, EnviEnv.
   ========================================================= */

/**
 * SEUILS PROVISOIRES, À VALIDER.
 * Valeurs de travail pour la démonstration : ce ne sont PAS des seuils officiels
 * (à faire valider par un service météorologique compétent avant tout usage réel).
 * rain : cumul sur la dernière heure (mm) ; wind : vitesse (km/h).
 * storm : conditions de risque = vent ET pluie atteints en même temps.
 */
const NOTIFY_THRESHOLDS = Object.freeze({
  status: 'provisoires, à valider',
  rain: Object.freeze({ unit: 'mm/h', info: 2, vigilance: 10, danger: 30 }),
  wind: Object.freeze({ unit: 'km/h', info: 30, vigilance: 50, danger: 75 }),
  storm: Object.freeze({
    info: Object.freeze({ wind: 40, rain: 5 }),
    vigilance: Object.freeze({ wind: 55, rain: 15 }),
    danger: Object.freeze({ wind: 75, rain: 30 })
  }),
  forecastHorizon: '24h',          // horizon de prévision surveillé
  forecastEveryMs: 10 * 60000      // fréquence de vérification des prévisions
});

const EnviNotify = (() => {
  'use strict';

  const I = EnviI18n, D = EnviData, E = EnviEnv;
  const t = (k, v) => I.t(k, v);
  const TH = NOTIFY_THRESHOLDS;
  const TYPES = ['rain', 'wind', 'storm'];
  const LEVELS = ['info', 'vigilance', 'danger'];
  const SOURCES = ['simulated', 'measured', 'forecast'];
  const RANK = { info: 1, vigilance: 2, danger: 3 };

  /* ---------- Évaluation des seuils ---------- */
  function levelFor(v, th) {
    if (!Number.isFinite(v)) return null;
    if (v >= th.danger) return 'danger';
    if (v >= th.vigilance) return 'vigilance';
    if (v >= th.info) return 'info';
    return null;
  }
  function stormLevel(wind, rain) {
    if (!Number.isFinite(wind) || !Number.isFinite(rain)) return null;
    for (const lv of ['danger', 'vigilance', 'info']) {
      if (wind >= TH.storm[lv].wind && rain >= TH.storm[lv].rain) return lv;
    }
    return null;
  }

  /** Conditions détectées pour une mesure { wind, rain } → [{ type, level, value }]. */
  function evaluate(m) {
    const out = [];
    const r = levelFor(Number(m.rain), TH.rain);
    if (r) out.push({ type: 'rain', level: r, value: Number(m.rain) });
    const w = levelFor(Number(m.wind), TH.wind);
    if (w) out.push({ type: 'wind', level: w, value: Number(m.wind) });
    const s = stormLevel(Number(m.wind), Number(m.rain));
    if (s) out.push({ type: 'storm', level: s });
    return out;
  }

  /** Pour une prévision : niveau maximal atteint sur l'horizon, par type. */
  function evaluateForecast(fc) {
    const best = {};
    (fc.points || []).forEach(p => evaluate(p).forEach(c => {
      if (!best[c.type] || RANK[c.level] > RANK[best[c.type].level]) best[c.type] = { ...c, at: p.t };
    }));
    return Object.values(best);
  }

  /* ---------- Textes (toujours traduits à l'affichage, jamais figés) ---------- */
  const title = n => t('nt.type.' + n.type);
  /** Message fixe par type : le risque de tempête reste toujours au conditionnel. */
  const message = n => t('nt.msg.' + n.type);
  const levelLabel = n => t('nt.lv.' + n.level);
  const sourceLabel = n => t('nt.src.' + n.source) + (n.source === 'forecast' && n.simulated ? ' · ' + t('env.sim') : '');

  /* ---------- Création et diffusion ---------- */
  const listeners = [];
  const nid = () => 'n' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  /** Filtre optionnel (anti-répétition, interrupteur) branché par le centre de notifications. */
  let gate = () => true;

  function create(cond, source, extra = {}) {
    if (!TYPES.includes(cond.type) || !LEVELS.includes(cond.level) || !SOURCES.includes(source)) return null;
    const n = { id: nid(), type: cond.type, level: cond.level, source, t: Date.now(), read: false, ...extra };
    if (!gate(n)) return null;
    listeners.forEach(f => { try { f(n); } catch (e) { console.error(e); } });
    showBrowser(n);
    return n;
  }

  /** Vérifie une mesure. Source : « Données simulées » en démo, « Mesures réelles » en mode API. */
  function check(snap) {
    if (!snap) return [];
    const source = snap.simulated ? 'simulated' : 'measured';
    return evaluate(snap).map(c => create(c, source)).filter(Boolean);
  }
  function checkForecast(fc) {
    if (!fc) return [];
    return evaluateForecast(fc).map(c => create(c, 'forecast', { simulated: !!fc.simulated, at: c.at })).filter(Boolean);
  }

  /* ---------- API Notification du navigateur ---------- */
  const LS_BROWSER = 'ecosentinelle.notif.browser';
  const supported = () => typeof Notification !== 'undefined' && typeof Notification.requestPermission === 'function';
  let browserOn = (() => { try { return localStorage.getItem(LS_BROWSER) === '1'; } catch { return false; } })();

  /** 'unsupported' | 'default' | 'denied' | 'granted' (+ activé par l'utilisateur dans cette application). */
  function browserState() {
    if (!supported()) return 'unsupported';
    if (Notification.permission === 'granted') return browserOn ? 'granted' : 'default';
    return Notification.permission;
  }

  /** À appeler UNIQUEMENT depuis un clic sur « Activer les notifications du navigateur ». */
  async function enableBrowser() {
    if (!supported()) return 'unsupported';
    let p = Notification.permission;
    if (p === 'default') {
      try { p = await Notification.requestPermission(); } catch { p = 'denied'; }
    }
    browserOn = p === 'granted';
    try { localStorage.setItem(LS_BROWSER, browserOn ? '1' : '0'); } catch { /* stockage indisponible */ }
    return browserState();
  }
  function disableBrowser() {
    browserOn = false;
    try { localStorage.setItem(LS_BROWSER, '0'); } catch { /* stockage indisponible */ }
  }

  function showBrowser(n) {
    if (browserState() !== 'granted') return; // refusé ou non supporté : reste dans l'application
    try {
      new Notification(`${title(n)} · ${levelLabel(n)}`, { body: `${message(n)}\n${sourceLabel(n)}`, tag: 'ecosentinelle-' + n.type + '-' + n.level, icon: 'assets/logo.svg' });
    } catch { /* certains navigateurs mobiles exigent un service worker : notification gardée dans l'application */ }
  }

  /* ---------- Surveillance ---------- */
  function watchForecast() {
    E.forecast(TH.forecastHorizon).then(checkForecast).catch(() => { /* prévisions indisponibles : rien à signaler */ });
  }
  E.onUpdate(check);
  setTimeout(watchForecast, 1500);
  setInterval(watchForecast, TH.forecastEveryMs);

  return {
    THRESHOLDS: TH, TYPES, LEVELS, SOURCES,
    evaluate, evaluateForecast, check, checkForecast, create,
    title, message, levelLabel, sourceLabel,
    enableBrowser, disableBrowser, browserState,
    onNotify: f => listeners.push(f),
    setGate: f => { gate = f; }
  };
})();

/* =========================================================
   Phase 5 : centre de notifications météo
   Icône « Météo » à côté de la cloche existante (panneau d'alertes inchangé).
   Stockage temporaire localStorage (préfixe « ecosentinelle. »), 50 au maximum.
   Anti-répétition : même type et même niveau → pas recréée pendant 10 minutes.
   ========================================================= */
const EnviNotifyCenter = (() => {
  'use strict';

  const I = EnviI18n, N = EnviNotify;
  const t = (k, v) => I.t(k, v);
  const LS = { list: 'ecosentinelle.notifications', enabled: 'ecosentinelle.notif.enabled', fired: 'ecosentinelle.notif.lastFired' };
  const MAX = 50;
  const REPEAT_MS = 10 * 60000;
  const $ = id => document.getElementById(id);

  let storageError = null; // 'corrupt' | 'quota' | 'unavailable' | null

  /* ---------- Stockage ---------- */
  function read(key, fallback) {
    let raw;
    try { raw = localStorage.getItem(key); } catch { storageError = 'unavailable'; return fallback; }
    if (raw === null) return fallback;
    try { return JSON.parse(raw); } catch {
      console.warn('[notifications] données corrompues, réinitialisation :', key);
      storageError = 'corrupt';
      try { localStorage.removeItem(key); } catch { /* ignore */ }
      return fallback;
    }
  }
  /** Écrit ; en cas de quota dépassé, réduit la liste de moitié et réessaie une fois. */
  function write(key, value) {
    // Le message « stockage plein » reste affiché pour la session : il explique les suppressions.
    try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch (e) {
      const quota = e && (e.name === 'QuotaExceededError' || e.code === 22 || e.code === 1014);
      if (storageError !== 'unavailable' && quota && key === LS.list && Array.isArray(value) && value.length > 1) {
        list = value.slice(0, Math.ceil(value.length / 2));
        try { localStorage.setItem(key, JSON.stringify(list)); storageError = 'quota'; return true; } catch { /* abandon */ }
      }
      // navigation privée : la lecture a déjà échoué → « indisponible » prime sur « plein »
      if (storageError !== 'unavailable') storageError = quota ? 'quota' : 'unavailable';
      return false; // les notifications restent en mémoire pour cette session
    }
  }
  const valid = n => n && typeof n === 'object' && typeof n.id === 'string' && Number.isFinite(n.t) &&
    N.TYPES.includes(n.type) && N.LEVELS.includes(n.level) && N.SOURCES.includes(n.source);

  let list = (() => {
    const v = read(LS.list, []);
    if (!Array.isArray(v)) { storageError = 'corrupt'; return []; }
    const ok = v.filter(valid);
    if (ok.length !== v.length) storageError = 'corrupt'; // entrées invalides écartées
    return ok.sort((a, b) => b.t - a.t).slice(0, MAX);
  })();
  let fired = (() => { const v = read(LS.fired, {}); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; })();
  let enabled = read(LS.enabled, true) !== false;
  const save = () => write(LS.list, list);

  /* ---------- Anti-répétition et interrupteur (filtre du moteur) ---------- */
  N.setGate(n => {
    if (!enabled) return false;
    const key = n.type + '-' + n.level, now = Date.now();
    if (fired[key] && now - fired[key] < REPEAT_MS) return false;
    fired[key] = now;
    // purge des entrées périmées pour garder la clé petite
    Object.keys(fired).forEach(k => { if (now - fired[k] >= REPEAT_MS) delete fired[k]; });
    write(LS.fired, fired);
    return true;
  });
  N.onNotify(n => {
    list.unshift({ id: n.id, type: n.type, level: n.level, source: n.source, t: n.t, read: false, simulated: !!n.simulated, at: n.at });
    list = list.slice(0, MAX);
    save(); render();
  });

  /* ---------- Actions ---------- */
  function markRead(id) { const n = list.find(x => x.id === id); if (n && !n.read) { n.read = true; save(); } render(); }
  function remove(id) { list = list.filter(x => x.id !== id); save(); render(); }
  function markAllRead() { list.forEach(n => { n.read = true; }); save(); render(); }
  function setEnabled(on) { enabled = !!on; write(LS.enabled, enabled); render(); }
  const unread = () => list.filter(n => !n.read).length;

  /* ---------- Rendu ---------- */
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const PILL = { info: 'info', vigilance: 'warn', danger: 'crit' };
  const fmtDate = ts => new Date(ts).toLocaleString(I.locale(), EnviTime.opts({ day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }));

  function item(n) {
    const when = n.source === 'forecast' && n.at ? ` · ${esc(t('nt.expected', { d: fmtDate(n.at) }))}` : '';
    return `
      <div class="wx-item lv-${n.level}${n.read ? '' : ' unread'}" data-id="${esc(n.id)}">
        <div class="wx-line"><span class="pill ${PILL[n.level]}">${esc(N.levelLabel(n))}</span><b>${esc(N.title(n))}</b></div>
        <p>${esc(N.message(n))}</p>
        <small><time datetime="${new Date(n.t).toISOString()}">${esc(fmtDate(n.t))}</time> · ${esc(N.sourceLabel(n))}${when}</small>
        <div class="wx-act">
          ${n.read ? '' : `<button type="button" class="link-btn" data-act="read">${esc(t('nt.markRead'))}</button>`}
          <button type="button" class="link-btn wx-del" data-act="del" aria-label="${esc(t('nt.delete'))} : ${esc(N.title(n))}">${esc(t('nt.delete'))}</button>
        </div>
      </div>`;
  }

  function renderBrowser() {
    const btn = $('wxBrowserBtn'), msg = $('wxBrowserMsg');
    if (!btn) return;
    const s = N.browserState();
    btn.textContent = t(s === 'granted' ? 'nt.browserOff' : 'nt.browserBtn');
    btn.disabled = s === 'unsupported';
    msg.textContent = s === 'default' ? '' : t('nt.b.' + s);
    msg.className = 'wx-bstate' + (s === 'granted' ? ' ok' : s === 'default' ? '' : ' warn');
  }

  function render() {
    const box = $('wxList'), badge = $('wxBadge');
    if (!box) return;
    const n = unread();
    badge.hidden = n === 0;
    badge.textContent = n > 99 ? '99+' : String(n);
    $('wxBtn').setAttribute('aria-label', t('nt.btn') + (n ? ` (${t('nt.unread', { n })})` : ''));
    $('wxEnabled').checked = enabled;
    $('wxReadAll').disabled = n === 0;
    const err = storageError ? `<p class="wx-err" role="alert">${esc(t('nt.st.' + storageError))}</p>` : '';
    const off = enabled ? '' : `<p class="wx-off">${esc(t('nt.disabled'))}</p>`;
    box.innerHTML = err + off + (list.length ? list.map(item).join('') : `<p class="notif-empty">${esc(t('nt.empty'))}</p>`);
    renderBrowser();
  }

  /* ---------- Interface ---------- */
  function setOpen(open) {
    const btn = $('wxBtn'), panel = $('wxPanel');
    if (open) {
      // même comportement que les menus existants : un seul menu ouvert à la fois
      document.querySelectorAll('.dropdown.open').forEach(d => d.classList.remove('open'));
      document.querySelectorAll('.dd-wrap [aria-expanded="true"]').forEach(b => b.setAttribute('aria-expanded', 'false'));
    }
    panel.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', String(open));
    if (open) render();
  }

  function bind() {
    const btn = $('wxBtn'), panel = $('wxPanel');
    if (!btn || !panel) return;
    btn.addEventListener('click', e => { e.stopPropagation(); setOpen(!panel.classList.contains('open')); });
    // les clics internes ne doivent pas fermer le panneau (le rendu peut détacher la cible)
    panel.addEventListener('click', e => {
      e.stopPropagation();
      const b = e.target.closest && e.target.closest('[data-act]');
      if (!b) return;
      const id = b.closest('[data-id]').dataset.id;
      if (b.dataset.act === 'read') markRead(id); else remove(id);
    });
    $('wxReadAll').addEventListener('click', markAllRead);
    $('wxEnabled').addEventListener('change', e => setEnabled(e.target.checked));
    $('wxBrowserBtn').addEventListener('click', async () => {
      if (N.browserState() === 'granted') N.disableBrowser(); else await N.enableBrowser();
      renderBrowser();
    });
    // Échap : le gestionnaire existant retire déjà la classe « open » ; on resynchronise et on rend le focus
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && btn.getAttribute('aria-expanded') === 'true') { setOpen(false); btn.focus(); } });
    // fermeture par le gestionnaire existant (clic extérieur) : resynchronise aria-expanded
    document.addEventListener('click', () => btn.setAttribute('aria-expanded', String(panel.classList.contains('open'))));
  }

  bind();
  I.onChange(render);
  render();
  setInterval(render, 60000); // heures relatives et état du navigateur

  return { list: () => list, unread, markRead, remove, markAllRead, setEnabled, enabled: () => enabled, render, REPEAT_MS, MAX };
})();
