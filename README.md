# ÉcoSentinelle IoT – Front-end (Projet 20)

Application web de surveillance environnementale : température, humidité, qualité de l'air et pression,
issues de capteurs ESP32 (DHT22, MQ-135). Cette version est **100 % front-end** (HTML, CSS, JavaScript, Chart.js).
Les mesures sont simulées ; le backend Flask et MySQL viendront ensuite.

## Lancer le projet

Mode démonstration (`DEMO = true` dans `js/auth.js`) : ouvrir `index.html` directement ou avec Live Server.
Les comptes sont enregistrés dans le navigateur (sel + hash PBKDF2, jamais le mot de passe en clair).
Compte démo (Administrateur) : `ahmed@envimonitor.dj` / `Admin@2026`. Les autres comptes utilisent une adresse Gmail.
Avec `DEMO = false`, l'authentification passe par le serveur Flask (dossier `server/`, voir `server/README.md`).

Une connexion Internet est nécessaire pour charger Chart.js et la police Inter (CDN).

## Structure

```
envimonitor/
├── index.html          Connexion, inscription, mot de passe oublié
├── dashboard.html      Application (8 vues)
├── css/
│   ├── common.css      Variables, thème clair/sombre, boutons, notifications
│   ├── auth.css        Page de connexion
│   └── dashboard.css   Tableau de bord et responsive
├── js/
│   ├── i18n.js         Traductions français / anglais
│   ├── auth.js         Comptes, sessions, logique de la page de connexion
│   ├── data.js         Mesures simulées, alertes, capteurs, paramètres
│   └── dashboard.js    Navigation, graphiques, horloge, conseils, etc.
└── assets/logo.svg     Logo ÉcoSentinelle IoT (feuille + coche)
```

## Fonctionnalités

- Connexion par e-mail, inscription (force du mot de passe), mot de passe oublié, connexion Google / Microsoft / Facebook (simulée)
- Heure et date réelles de l'appareil, plus 4 horloges mondiales (Djibouti, Paris, New York, Tokyo)
- 4 cartes de mesures avec mini-courbes, graphique 24 h / 7 j / 30 j, tableau des dernières mesures
- Mesures en temps réel (flux en direct avec pause), historique avec export CSV, statistiques min / max / moyenne
- Capteurs, alertes (filtres, lues / non lues), centre de notifications
- Conseils santé qui s'adaptent aux valeurs (chaleur, air dégradé, air sec) et suivi d'hydratation
- Rappel « buvez de l'eau » configurable, avec notification du navigateur en option
- Paramètres : profil, seuils d'alerte, notifications, thème sombre
- Page Utilisateurs réservée à l'administrateur
- Responsive : menu latéral coulissant sur mobile et tablette

## Tester les alertes

Dans **Paramètres**, baissez « Température maximale » à 25 °C : une alerte apparaît à la prochaine mesure (toutes les 4 secondes).

## Limites de cette version (important)

- **Comptes et sessions** : gérés côté serveur (voir `server/README.md`).
- **Connexion Google / Microsoft / Facebook** : OAuth réel, actif seulement une fois les identifiants développeur renseignés dans `server/.env`.
- **Mot de passe oublié** : aucun e-mail n'est envoyé. Il faudra un service d'envoi (SMTP) côté Flask.
- **Mesures** : générées aléatoirement dans `js/data.js`.

## Brancher le backend Flask (étape suivante)

Dans `js/data.js`, passer `CONFIG.USE_API` à `true` et fournir ces routes JSON :

| Route | Rôle | Format attendu |
|---|---|---|
| `GET /api/current` | Dernière mesure | `{t, temp, hum, aqi, press}` |
| `GET /api/history?range=24h\|7j\|30j` | Historique | tableau de `{t, temp, hum, aqi, press}` |
| `GET /api/alerts` | Alertes | tableau de `{id, type, title, metric, t, read}` |
| `GET /api/sensors` | Capteurs | tableau de `{id, name, model, metric, signal, battery, status}` |
| `POST /api/auth/register`, `POST /api/auth/login` | Comptes | mots de passe hachés (bcrypt) + session ou JWT |
| `POST /api/auth/forgot` | Réinitialisation | envoi d'un lien par e-mail |

`t` est un horodatage en millisecondes. Côté Flask, ajouter `flask-cors` pendant le développement.
