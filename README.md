# ÉcoSentinelle IoT

Application web de surveillance environnementale : température, humidité, qualité de l'air (AQI), vent, pluie et pression atmosphérique, affichées en temps réel sur un tableau de bord.

Projet réalisé dans le cadre de la Licence 3 Informatique à l'Université de Djibouti (Projet 20), encadré par le Dr Moubarek Barre.

Site en ligne : https://ecosentinelle.com

## 📌 Description du projet

ÉcoSentinelle IoT collecte des mesures envoyées par des capteurs, les enregistre dans une base de données MySQL et les présente dans une interface web. Les capteurs réels sont des ESP32 ; en attendant, un simulateur Python envoie des mesures de test au serveur.

Le backend Flask gère les comptes, la connexion sécurisée à deux facteurs, les stations et capteurs, les seuils d'alerte et les notifications.

## 🎯 Objectifs

- Surveiller en continu l'environnement à partir de capteurs connectés.
- Afficher les mesures en temps réel, leur historique et des statistiques.
- Alerter lorsqu'un seuil est dépassé.
- Sécuriser l'accès : code de vérification envoyé par e-mail à chaque connexion, vérification de l'adresse, réinitialisation du mot de passe.
- Offrir à l'administrateur une gestion simple des stations, des capteurs et des utilisateurs.

## 👥 Présentation de l'équipe

| Membre | Rôle |
|---|---|
| Ahmed Kaireh Mohamed | Chef de projet et développeur technique |
| Aboubaker Hamoud Mahamoud | Responsable qualité |
| Aicha Osman Abdoulkader | Responsable gestion des risques |
| Ayan Ali Mahamoud | Analyse métier et responsable du matériel |

## ⚙️ Technologies utilisées

- **Backend** : Python 3, Flask, Flask-SQLAlchemy, Flask-Migrate (Alembic), APScheduler (tâches automatiques), Authlib (connexion Google), Waitress et Gunicorn.
- **Base de données** : MySQL 8, avec le pilote PyMySQL.
- **E-mails** : API Resend.
- **Frontend** : HTML, CSS et JavaScript, sans framework ; graphiques avec Chart.js.
- **Hébergement** : Railway (application et base de données) et Cloudflare (DNS et HTTPS).
- **Capteurs** : ESP32 avec DHT22 et MQ-135 (prévus), simulateur Python inclus.

## 🚀 Fonctionnalités

### Côté client (utilisateur)

- Inscription, vérification de l'adresse e-mail et connexion avec un code envoyé par e-mail à chaque connexion.
- Mot de passe oublié : lien de réinitialisation par e-mail.
- Tableau de bord avec les 7 capteurs : température, humidité, AQI, vent (vitesse et direction), précipitations et pression.
- Évolution des mesures, dernières mesures, flux en direct et historique.
- Notifications et alertes.
- Profil : nom, pays et fuseau horaire. L'heure s'affiche dans le fuseau de l'utilisateur.
- Interface en français et en anglais, thème clair ou sombre.

### Côté administrateur

- Gestion des stations : ajout, modification et suppression.
- Gestion des capteurs de chaque station.
- Gestion des utilisateurs : modification, suppression, activation et désactivation des comptes.
- Gestion des rôles et des permissions.
- Gestion des seuils d'alerte.
- Traitement des alertes : accusé de réception et résolution.

## 🗂️ Structure du projet

```
ecosentinelle-iot/
├── backend/          API Flask, modèles, migrations de base de données, tests
│   ├── app/          routes, modèles, services et sécurité
│   ├── migrations/   migrations Alembic
│   └── tests/        tests automatisés
├── css/              feuilles de style
├── js/               scripts du site (connexion, tableau de bord, graphiques)
├── simulateur/       simulateur de capteurs
├── index.html        page de connexion et d'inscription
├── dashboard.html    tableau de bord
├── railway.toml      configuration du déploiement
└── server/           ancienne version du serveur
```

## 🔧 Lancer le projet

1. Copier `backend/.env.example` vers `backend/.env` puis renseigner les valeurs (base de données, clé secrète, e-mails). Le fichier `.env` n'est jamais versionné.
2. Installer les dépendances : `pip install -r backend/requirements.txt`.
3. Appliquer les migrations : `cd backend && flask --app wsgi db upgrade`.
4. Démarrer le serveur : `python wsgi.py`.

## 🧪 Tests réalisés

Les tests automatisés (pytest) couvrent l'inscription et la vérification des comptes, la connexion avec code, la réinitialisation du mot de passe, les droits d'accès par rôle, la réception des mesures, les alertes et tâches automatiques, les migrations de base de données, l'envoi des e-mails et le fuseau horaire côté navigateur.

Lancer les tests : `cd backend && pytest`

**Résultats du 3 décembre 2026 : 237 tests réussis, 0 échec** (durée : environ 74 secondes, sous Windows avec pytest 8.4.2).

Pytest affiche 3 avertissements (`LegacyAPIWarning`) dans `tests/test_rbac.py`. Ils signalent l'utilisation de `Query.get()`, une méthode ancienne de SQLAlchemy 2.0. Ils ne font échouer aucun test et seront remplacés par `Session.get()` lors d'une prochaine mise à jour.

## 📄 Licence

Projet académique réalisé dans le cadre de la Licence 3 Informatique (Université de Djibouti). Aucune licence open source n'est accordée pour le moment : tous droits réservés aux auteurs.

## 🙏 Remerciements

Nous remercions le Dr Moubarek Barre pour son encadrement, ainsi que l'Université de Djibouti.
