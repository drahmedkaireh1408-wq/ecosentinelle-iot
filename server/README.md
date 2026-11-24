# Serveur d'authentification ÉcoSentinelle IoT

Flask + SQLite. Il sert aussi les pages : **ne plus utiliser Live Server**, ouvrir `http://localhost:5000`.

## Lancer

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env      # puis renseigner .env
.\.venv\Scripts\python app.py
```

Le **premier compte créé** devient Administrateur (aucun utilisateur n'est écrit en dur). Les autres rôles se gèrent
ensuite dans la vue « Utilisateurs ».

## Ce qui est en place

- Mots de passe hachés (scrypt) ; sessions en cookie signé `HttpOnly`, `SameSite=Lax`, `Secure` dès que `BASE_URL` est en https.
- Expiration : 12 h (session), 30 jours avec « Rester connecté » ; un changement de mot de passe invalide les autres sessions.
- Protection CSRF (jeton + contrôle de l'en-tête `Origin`) sur toutes les écritures de `/api`.
- `dashboard.html`, `js/dashboard.js`, `js/data.js`, `css/dashboard.css` : refusés sans session. Seuls `index.html`, `css/`, `js/`, `assets/` sont servis.
- Validation serveur (nom, e-mail, mot de passe, photo : type, taille, signature du fichier), limitation des tentatives de connexion, messages d'erreur génériques, en-têtes CSP / nosniff / frame-deny / HSTS.
- OAuth/OIDC officiel (Authlib) : `state` + `nonce`, URI de retour tirée de `BASE_URL` (jamais de la requête). Les clés viennent uniquement de `.env`.

## Reste à configurer pour Google / Microsoft / Facebook

Tant que les identifiants ne sont pas dans `.env`, le bouton affiche « non configuré » : rien n'est simulé.
Voir `.env.example` pour chaque console développeur et l'URI de redirection exacte (`<BASE_URL>/auth/<fournisseur>/callback`).
Ces flux n'ont **pas pu être testés de bout en bout** faute d'identifiants (Microsoft en particulier : validation de l'émetteur avec le tenant `common`).

Règles de rattachement des comptes :
- identité déjà connue (fournisseur + identifiant) → connexion directe ;
- e-mail inconnu → création du compte (nom, e-mail, photo du fournisseur) ;
- e-mail déjà utilisé par un compte à mot de passe : association automatique **uniquement pour Google** (e-mail certifié), et le mot de passe de ce compte est alors supprimé (il a pu être posé par un tiers). Microsoft/Facebook : refus avec message, car leur e-mail n'est pas fiable pour prouver la propriété.

## Limites connues avant la production

- Pas de vérification de l'e-mail à l'inscription ni de « mot de passe oublié » réel : il faut un envoi SMTP. L'écran « Besoin d'aide ? » reste une simulation.
- Limitation des tentatives en mémoire (perdue au redémarrage, par processus) : utiliser Flask-Limiter + Redis en multi-processus.
- Serveur de développement : en production, passer derrière HTTPS avec waitress/gunicorn (et `ProxyFix` derrière un proxy).
- Les mesures du dashboard restent simulées (`js/data.js`) ; seul l'accès est désormais protégé.
