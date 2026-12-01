# Backend ÉcoSentinelle IoT (Flask + MySQL)

Remplaçant prévu de `server/` (Flask + SQLite), qui reste en place et n'est pas modifié.
Le backend sert aussi le frontend (même origine : cookies de session, pas de CORS). Le frontend n'est pas modifié.

## Installation (Windows, déjà faite)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env        # puis renseigner .env (MySQL : étape suivante)
```

## Lancer

```powershell
.\.venv\Scripts\python wsgi.py          # http://127.0.0.1:5000
.\.venv\Scripts\python -m pytest        # tests (SQLite en mémoire, aucune connexion à MySQL)
```

Sans `DB_NAME`/`DATABASE_URL`, le serveur démarre : la page de connexion se charge, `/api/health` répond
`"database": "non_configuree"` et les routes de données répondent `503`.

## Architecture

```
backend/
├── wsgi.py                 point d'entrée (dev : python wsgi.py · prod : gunicorn wsgi:app)
├── app/
│   ├── __init__.py         fabrique create_app()
│   ├── config.py           development / testing / production (variables d'environnement)
│   ├── extensions.py       SQLAlchemy, Flask-Migrate, OAuth
│   ├── cli.py              flask devices add|list · flask tasks run|run-scheduler
│   ├── models/             users, identities, devices, sensors, measures, alerts, thresholds, forecast_*
│   ├── routes/             auth, users, oauth, measures, monitoring (alertes, capteurs, prévisions), health, frontend
│   ├── services/           logique métier (utilisateurs, mesures, alertes, capteurs, prévisions)
│   ├── security/           sessions, CSRF, en-têtes/CSP, limitation des tentatives, clés des modules ESP32
│   ├── tasks/              détection des modules hors ligne (APScheduler)
│   └── utils/              erreurs JSON, validation, dates
├── migrations/             Alembic — révision 0001 (NON exécutée)
└── tests/                  pytest
```

## API (contrat du frontend existant)

| Route | Accès | Rôle |
|---|---|---|
| `/api/auth/csrf`, `me`, `providers`, `register`, `login`, `logout`, `profile`, `password` | public / session | comptes (identique à `server/`) |
| `GET/POST /api/users`, `DELETE /api/users/<id>` | administrateur | gestion des utilisateurs |
| `/auth/google/login`, `/auth/google/callback` | **désactivées (404)** | Google OAuth 2.0 / OIDC (Authlib) conservé pour plus tard : réactivation par `GOOGLE_OAUTH_ENABLED=true` + `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` dans `.env`, puis remise du bouton dans le frontend ; suivi de la 2FA par e-mail |
| `/auth/google/link` | **désactivée (404)** | associer Google à son compte (aucune fusion automatique par adresse e-mail) |
| `/api/auth/login/verify`, `login/resend`, `login/cancel`, `login/status` | session en attente | 2FA de connexion (code à 6 chiffres par e-mail) |
| `GET /api/current` | session | dernière valeur de chaque grandeur + `sensors.{grandeur}.lastSeen` |
| `GET /api/history?range=1h\|6h\|24h\|7j` | session | moyennes par intervalle, aucun intervalle comblé |
| `GET /api/alerts` | session | alertes serveur `{id, type, level, source, t, key?, vars?, title}` |
| `GET /api/sensors` | session | capteurs et état `online / offline / unavailable` (règle des 2 min) |
| `GET /api/forecast?horizon=1h\|6h\|24h\|3j\|7j` | session | dernier calcul enregistré (liste vide tant qu'aucun modèle n'existe) |
| `POST /api/measures` | module ESP32 (`X-Device-Id`, `X-Device-Key`) | réception d'une mesure |
| `GET /api/health` | public | état du serveur et de la base |

| `PATCH /api/users/<id>` | administrateur | changer le rôle (le dernier administrateur est protégé) |
| `GET /api/stations`, `GET /api/thresholds`, `GET /api/notifications` | session | consultation ; notifications propres à chaque utilisateur |
| `POST /api/notifications/<id>/read`, `/read-all` | session | marquer comme lu |
| `POST/PATCH/DELETE /api/stations…`, `/api/sensors/<id>`, `PUT /api/thresholds`, `DELETE /api/alerts/<id>` | administrateur | gestion (une station ayant des mesures ne peut pas être supprimée) |

## Base MySQL (en place)

- Base `ecosentinelle_iot` (utf8mb4, InnoDB), migrations `0001` + `0002` appliquées : 15 tables + `alembic_version`.
- Flask se connecte avec l'utilisateur MySQL dédié `ecosentinelle` (droits limités à `ecosentinelle_iot`) ;
  ses identifiants sont uniquement dans `backend/.env`.
- Contrôle : `flask --app wsgi db check` doit répondre « No new upgrade operations detected ».

## Rôles de l'application (≠ comptes MySQL)

| Rôle | Permissions |
|---|---|
| Administrateur (`admin`) | les 11 : users.manage, stations.manage, sensors.manage, thresholds.manage, alerts.manage, settings.manage + celles de l'utilisateur |
| Utilisateur (`user`) | dashboard.view, measures.view, history.view, notifications.view, profile.edit |

Contrôles côté serveur : 401 sans session, 403 sans la permission (`require_permission`), y compris par appel direct
de l'API. Règles : personne ne modifie son propre rôle (`self_role`) ni ne désactive son propre compte (`self_disable`) ;
le dernier administrateur **actif** ne peut être ni rétrogradé, ni désactivé, ni supprimé (`last_admin`) ; un compte
désactivé (`users.is_active = false`) ne peut plus se connecter et ses sessions ouvertes sont fermées.

| Route (administrateur) | Rôle |
|---|---|
| `PATCH /api/users/<id>` `{role}` / `{active}` | attribuer / retirer un rôle, activer / désactiver |
| `GET/PUT /api/settings` | paramètres : `allow_registration`, `sensor_online_max_age`, `alert_repeat_minutes`, `alert_email_level` |

Le frontend masque menus et boutons d'après `user.permissions` (attribut `data-perm`) ; ce n'est qu'un confort
d'affichage, le serveur refait toujours le contrôle.

Toute inscription reçoit le rôle Utilisateur. Un administrateur se crée uniquement en ligne de commande :

```powershell
.\.venv\Scripts\flask --app wsgi admin create --email vous@exemple.com --name "Votre Nom"   # mot de passe demandé, masqué
.\.venv\Scripts\flask --app wsgi admin promote --email compte@existant.com
```

## E-mails (SMTP Gmail, envoi réel)

Variables dans `backend/.env` : `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587` (STARTTLS), `SMTP_USERNAME`,
`SMTP_PASSWORD` (mot de passe d'application Google), `MAIL_FROM`. Sans elles, inscription et « mot de passe oublié »
répondent 503 (`smtp_not_configured`) ; un refus du serveur SMTP répond 502 (`smtp_failed`). Aucun envoi n'est simulé.

Sur un serveur dont le SMTP sortant est bloqué : `MAIL_PROVIDER=resend` et `RESEND_API_KEY` (avec `MAIL_FROM` sur un
domaine vérifié chez Resend). Les e-mails partent alors par `POST https://api.resend.com/emails` ; les variables
`SMTP_*` sont ignorées. Sans `MAIL_PROVIDER` (ou toute autre valeur), l'envoi SMTP est inchangé.

| Route | Rôle |
|---|---|
| `POST /api/auth/register` | crée le compte (non vérifié) et envoie le lien `#verify=` (24 h) |
| `POST /api/auth/verify-email`, `/resend-verification` | confirmation de l'adresse ; connexion refusée avant (`email_unverified`) |
| `POST /api/auth/forgot-password` | lien `#reset=` valable 15 min, usage unique (empreinte SHA-256 en base) |
| `POST /api/auth/reset-password/status`, `/reset-password` | nouveau mot de passe ; toutes les sessions invalidées ; e-mail de confirmation |

Test réel : `flask --app wsgi mail test --to votre.adresse@gmail.com`

## Tests sur MySQL (base jetable obligatoire)

Les tests créent puis suppriment leurs tables : `TEST_DATABASE_URL` doit viser une base dont le nom finit par `_test`
(sinon refus au démarrage). Sans cette variable, les tests utilisent SQLite en mémoire.

## Finalisation (migration 0008)

### Mesures et graphiques
- `POST /api/measures` accepte un identifiant unique facultatif `"mid"` (8 à 64 caractères, ex. UUID) : un renvoi de la
  même mesure répond `200 {"duplicate": true}` sans rien ajouter (contrainte unique `measures(device_id, client_id)`).
- `GET /api/history?range=1h|6h|24h|7j|30j` : 7 j et 30 j sont calculés à partir des résumés horaires (toujours
  disponibles après l'archivage) + mesures brutes des heures pas encore résumées.
- Frontend : 7 grandeurs (pression ajoutée), filtre 30 j, actualisation automatique des graphiques toutes les 60 s
  (mise à jour sur place, aucune requête quand l'onglet est masqué, requêtes partagées entre modules).

### Alertes (incidents)
- Seuils : `temp.max`, `hum.min`, `aqi.max`, `wind.max`, `rain.max` (mm par mesure), `press.min`, `press.max`
  (`GET/PUT /api/thresholds`, permission `thresholds.manage`).
- Un incident par module, grandeur et sens : pas de nouvelle alerte tant qu'il est ouvert ; aggravation → nouvelle
  alerte critique ; retour à la normale → résolu automatiquement ; oscillation autour du seuil pendant
  `alert_repeat_minutes` → incident rouvert, sans nouvelle notification.
- États `active` → `acknowledged` → `resolved` : `POST /api/alerts/<id>/ack`, `POST /api/alerts/<id>/resolve`
  (permission `alerts.manage`) ; `GET /api/alerts?status=open|active|acknowledged|resolved`.
- E-mail aux administrateurs (copie cachée), une fois par alerte, par la tâche `alert-emails` (chaque minute,
  5 essais au plus). Niveau réglable : paramètre `alert_email_level` = `critical` (défaut) | `warning` | `off`.

### Tâches planifiées, archivage et restauration
| Tâche | Fréquence | Rôle |
|---|---|---|
| `check-offline` | 60 s | module muet → alerte « hors ligne » (résolue à la reconnexion) |
| `alert-emails` | 60 s | envoi des alertes en attente |
| `hourly-summaries` | chaque heure (minute 5) | moyenne / min / max / nombre par heure (48 h recalculées) |
| `summaries-catchup` | 24 h (2 min après le démarrage) | rattrapage des heures manquées (31 jours) |
| `archive` | 6 h (5 min après le démarrage) | mesures de plus de `ARCHIVE_AFTER_DAYS` jours → `measure_archives` |

- Démarrage : `python wsgi.py` lance le planificateur si `SCHEDULER_ENABLED=true` (jamais pour une commande `flask …`).
  Les intervalles remplacent les heures fixes : un poste éteint la nuit rattrape à son prochain démarrage.
- Verrou MySQL `GET_LOCK` par tâche : jamais deux exécutions simultanées, même avec plusieurs processus.
- Journal `task_runs` (`running` → `ok` | `error`, `interrupted` si le processus a été arrêté) :
  `flask --app wsgi tasks status`.
- Archivage par lots de 5 000, dans une transaction par lot : résumés horaires calculés → copie sans doublon →
  **vérification champ par champ** → suppression. Une différence annule le lot (rien n'est supprimé, tâche en
  `error`). Une interruption laisse la base cohérente ; le passage suivant reprend.

**Restauration** (mesures archivées → table `measures`, mêmes identifiants, lots vérifiés, jamais pendant un archivage) :

```powershell
.\.venv\Scripts\flask --app wsgi tasks restore-archives --from 2026-10-01 --to 2026-10-08 --dry-run   # compter
.\.venv\Scripts\flask --app wsgi tasks restore-archives --from 2026-10-01 --to 2026-10-08 [--device VM-UBUNTU-01]
```
Les dates sont en UTC. Pour garder les mesures restaurées au-delà du délai de conservation, augmentez
temporairement `ARCHIVE_AFTER_DAYS` (sinon elles seront de nouveau archivées au passage suivant).

### Sauvegardes
Avant toute opération importante : `mysqldump --single-transaction --routines --triggers ecosentinelle_iot`
(Wampserver : `C:\wamp64\bin\mysql\mysql8.4.7\bin\mysqldump.exe`) vers `backend/instance/backups/` (ignoré par Git).

### PWA
`/manifest.webmanifest`, `/sw.js`, `js/pwa.js`, icônes `assets/icons/`. Le service worker ne met jamais en cache
`/api/*`, `/auth/*` ni les réponses `no-store` (tableau de bord) ; hors connexion il affiche une page qui se recharge
seule. Les navigateurs n'activent les service workers qu'en HTTPS ou sur `localhost` / `127.0.0.1`.

### Journaux
`backend/instance/logs/ecosentinelle.log` (5 × 5 Mo) ; les valeurs secrètes de la configuration et les mots de passe
d'URL sont remplacés par `***` avant écriture.

### Simulateur Ubuntu
`simulateur/simulateur_ecosentinelle.py` : 7 grandeurs toutes les 60 s, identifiant unique par mesure, file
d'attente persistante (`~/.local/share/ecosentinelle/file_attente.json`) renvoyée après une coupure.

## Reste à faire

- Modèle de prévision : non défini dans le projet ; les tables `forecast_*` attendent ses résultats.
