/* =========================================================
   ÉcoSentinelle IoT – Authentification (client)
   Mode démonstration (DEMO = true) : comptes et session dans ce navigateur (localStorage / sessionStorage).
   Les mots de passe ne sont jamais stockés en clair : seuls un sel aléatoire et un hash PBKDF2 sont enregistrés.
   DEMO = false : comptes gérés par le serveur Flask (dossier server/), session en cookie HttpOnly.
   ========================================================= */
const EnviUI = (() => {
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icons = { ok: 'check', warn: 'alert', err: 'x', info: 'info' };
  function toast(msg, type = 'info', title = '', ms = 4800) {
    const wrap = document.getElementById('toastWrap');
    if (!wrap) return;
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.setAttribute('role', type === 'err' ? 'alert' : 'status');
    el.innerHTML = `<span class="toast-ic"><svg class="ic"><use href="#i-${icons[type] || 'info'}"/></svg></span><div>${title ? `<strong>${esc(title)}</strong>` : ''}<p>${esc(msg)}</p></div>`;
    wrap.appendChild(el);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 320); }, ms);
    while (wrap.children.length > 4) wrap.firstChild.remove();
  }
  return { toast, esc };
})();

const EnviAuth = (() => {
  const DEMO = false; // false : comptes et sessions gérés par le backend Flask + MySQL (dossier backend/)
  const UK = 'ecosentinelle_users', SKEY = 'ecosentinelle_session';
  /* Compte de démonstration toujours disponible (recréé au chargement s'il a été supprimé). */
  const DEMO_ACCOUNT = { name: 'Ahmed Kaireh Mohamed', email: 'ahmed@envimonitor.dj', password: 'Admin@2026', role: 'Administrateur' };
  const T = (k, v) => (typeof EnviI18n !== 'undefined' ? EnviI18n.t(k, v) : k); // messages traduits (js/i18n.js)
  const fail = (key, field) => ({ ok: false, key, field, error: T(key) });

  const norm = e => String(e || '').trim().toLowerCase();
  const isEmail = e => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(String(e || '').trim());
  const isGmail = e => /^[^\s@]+@gmail\.com$/.test(norm(e));
  const isDemoEmail = e => norm(e) === DEMO_ACCOUNT.email;
  /* Seules les adresses Gmail sont acceptées, plus l'adresse du compte de démonstration. */
  const allowedEmail = e => isGmail(e) || isDemoEmail(e);

  const readUsers = () => { try { return JSON.parse(localStorage.getItem(UK) || '[]'); } catch { return []; } };
  const writeUsers = l => localStorage.setItem(UK, JSON.stringify(l));
  const findUser = email => readUsers().find(u => u.email === norm(email)) || null; // e-mails stockés en minuscules
  const pub = ({ hash, salt, ...u }) => ({ ...u, has_password: true });
  const rid = () => 'u' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

  /* ---------------------------------------------------------
     Hachage côté navigateur pour la démo. Le backend doit le remplacer.
     PBKDF2-SHA-256, 100 000 itérations, sel aléatoire de 16 octets.
     --------------------------------------------------------- */
  const toHex = buf => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
  const fromHex = s => new Uint8Array(s.match(/../g).map(h => parseInt(h, 16)));
  const newSalt = () => toHex(crypto.getRandomValues(new Uint8Array(16)));
  async function hashPw(password, saltHex) {
    if (!(window.crypto && crypto.subtle)) throw new Error('crypto'); // contexte non sécurisé (http distant)
    const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(password), 'PBKDF2', false, ['deriveBits']);
    const bits = await crypto.subtle.deriveBits({ name: 'PBKDF2', salt: fromHex(saltHex), iterations: 100000, hash: 'SHA-256' }, key, 256);
    return toHex(bits);
  }
  const sameHash = (a, b) => { if (a.length !== b.length) return false; let d = 0; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };
  const DUMMY_SALT = '00000000000000000000000000000000';
  /* Vérifie un mot de passe ; le hash est toujours calculé pour que la durée ne révèle pas si le compte existe. */
  async function verify(email, password) {
    const u = findUser(email);
    const h = await hashPw(password, u ? u.salt : DUMMY_SALT);
    return u && sameHash(h, u.hash) ? u : null;
  }

  /* Création de compte : une seule vérification pour l'inscription. */
  async function createUser({ name, email, password, role, provider }) {
    if (!allowedEmail(email)) return fail('auth.err.gmail', 'email');
    if (findUser(email)) return fail('auth.err.exists', 'email');
    const salt = newSalt();
    const hash = await hashPw(password, salt);
    const list = readUsers();
    if (list.some(u => u.email === norm(email))) return fail('auth.err.exists', 'email'); // relu après le hachage
    const u = { id: rid(), name: String(name).trim(), email: norm(email), role: role || 'Utilisateur', provider: provider || 'email', photo: '', created: Date.now(), salt, hash };
    list.push(u); writeUsers(list);
    return { ok: true, user: pub(u) };
  }
  async function ensureDemo() {
    if (findUser(DEMO_ACCOUNT.email)) return;
    await createUser({ ...DEMO_ACCOUNT });
  }

  const readSim = () => { try { return JSON.parse(sessionStorage.getItem(SKEY) || localStorage.getItem(SKEY) || 'null'); } catch { return null; } };
  /* « Rester connecté » coché : localStorage (persiste) ; sinon sessionStorage (fermé avec l'onglet). */
  const storeSim = (id, remember) => {
    sessionStorage.removeItem(SKEY); localStorage.removeItem(SKEY);
    (remember ? localStorage : sessionStorage).setItem(SKEY, JSON.stringify({ id }));
  };
  const simUser = () => { const s = readSim(); const u = s && readUsers().find(x => x.id === s.id); return u ? pub(u) : null; };

  let user = null;   // utilisateur connecté
  let csrf = '';

  /* Appel JSON vers l'API Flask (DEMO = false uniquement). */
  async function api(method, url, data) {
    const send = () => fetch(url, {
      method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    let res = await send();
    if (res.status === 403) {
      const j = await res.clone().json().catch(() => ({}));
      if (j.csrf === true) { await api('GET', '/api/auth/csrf'); res = await send(); }
    }
    let j;
    try { j = await res.json(); } catch { throw new Error('network'); }
    // 502 / 503 avec un code (ex. SMTP non configuré ou en échec) : erreur explicite, transmise à l'appelant
    if ((res.status >= 500 && !(j && j.code)) || (j && typeof j !== 'object')) throw new Error('network');
    if (Array.isArray(j)) return { status: res.status, data: j }; // ex. GET /api/stations
    if (typeof j.csrf === 'string') csrf = j.csrf;
    return { status: res.status, ...j };
  }

  /* Serveur injoignable (redémarrage de Flask, coupure réseau) ≠ « pas de session » :
     on réessaie avant de conclure, et la page de connexion revérifie ensuite toute seule (voir authPage). */
  let reachable = true;
  async function recheck() {
    try { user = (await api('GET', '/api/auth/me')).user || null; reachable = true; } catch { user = null; reachable = false; }
    return user;
  }
  const ready = (async () => {
    if (DEMO) {
      try { await ensureDemo(); } catch (e) { console.error('[ÉcoSentinelle] compte démo non créé :', e); }
      user = simUser(); return;
    }
    for (let i = 0; i < 3; i++) {
      await recheck();
      if (reachable) break;
      await new Promise(r => setTimeout(r, 1500));
    }
  })();

  const getSession = () => user;
  const serverReachable = () => reachable;
  function requireSession() {
    if (!user) { location.replace('index.html'); return null; }
    return user;
  }

  async function login(email, password, remember) {
    if (DEMO) {
      const u = await verify(email, password);
      if (!u) return fail('auth.err.invalid');
      storeSim(u.id, remember); user = pub(u);
      return { ok: true, user };
    }
    // timezone : fuseau du navigateur, enregistré par le serveur si le profil n'en a pas encore
    const r = await api('POST', '/api/auth/login', { email, password, remember: !!remember, timezone: EnviTime.browser(), lang: lang() });
    // 202 : mot de passe correct, code de connexion (2FA) envoyé par e-mail — aucune session avant sa validation
    if (r.status === 202 && r.mfaRequired) return { ok: false, mfa: true, email: r.email, expiresIn: r.expiresIn };
    if (!r.user) return { ok: false, error: r.error || T('auth.err.invalid'), code: r.code, status: r.status };
    user = r.user; return { ok: true, user };
  }
  const loginVerify = async code => {
    const r = await api('POST', '/api/auth/login/verify', { code });
    if (r.user) { user = r.user; return { ok: true, user }; }
    return { ok: false, error: r.error, code: r.code, status: r.status };
  };
  const loginResend = async () => result(await api('POST', '/api/auth/login/resend', { lang: lang() }));
  const loginCancel = async () => { try { await api('POST', '/api/auth/login/cancel', {}); } catch { /* sans importance */ } };
  const loginStatus = async () => { try { return await api('GET', '/api/auth/login/status'); } catch { return { pending: false }; } };
  const lang = () => (typeof EnviI18n !== 'undefined' ? EnviI18n.lang() : 'fr');
  const result = r => (r.ok ? { ok: true, ...r } : { ok: false, field: r.field, error: r.error, code: r.code, status: r.status });
  /* Inscription : le serveur envoie un code à 6 chiffres par e-mail ; aucune connexion avant sa vérification.
     Réponse 202 identique que l'adresse soit nouvelle ou déjà enregistrée. */
  async function register({ name, email, password, provider }) {
    if (DEMO) return createUser({ name, email, password, provider });
    const r = await api('POST', '/api/auth/register', { name, email, password, timezone: EnviTime.browser(), lang: lang() });
    return r.status === 202 && r.ok ? { ok: true, codeSent: true, email: r.email, expiresIn: r.expiresIn } : result(r);
  }
  /* Comptes et récupération : e-mails réels envoyés par le serveur (SMTP). Aucune simulation. */
  const verifyCode = async (email, code) => result(await api('POST', '/api/auth/verify-code', { email, code }));
  const resendCode = async email => result(await api('POST', '/api/auth/resend-code', { email, lang: lang() }));
  const resendVerification = resendCode;
  const verifyEmail = async token => result(await api('POST', '/api/auth/verify-email', { token }));
  const forgotPassword = async email => result(await api('POST', '/api/auth/forgot-password', { email, lang: lang() }));
  const resetStatus = async token => { const r = await api('POST', '/api/auth/reset-password/status', { token }); return r.valid ? { ok: true } : result(r); };
  const resetPassword = async (token, password) => result(await api('POST', '/api/auth/reset-password', { token, password, lang: lang() }));
  async function logout() {
    if (DEMO) { sessionStorage.removeItem(SKEY); localStorage.removeItem(SKEY); user = null; return; } // ne supprime que la session, pas les comptes
    try { await api('POST', '/api/auth/logout'); } catch { /* le cookie expirera de toute façon */ }
    user = null;
  }

  async function updateProfile(patch) {
    if (DEMO) {
      const list = readUsers(), i = list.findIndex(x => x.id === user.id);
      if (i < 0) return { ok: false, error: T('auth.err.noAccount') };
      if (patch.name !== undefined) list[i].name = String(patch.name).trim();
      if (patch.photo !== undefined) list[i].photo = patch.photo || '';
      try { writeUsers(list); } catch { return { ok: false, error: T('auth.err.storageFull') }; }
      user = pub(list[i]); return { ok: true, user };
    }
    const r = await api('PATCH', '/api/auth/profile', patch);
    if (!r.user) return { ok: false, error: r.error || T('auth.err.update') };
    user = r.user; return { ok: true, user };
  }
  async function changePassword(current, next) {
    if (DEMO) {
      const list = readUsers(), i = list.findIndex(x => x.id === user.id);
      if (i < 0) return { ok: false, error: T('auth.err.noAccount') };
      if (isDemoEmail(list[i].email)) return { ok: false, error: T('auth.err.demoLocked') };
      if (!sameHash(await hashPw(current, list[i].salt), list[i].hash)) return { ok: false, field: 'current', error: T('auth.err.currentPw') };
      list[i].salt = newSalt(); list[i].hash = await hashPw(next, list[i].salt); writeUsers(list);
      return { ok: true };
    }
    const r = await api('POST', '/api/auth/password', { current, new: next });
    return r.ok ? { ok: true } : { ok: false, field: r.field, error: r.error || T('auth.err.update') };
  }

  /* Administration (rôle Administrateur) */
  async function users() { if (DEMO) return readUsers().map(pub); const r = await api('GET', '/api/users'); return r.users || []; }
  async function addUser({ name, email, role }) {
    if (DEMO) {
      const temp = 'Eco@' + Math.floor(1000 + Math.random() * 9000);
      const r = await createUser({ name, email, password: temp, role });
      return r.ok ? { ok: true, temp } : { ok: false, error: r.error };
    }
    const r = await api('POST', '/api/users', { name, email, role });
    return r.ok ? { ok: true, temp: r.temp } : { ok: false, error: r.error || T('auth.err.register') };
  }
  async function removeUser(id) {
    if (DEMO) {
      const list = readUsers(), t = list.find(x => x.id === id);
      if (!t) return { ok: false, error: T('auth.err.noUser') };
      if (t.id === user.id) return { ok: false, error: T('auth.err.selfDelete') };
      if (t.role === 'Administrateur' && list.filter(x => x.role === 'Administrateur').length < 2) return { ok: false, error: T('auth.err.lastAdmin') };
      writeUsers(list.filter(x => x.id !== id)); return { ok: true };
    }
    const r = await api('DELETE', '/api/users/' + encodeURIComponent(id));
    return r.ok ? { ok: true } : { ok: false, error: r.error || T('auth.err.delete') };
  }

  /* Requête JSON authentifiée (cookie de session + jeton CSRF) vers l'API Flask, pour les autres modules */
  const request = (method, url, data) => api(method, url, data);
  /* Permissions de l'utilisateur connecté, fournies par le serveur (le serveur les revérifie à chaque requête :
     ce contrôle ne sert qu'à adapter l'interface). */
  const USER_PERMS = ['dashboard.view', 'measures.view', 'history.view', 'notifications.view', 'profile.edit'];
  function can(perm) {
    if (!user) return false;
    if (Array.isArray(user.permissions)) return user.permissions.includes(perm);
    return user.role === 'Administrateur' || USER_PERMS.includes(perm); // mode démonstration
  }
  /* Administration : rôle et activation d'un compte (PATCH /api/users/<id>) */
  async function updateUser(id, patch) {
    const r = await api('PATCH', '/api/users/' + encodeURIComponent(id), patch);
    return r.user ? { ok: true, user: r.user } : { ok: false, error: r.error || T('auth.err.update'), code: r.code };
  }

  return { DEMO, ready, isEmail, isGmail, allowedEmail, getSession, serverReachable, recheck, requireSession, login, register, resendVerification, verifyEmail, verifyCode, resendCode, loginVerify, loginResend, loginCancel, loginStatus, forgotPassword, resetStatus, resetPassword, logout, updateProfile, changePassword, users, addUser, removeUser, request, can, updateUser };
})();

/* =========================================================
   Fuseau horaire de l'utilisateur
   - Détection : réglage du système transmis par le navigateur (Intl), SANS géolocalisation.
   - Affichage : fuseau enregistré dans le profil, sinon celui du navigateur.
   - Le serveur échange des instants UTC (millisecondes epoch) ; seule la présentation dépend du fuseau.
   ========================================================= */
const EnviTime = (() => {
  const valid = tz => { try { new Intl.DateTimeFormat('en', { timeZone: tz }); return !!tz; } catch { return false; } };
  /** Fuseau IANA du navigateur, ex. « Africa/Djibouti » (UTC si indisponible). */
  const browser = () => { try { const z = Intl.DateTimeFormat().resolvedOptions().timeZone; return valid(z) ? z : 'UTC'; } catch { return 'UTC'; } };
  /** Fuseau d'affichage : profil de l'utilisateur, sinon navigateur. */
  const zone = () => { const u = EnviAuth.getSession(); return u && valid(u.timezone) ? u.timezone : browser(); };
  const cache = new Map();
  /** Composantes de l'instant ts dans le fuseau d'affichage : { y, mo, d, h, mi, s }. */
  function parts(ts) {
    const z = zone();
    let f = cache.get(z);
    if (!f) {
      f = new Intl.DateTimeFormat('en-GB', { timeZone: z, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
      cache.set(z, f);
    }
    const o = {};
    f.formatToParts(new Date(ts)).forEach(p => { if (p.type !== 'literal') o[p.type] = Number(p.value); });
    return { y: o.year, mo: o.month, d: o.day, h: o.hour % 24, mi: o.minute, s: o.second };
  }
  /** Décalage du fuseau d'affichage à l'instant ts (ms). */
  const offset = ts => { const p = parts(ts); return Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) - Math.floor(ts / 1000) * 1000; };
  /** Instant UTC correspondant à une date/heure exprimée dans le fuseau d'affichage. */
  function fromLocal(y, mo, d, h = 0, mi = 0, s = 0, ms = 0) {
    const guess = Date.UTC(y, mo - 1, d, h, mi, s, ms);
    return guess - offset(guess - offset(guess));
  }
  /** Options Intl complétées par le fuseau d'affichage (toLocaleString…). */
  const opts = (o = {}) => ({ ...o, timeZone: zone() });
  return { valid, browser, zone, parts, fromLocal, opts };
})();

/* =========================================================
   Page de connexion (index.html)
   ========================================================= */
(function authPage() {
  if (!document.getElementById('view-login')) return;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const { isEmail, isGmail, allowedEmail } = EnviAuth;
  const toast = EnviUI.toast;
  const t = (k, v) => EnviI18n.t(k, v);

  /* Déjà connecté : direction le tableau de bord */
  // …sauf à l'ouverture d'un lien reçu par e-mail (confirmation d'adresse, réinitialisation) : il doit être traité
  const openedFromEmail = /^#(verify|reset)=/.test(location.hash);
  EnviAuth.ready.then(() => {
    if (EnviAuth.getSession() && !openedFromEmail) { location.replace('dashboard.html'); return; }
    // serveur injoignable : la session est peut-être toujours valide -> revérification toutes les 10 s,
    // retour automatique au tableau de bord dès que le serveur répond (aucune nouvelle connexion nécessaire)
    if (EnviAuth.DEMO || EnviAuth.serverReachable() || openedFromEmail) return;
    const iv = setInterval(async () => {
      await EnviAuth.recheck();
      if (EnviAuth.getSession()) { clearInterval(iv); location.replace('dashboard.html'); }
      else if (EnviAuth.serverReachable()) clearInterval(iv);   // serveur revenu, pas de session : on reste ici
    }, 10000);
  });

  /* Photo de fond : utilisée seulement si assets/background.jpg existe (sinon dégradé vert) */
  const bg = $('#bg');
  if (bg) { const img = new Image(); img.onload = () => bg.classList.add('has-photo'); img.src = 'assets/background.jpg'; }

  /* ---- Messages : ils portent leur clé (data-i18n) pour être retraduits si la langue change ---- */
  const setMsg = (el, key) => {
    if (!el) return;
    if (key) { el.setAttribute('data-i18n', key); el.textContent = t(key); }
    else { el.removeAttribute('data-i18n'); el.textContent = ''; }
  };
  const err = (id, key) => {
    setMsg(document.getElementById(id + '-err'), key);
    const input = document.getElementById(id);
    input?.closest('.input')?.classList.remove('valid');
    input?.closest('.input')?.classList.add('invalid');
    input?.setAttribute('aria-invalid', 'true');
  };
  const clearErr = id => {
    setMsg(document.getElementById(id + '-err'));
    const input = document.getElementById(id);
    input?.closest('.input')?.classList.remove('invalid');
    input?.removeAttribute('aria-invalid');
  };
  const clearErrs = root => {
    $$('.field-err, .form-err', root).forEach(e => setMsg(e));
    $$('.input.invalid, .input.valid', root).forEach(i => i.classList.remove('invalid', 'valid'));
    $$('[aria-invalid]', root).forEach(i => i.removeAttribute('aria-invalid'));
  };
  const loading = (btn, on) => { btn.classList.toggle('loading', on); btn.disabled = on; };
  const shake = btn => { btn.classList.remove('shake'); void btn.offsetWidth; btn.classList.add('shake'); };
  const focusFirstInvalid = root => $('.input.invalid input', root)?.focus();
  /* Le hachage échoue seulement si crypto.subtle est indisponible (page servie en http distant) */
  const cryptoErr = e => { console.error(e); toast(t(e && e.message === 'network' ? 'auth.err.network' : 'auth.err.crypto'), 'err'); };

  /* ---- Navigation entre vues (fondu, sans rechargement) ---- */
  let redirecting = false;
  function show(name, focus = true) {
    if (redirecting) return;
    $$('.auth-view').forEach(v => v.classList.toggle('active', v.id === 'view-' + name));
    const tabbed = name === 'login' || name === 'register';
    $('#tabs').hidden = !tabbed;
    $$('.tab').forEach(b => {
      const on = b.dataset.go === name;
      b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1;
    });
    clearErrs(document.querySelector('.auth-card'));
    $('#l-form-ok').hidden = true; $('#l-resend-row').hidden = true;
    if (name === 'forgot') fpStep(1, false);
    if (name !== 'success') history.replaceState(null, '', '#' + name);
    if (focus) $(`#view-${name} input:not([type=checkbox])`)?.focus({ preventScroll: true });
  }
  $$('[data-go]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); show(a.dataset.go); }));
  /* Flèches gauche/droite entre les onglets */
  $('#tabs').addEventListener('keydown', e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    const next = $('.tab.active').dataset.go === 'login' ? 'register' : 'login';
    show(next, false); $(`.tab[data-go="${next}"]`).focus();
  });

  function succeed() {
    show('success', false); redirecting = true;
    setTimeout(() => { location.href = 'dashboard.html'; }, 2000);
  }

  /* ---- Afficher / masquer le mot de passe ---- */
  const setToggle = (b, shown) => {
    b.setAttribute('aria-label', t(shown ? 'auth.pw.hide' : 'auth.pw.show'));
    b.setAttribute('aria-pressed', String(shown));
    b.innerHTML = `<svg class="ic" aria-hidden="true"><use href="#i-${shown ? 'eyeoff' : 'eye'}"/></svg>`;
  };
  const hideAll = root => $$('.toggle-pass', root).forEach(b => { document.getElementById(b.dataset.target).type = 'password'; setToggle(b, false); });
  $$('.toggle-pass').forEach(b => {
    setToggle(b, false);
    b.addEventListener('click', () => {
      const input = document.getElementById(b.dataset.target);
      const shown = input.type === 'password';
      input.type = shown ? 'text' : 'password';
      setToggle(b, shown);
    });
  });

  /* ---- Jauge de force : faible, moyen, bon, très bon ---- */
  const STRENGTH = ['', 'auth.strength.1', 'auth.strength.2', 'auth.strength.3', 'auth.strength.4'];
  const STRENGTH_COL = ['', '#dc2626', '#f59e0b', '#3f8f4f', '#245a2e'];
  const scoreOf = v => {
    if (!v) return 0;
    let s = 1;
    if (v.length >= 8 && /[a-z]/.test(v) && /[A-Z]/.test(v)) s++;
    if (v.length >= 8 && /\d/.test(v)) s++;
    if (v.length >= 10 && /[^A-Za-z0-9]/.test(v)) s++;
    return Math.min(s, 4);
  };
  function strengthMeter(inputId, barsId, labelId) {
    const input = document.getElementById(inputId), bars = $$(`#${barsId} i`), label = document.getElementById(labelId);
    let score = 0;
    const paint = () => {
      bars.forEach((b, i) => { b.style.background = i < score ? STRENGTH_COL[score] : ''; });
      label.textContent = score ? t(STRENGTH[score]) : '';
      label.style.color = STRENGTH_COL[score] || '';
    };
    input.addEventListener('input', () => { score = scoreOf(input.value); paint(); });
    return { paint, reset: () => { score = 0; paint(); } };
  }
  const meters = [strengthMeter('r-pass', 'r-strength', 'r-strengthLabel'), strengthMeter('n-pass', 'n-strength', 'n-strengthLabel')];

  /* ---- Contrôle des deux mots de passe pendant la saisie (message sous la confirmation) ---- */
  function matchWatch(passId, confId) {
    const p = document.getElementById(passId), c = document.getElementById(confId);
    const check = () => {
      const box = c.closest('.input');
      box.classList.remove('valid');
      if (!c.value) { clearErr(confId); return; }
      if (c.value === p.value) { clearErr(confId); box.classList.add('valid'); }
      else if (!p.value.startsWith(c.value) || c.value.length >= p.value.length) err(confId, 'auth.err.mismatch');
      else clearErr(confId); // saisie en cours, encore cohérente
    };
    c.addEventListener('input', check); p.addEventListener('input', () => { if (c.value) check(); });
    c.addEventListener('blur', () => { if (c.value && c.value !== p.value) err(confId, 'auth.err.mismatch'); });
  }
  matchWatch('r-pass', 'r-pass2'); matchWatch('n-pass', 'n-pass2');
  /* Toute saisie efface l'erreur de son champ */
  $$('.auth-card input').forEach(el => el.addEventListener('input', () => {
    if (!/pass2$|new2$/.test(el.id)) clearErr(el.id);
    const form = el.closest('form'); if (form) $$('.form-err', form).forEach(e => setMsg(e));
  }));

  /* Validation d'adresse commune : format, puis domaine Gmail */
  function checkEmail(id, { allowDemo = false } = {}) {
    const v = document.getElementById(id).value.trim();
    if (!isEmail(v)) { err(id, 'auth.err.email'); return null; }
    if (!(allowDemo ? allowedEmail(v) : isGmail(v))) { err(id, 'auth.err.gmail'); return null; }
    return v;
  }

  /* =====================================================
     Connexion
     ===================================================== */
  $('#loginForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f); $('#l-form-ok').hidden = true;
    const email = checkEmail('l-email', { allowDemo: true }), pass = $('#l-pass').value;
    if (!pass) err('l-pass', 'auth.err.passRequired');
    if (!email || !pass) { focusFirstInvalid(f); return; }
    const btn = $('button[type=submit]', f);
    loading(btn, true); $('#l-resend-row').hidden = true;
    let r;
    try { r = await EnviAuth.login(email, pass, $('#l-remember').checked); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (r.mfa) { $('#l-pass').value = ''; openMfa(r.email, true); return; } // 2FA : code envoyé par e-mail
    if (!r.ok) {
      if (r.code === 'email_unverified') { // mot de passe correct, adresse pas encore confirmée
        setMsg($('#l-form-err'), 'auth.err.unverified');
        $('#l-resend-row').hidden = false;
        return;
      }
      if (r.code === 'account_disabled') { setMsg($('#l-form-err'), 'auth.err.disabled'); return; } // désactivé par un administrateur
      // message unique : ne précise jamais si c'est l'e-mail ou le mot de passe ; l'e-mail est conservé
      setMsg($('#l-form-err'), r.status === 429 ? 'auth.err.rateLimited' : 'auth.err.invalid');
      $('#l-pass').value = ''; $('#l-pass').focus(); shake(btn);
      return;
    }
    succeed();
  });
  /* Erreurs serveur explicites (SMTP non configuré ou en échec, lien expiré, trop de demandes) */
  const setRaw = (el, text) => { el.removeAttribute('data-i18n'); el.textContent = text || ''; };
  const errKey = r => ({ smtp_not_configured: 'auth.mail.notConfigured', smtp_failed: 'auth.mail.failed',
    token_expired: 'auth.err.tokenExpired', token_invalid: 'auth.err.tokenInvalid', rate_limited: 'auth.err.rateLimited',
    registration_closed: 'auth.err.regClosed', code_invalid: 'auth.code.invalid', code_expired: 'auth.code.expired',
    code_locked: 'auth.code.locked', mfa_expired: 'auth.mfa.expired' }[r.code]
    || (r.status === 429 ? 'auth.err.rateLimited' : null));
  const showErr = (el, r, fallback) => { const k = errKey(r); if (k) setMsg(el, k); else if (r.error) setRaw(el, r.error); else setMsg(el, fallback); };
  /* Adresse non vérifiée : ouvre la saisie du code (aucun nouvel envoi automatique) */
  $('#l-resend').addEventListener('click', e => {
    e.preventDefault();
    openVerify($('#l-email').value.trim(), false);
  });

  /* =====================================================
     Vérification de l'adresse : code à 6 chiffres (5 minutes, 5 essais, renvoi limité)
     ===================================================== */
  const COOLDOWN = 60; // le serveur accepte au plus 1 envoi de code par minute pour une même adresse
  let verifyEmailAddr = '', cooldownEnd = 0, cooldownTimer = null;
  const vResend = $('#v-resend');
  function paintResend() {
    const left = Math.ceil((cooldownEnd - Date.now()) / 1000);
    if (left > 0) {
      vResend.disabled = true; vResend.removeAttribute('data-i18n');
      vResend.textContent = t('auth.code.resendIn', { s: left });
    } else {
      clearInterval(cooldownTimer); cooldownTimer = null;
      vResend.disabled = false; vResend.setAttribute('data-i18n', 'auth.code.resend');
      vResend.textContent = t('auth.code.resend');
    }
  }
  function startCooldown(sec = COOLDOWN) {
    cooldownEnd = Date.now() + sec * 1000;
    clearInterval(cooldownTimer); cooldownTimer = setInterval(paintResend, 1000);
    paintResend();
  }
  function openVerify(email, justSent) {
    verifyEmailAddr = email;
    show('verify', false);
    $('#v-email').textContent = email;
    $('#verifyForm').reset(); $('#v-form-ok').hidden = true;
    if (justSent) { setRaw($('#v-form-ok'), t('auth.verify.sent', { email })); $('#v-form-ok').hidden = false; startCooldown(); }
    else paintResend();
    $('#v-code').focus({ preventScroll: true });
  }
  // seuls les chiffres sont conservés (coller « 123 456 » fonctionne)
  $('#v-code').addEventListener('input', e => {
    const v = e.target.value.replace(/\D/g, '').slice(0, 6);
    if (v !== e.target.value) e.target.value = v;
  });
  $('#verifyForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f); $('#v-form-ok').hidden = true;
    const code = $('#v-code').value.trim();
    if (!/^\d{6}$/.test(code)) { err('v-code', 'auth.code.format'); $('#v-code').focus(); return; }
    if (!verifyEmailAddr) { show('login'); return; }
    const btn = $('button[type=submit]', f); loading(btn, true);
    let r;
    try { r = await EnviAuth.verifyCode(verifyEmailAddr, code); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (!r.ok) {
      showErr($('#v-form-err'), r, 'auth.code.invalid');
      $('#v-code').closest('.input').classList.add('invalid'); $('#v-code').setAttribute('aria-invalid', 'true');
      if (r.code === 'code_expired' || r.code === 'code_locked') $('#v-code').value = '';
      $('#v-code').select(); shake(btn);
      return;
    }
    // adresse vérifiée : connexion avec le mot de passe choisi à l'inscription
    const email = verifyEmailAddr;
    verifyEmailAddr = '';
    toast(t('auth.code.ok'), 'ok', t('auth.verify.sentTitle'));
    show('login', false);
    $('#l-email').value = r.email || email; $('#l-pass').value = '';
    setMsg($('#l-form-ok'), 'auth.code.ok'); $('#l-form-ok').hidden = false;
    $('#l-pass').focus({ preventScroll: true });
  });
  vResend.addEventListener('click', async () => {
    if (!verifyEmailAddr || vResend.disabled) return;
    setMsg($('#v-form-err')); $('#v-form-ok').hidden = true;
    loading(vResend, true);
    let r;
    try { r = await EnviAuth.resendCode(verifyEmailAddr); }
    catch (x) { loading(vResend, false); cryptoErr(x); return; }
    loading(vResend, false);
    if (!r.ok) {
      showErr($('#v-form-err'), r, 'auth.mail.failed');
      if (r.status === 429) startCooldown();
      else paintResend();
      return;
    }
    $('#v-code').value = '';
    setRaw($('#v-form-ok'), t('auth.verify.resent')); $('#v-form-ok').hidden = false; // envoi confirmé par le serveur
    startCooldown();
    $('#v-code').focus({ preventScroll: true });
  });

  /* =====================================================
     Vérification de connexion (2FA) : code à 6 chiffres envoyé par e-mail à chaque connexion
     ===================================================== */
  let mfaCooldownEnd = 0, mfaTimer = null;
  const mResend = $('#m-resend');
  function paintMfaResend() {
    const left = Math.ceil((mfaCooldownEnd - Date.now()) / 1000);
    if (left > 0) {
      mResend.disabled = true; mResend.removeAttribute('data-i18n');
      mResend.textContent = t('auth.code.resendIn', { s: left });
    } else {
      clearInterval(mfaTimer); mfaTimer = null;
      mResend.disabled = false; mResend.setAttribute('data-i18n', 'auth.code.resend');
      mResend.textContent = t('auth.code.resend');
    }
  }
  function startMfaCooldown(sec = 60) { // le serveur impose 60 s entre deux envois
    mfaCooldownEnd = Date.now() + sec * 1000;
    clearInterval(mfaTimer); mfaTimer = setInterval(paintMfaResend, 1000);
    paintMfaResend();
  }
  function openMfa(email, justSent) {
    show('mfa', false);
    $('#m-email').textContent = email;
    $('#mfaForm').reset(); $('#m-form-ok').hidden = true;
    if (justSent) { setRaw($('#m-form-ok'), t('auth.mfa.sent', { email })); $('#m-form-ok').hidden = false; startMfaCooldown(); }
    else paintMfaResend();
    $('#m-code').focus({ preventScroll: true });
  }
  /* L'étape 2FA est perdue (session expirée, mot de passe changé…) : retour à la connexion */
  function backToPassword(key) {
    show('login', false);
    if (key) setMsg($('#l-form-err'), key);
    $('#l-pass').focus({ preventScroll: true });
  }
  $('#m-code').addEventListener('input', e => {
    const v = e.target.value.replace(/\D/g, '').slice(0, 6);
    if (v !== e.target.value) e.target.value = v;
  });
  $('#mfaForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f); $('#m-form-ok').hidden = true;
    const code = $('#m-code').value.trim();
    if (!/^\d{6}$/.test(code)) { err('m-code', 'auth.code.format'); $('#m-code').focus(); return; }
    const btn = $('button[type=submit]', f); loading(btn, true);
    let r;
    try { r = await EnviAuth.loginVerify(code); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (!r.ok) {
      if (r.status === 401) { backToPassword('auth.mfa.expired'); return; }
      showErr($('#m-form-err'), r, 'auth.code.invalid');
      $('#m-code').closest('.input').classList.add('invalid'); $('#m-code').setAttribute('aria-invalid', 'true');
      if (r.code === 'code_expired' || r.code === 'code_locked') $('#m-code').value = '';
      $('#m-code').select(); shake(btn);
      return;
    }
    succeed();
  });
  mResend.addEventListener('click', async () => {
    if (mResend.disabled) return;
    setMsg($('#m-form-err')); $('#m-form-ok').hidden = true;
    loading(mResend, true);
    let r;
    try { r = await EnviAuth.loginResend(); }
    catch (x) { loading(mResend, false); cryptoErr(x); return; }
    loading(mResend, false);
    if (!r.ok) {
      if (r.status === 401) { backToPassword('auth.mfa.expired'); return; }
      showErr($('#m-form-err'), r, 'auth.mail.failed');
      if (r.status === 429) startMfaCooldown(); else paintMfaResend();
      return;
    }
    $('#m-code').value = '';
    setRaw($('#m-form-ok'), t('auth.mfa.resent')); $('#m-form-ok').hidden = false; // envoi confirmé par le serveur
    startMfaCooldown();
    $('#m-code').focus({ preventScroll: true });
  });
  $('#m-cancel').addEventListener('click', async e => { // abandon : le code en attente est annulé côté serveur
    e.preventDefault();
    await EnviAuth.loginCancel();
    show('login');
  });

  /* =====================================================
     Créer un compte
     ===================================================== */
  $('#registerForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f);
    const name = $('#r-name').value.trim(), pass = $('#r-pass').value, pass2 = $('#r-pass2').value;
    if (name.length < 2) err('r-name', 'auth.err.name');
    const email = checkEmail('r-email');
    if (pass.length < 8) err('r-pass', 'auth.err.min8');
    if (!pass2 || pass2 !== pass) err('r-pass2', 'auth.err.mismatch');
    if ($('.input.invalid', f)) { focusFirstInvalid(f); return; }
    const btn = $('button[type=submit]', f); loading(btn, true);
    let r;
    try { r = await EnviAuth.register({ name, email, password: pass }); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (!r.ok) {
      if (r.status === 409) { err('r-email', 'auth.err.exists'); focusFirstInvalid(f); return; }
      const fid = { name: 'r-name', email: 'r-email', password: 'r-pass' }[r.field];
      if (fid) { err(fid, 'auth.err.register'); if (r.error) setRaw(document.getElementById(fid + '-err'), r.error); focusFirstInvalid(f); return; }
      showErr($('#r-form-err'), r, r.key || 'auth.err.register'); // ex. envoi d'e-mails non configuré : aucun compte créé
      return;
    }
    // e-mail accepté par le serveur SMTP : saisie du code à 6 chiffres
    f.reset(); hideAll(f); meters[0].reset();
    if (EnviAuth.DEMO) { show('login', false); $('#l-email').value = email; return; } // mode démo local : pas d'e-mail
    openVerify(r.email || email, true);
  });

  /* =====================================================
     Mot de passe oublié : e-mail réel envoyé par le serveur (SMTP), lien #reset=… valable 15 minutes
     ===================================================== */
  let fpEmail = '', resetToken = '';
  function fpStep(n, focus = true) {
    $$('#view-forgot .fp-step').forEach(s => {
      const on = Number(s.dataset.fp) === n;
      s.hidden = !on; s.classList.toggle('anim', on);
    });
    $$('#view-forgot [data-fp-dot]').forEach(d => d.classList.toggle('on', Number(d.dataset.fpDot) <= n));
    if (n === 1) { const keep = $('#f-email').value; $('#forgotForm').reset(); $('#f-email').value = keep; }
    if (n === 3) { $('#resetForm').reset(); clearErrs($('#resetForm')); hideAll($('#resetForm')); meters[1].reset(); }
    if (focus) $(`#view-forgot .fp-step[data-fp="${n}"] input, #view-forgot .fp-step[data-fp="${n}"] button`)?.focus({ preventScroll: true });
  }
  $('#forgotForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f);
    const email = $('#f-email').value.trim();
    if (!isEmail(email)) { err('f-email', 'auth.err.email'); $('#f-email').focus(); return; }
    const btn = $('button[type=submit]', f); loading(btn, true);
    let r;
    try { r = await EnviAuth.forgotPassword(email); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (!r.ok) { showErr($('#f-form-err'), r, 'auth.mail.failed'); return; } // rien n'a été envoyé : on le dit
    fpEmail = email; // message identique que le compte existe ou non
    fpStep(2);
  });
  $('#fpAgain').addEventListener('click', () => fpStep(1));
  /* Lien reçu par e-mail : vérifie qu'il est encore valable avant d'afficher le formulaire */
  async function openResetLink(token) {
    show('forgot', false);
    let r;
    try { r = await EnviAuth.resetStatus(token); } catch (x) { cryptoErr(x); return; }
    if (!r.ok) { showErr($('#f-form-err'), r, 'auth.err.tokenInvalid'); return; }
    resetToken = token;
    fpStep(3);
  }
  $('#resetForm').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target; clearErrs(f);
    const p = $('#n-pass').value, p2 = $('#n-pass2').value;
    if (p.length < 8) err('n-pass', 'auth.err.min8');
    if (!p2 || p2 !== p) err('n-pass2', 'auth.err.mismatch');
    if ($('.input.invalid', f)) { focusFirstInvalid(f); return; }
    if (!resetToken) { setMsg($('#n-form-err'), 'auth.err.tokenInvalid'); return; }
    const btn = $('button[type=submit]', f); loading(btn, true);
    let r;
    try { r = await EnviAuth.resetPassword(resetToken, p); }
    catch (x) { loading(btn, false); cryptoErr(x); return; }
    loading(btn, false);
    if (!r.ok) {
      if (r.field === 'password') { err('n-pass', 'auth.err.min8'); if (r.error) setRaw($('#n-pass-err'), r.error); return; }
      showErr($('#n-form-err'), r, 'auth.err.tokenInvalid'); return;
    }
    resetToken = ''; f.reset(); meters[1].reset();
    toast(t('auth.reset.done'), 'ok', t('auth.reset.doneTitle'));
    if (!r.confirmationSent) toast(t('auth.reset.noConfirm'), 'warn');
    show('login', false);
    $('#l-pass').focus({ preventScroll: true });
  });

  /* Lien de confirmation d'adresse reçu par e-mail */
  async function openVerifyLink(token) {
    show('login', false);
    let r;
    try { r = await EnviAuth.verifyEmail(token); } catch (x) { cryptoErr(x); return; }
    if (!r.ok) { showErr($('#l-form-err'), r, 'auth.err.tokenInvalid'); return; }
    if (r.email) $('#l-email').value = r.email;
    setMsg($('#l-form-ok'), 'auth.verify.ok'); $('#l-form-ok').hidden = false;
    $('#l-pass').focus({ preventScroll: true });
  }

  /* ---- Langue : textes générés en JavaScript ---- */
  function retranslate() {
    document.title = t('auth.pageTitle');
    $$('.toggle-pass').forEach(b => setToggle(b, b.getAttribute('aria-pressed') === 'true'));
    meters.forEach(m => m.paint());
  }
  EnviI18n.onChange(retranslate);
  retranslate();

  /* Lien reçu par e-mail (#verify=… ou #reset=…), à l'ouverture ou dans une page déjà ouverte */
  function openEmailLink() {
    const link = /^(verify|reset)=([A-Za-z0-9_-]{20,200})$/.exec(location.hash.slice(1));
    if (!link) return false;
    // jeton retiré de la barre d'adresse et de l'historique dès sa lecture
    history.replaceState(null, '', location.pathname + (link[1] === 'reset' ? '#forgot' : '#login'));
    (link[1] === 'reset' ? openResetLink : openVerifyLink)(link[2]);
    return true;
  }
  window.addEventListener('hashchange', openEmailLink);
  const h = location.hash.slice(1);
  if (!openEmailLink()) {
    if (['register', 'forgot'].includes(h)) show(h, false);
    else if (h === 'mfa' || h === '2fa') { // rechargement de la page ou retour d'un fournisseur : étape 2FA encore en cours ?
      EnviAuth.loginStatus().then(s => { if (s.pending) openMfa(s.email, false); else show('login', false); });
    }
  }
  const y = $('#year'); if (y) y.textContent = new Date().getFullYear();
})();
