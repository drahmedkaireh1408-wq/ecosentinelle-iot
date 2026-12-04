<p align="center">
  <img src="assets/ecosentinelle-logo.svg" alt="Logo ÉcoSentinelle IoT" width="140">
</p>

<h1 align="center">ÉcoSentinelle IoT — Plateforme de surveillance environnementale</h1>

<p align="center"><b>Surveiller l'environnement en temps réel : température, humidité, qualité de l'air, vent, pluie et pression, dans une seule application web sécurisée.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white" alt="Python 3">
  <img src="https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white" alt="Flask 3">
  <img src="https://img.shields.io/badge/MySQL-8-4479A1?logo=mysql&logoColor=white" alt="MySQL 8">
  <img src="https://img.shields.io/badge/Licence-acad%C3%A9mique-lightgrey" alt="Licence académique">
</p>

<p align="center"><i>Projet de Licence 3 Informatique à l'Université de Djibouti (Projet 20), encadré par le Dr Moubarek Barre Hassan.</i></p>

<p align="center">Site en ligne : <a href="https://ecosentinelle.com">ecosentinelle.com</a></p>

---

## 📋 Sommaire

1. [Description du projet](#-description-du-projet)
2. [Objectifs](#-objectifs)
3. [Présentation de l'équipe](#-présentation-de-léquipe)
4. [Technologies utilisées](#-technologies-utilisées)
5. [Fonctionnalités](#-fonctionnalités)
6. [Aperçu de la plateforme](#-aperçu-de-la-plateforme)
7. [Structure du projet](#-structure-du-projet)
8. [Installation](#-installation)
9. [Tests réalisés](#-tests-réalisés)
10. [Licence](#-licence)
11. [Remerciements](#-remerciements)

---

## 📌 Description du projet

ÉcoSentinelle IoT collecte des mesures envoyées par des capteurs, les enregistre dans une base de données MySQL et les présente dans une interface web. Les capteurs réels sont des ESP32 ; en attendant, un simulateur Python envoie des mesures de test au serveur.

Le backend Flask gère les comptes, la connexion sécurisée à deux facteurs, les stations et capteurs, les seuils d'alerte et les notifications.

## 🎯 Objectifs

**Objectif général** : concevoir et développer une plateforme web qui surveille l'environnement en continu, affiche les mesures et alerte lorsqu'un seuil est dépassé, tout en sécurisant l'accès.

**Objectifs spécifiques** :

- Surveiller en continu l'environnement à partir de capteurs connectés.
- Afficher les mesures en temps réel, leur historique et des statistiques.
- Alerter lorsqu'un seuil est dépassé.
- Sécuriser l'accès : code de vérification envoyé par e-mail à chaque connexion, vérification de l'adresse, réinitialisation du mot de passe.
- Offrir à l'administrateur une gestion simple des stations, des capteurs et des utilisateurs.

## 👥 Présentation de l'équipe

| Membre | Rôle dans le projet |
|---|---|
| Ahmed Kaireh Mohamed | Chef de projet et développeur technique |
| Aboubaker Hamoud Mahamoud | Responsable qualité |
| Aicha Osman Abdoulkader | Responsable gestion des risques |
| Ayan Ali Mahamoud | Analyse métier et responsable du matériel |

- **Encadrant / sponsor** : Dr Moubarek Barre Hassan
- **Établissement** : Université de Djibouti, Licence 3 Informatique (Projet 20)
- **Période** : 19 septembre – 29 novembre 2026 (10 semaines)

## 💻 Technologies utilisées

| Domaine | Technologie |
|---|---|
| Serveur (backend) | Python 3, Flask, Flask-SQLAlchemy, Flask-Migrate (Alembic), APScheduler (tâches automatiques), Authlib (connexion Google, désactivée pour l'instant), Waitress et Gunicorn |
| Base de données | MySQL 8, avec le pilote PyMySQL |
| E-mails | API Resend (codes de vérification, réinitialisation du mot de passe) |
| Interface (frontend) | HTML, CSS et JavaScript sans framework ; graphiques avec Chart.js |
| Hébergement | Railway (application et base de données), Cloudflare (DNS et HTTPS) |
| Capteurs | ESP32 avec DHT22 et MQ-135 (prévus) ; simulateur Python inclus |
| Versionnement | Git et GitHub |

## 🚀 Fonctionnalités

### 🔑 Fonctionnalités communes

- Inscription, vérification de l'adresse e-mail et connexion avec un code envoyé par e-mail à chaque connexion.
- Mot de passe oublié : lien de réinitialisation par e-mail.
- Profil : nom, pays et fuseau horaire. L'heure s'affiche dans le fuseau de l'utilisateur.
- Interface en français et en anglais, thème clair ou sombre.

### 👤 Côté utilisateur (espace utilisateurs)

- Tableau de bord avec les 7 capteurs : température, humidité, AQI, vent (vitesse et direction), précipitations et pression.
- Évolution des mesures, dernières mesures, flux en direct et historique.
- Notifications et alertes.

### 🔐 Côté administrateur

- Gestion des stations : ajout, modification et suppression.
- Gestion des capteurs de chaque station.
- Gestion des utilisateurs : modification, suppression, activation et désactivation des comptes.
- Gestion des rôles et des permissions.
- Gestion des seuils d'alerte.
- Traitement des alertes : accusé de réception et résolution.

## 📸 Aperçu de la plateforme

Captures de la plateforme en fonctionnement, prises le 4 décembre 2026 sur le tableau de bord (`dashboard.html`).

<table align="center">
  <tr>
    <th>Tableau de bord</th>
    <th>Évolution des mesures (24 heures)</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/01-tableau-de-bord.jpg" alt="Tableau de bord" width="460"></td>
    <td align="center"><img src="assets/captures/02-evolution-24-heures.jpg" alt="Évolution des mesures sur 24 heures" width="460"></td>
  </tr>
  <tr>
    <th>État des capteurs et alertes récentes</th>
    <th>Détail des capteurs</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/03-etat-capteurs-alertes.jpg" alt="État des capteurs et alertes récentes" width="460"></td>
    <td align="center"><img src="assets/captures/04-details-capteurs.jpg" alt="Détail des capteurs" width="460"></td>
  </tr>
  <tr>
    <th>Mesures en temps réel</th>
    <th>Flux en direct</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/05-mesures-temps-reel.jpg" alt="Mesures en temps réel" width="460"></td>
    <td align="center"><img src="assets/captures/06-flux-en-direct.jpg" alt="Flux en direct" width="460"></td>
  </tr>
  <tr>
    <th>Historique des mesures</th>
    <th>Statistiques</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/07-historique.jpg" alt="Historique des mesures" width="460"></td>
    <td align="center"><img src="assets/captures/08-statistiques.jpg" alt="Statistiques" width="460"></td>
  </tr>
  <tr>
    <th>Alertes</th>
    <th>Moyennes par jour (7 derniers jours)</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/09-alertes.jpg" alt="Alertes" width="460"></td>
    <td align="center"><img src="assets/captures/10-moyennes-par-jour.jpg" alt="Moyennes par jour sur 7 jours" width="460"></td>
  </tr>
  <tr>
    <th>Paramètres de l'application</th>
    <th>Préférences d'affichage et session</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/captures/11-parametres-application.jpg" alt="Paramètres de l'application" width="460"></td>
    <td align="center"><img src="assets/captures/12-preferences-affichage.jpg" alt="Préférences d'affichage et session" width="460"></td>
  </tr>
</table>

## 📁 Structure du projet

```
ecosentinelle-iot/
├── backend/            API Flask, base de données, tests
│   ├── app/            routes, modèles, services, sécurité et tâches
│   ├── migrations/     migrations Alembic (0001 à 0009)
│   ├── tests/          tests automatisés (pytest)
│   ├── wsgi.py         point d'entrée du serveur
│   └── requirements.txt
├── assets/             logo, icônes et captures d'écran
├── css/                feuilles de style
├── js/                 scripts du site (connexion, tableau de bord, graphiques)
├── simulateur/         simulateur de capteurs
├── server/             ancienne version du serveur (Flask + SQLite), conservée
├── index.html          page de connexion et d'inscription
├── dashboard.html      tableau de bord
├── railway.toml        configuration du déploiement
└── sw.js               service worker (application installable)
```

## 🔧 Installation

**Prérequis** : Python 3, MySQL 8 (ou WampServer en local) et un navigateur récent.

1. **Récupérer le projet**

   ```bash
   git clone https://github.com/drahmedkaireh1408-wq/ecosentinelle-iot.git
   cd ecosentinelle-iot/backend
   ```

2. **Créer l'environnement virtuel et installer les dépendances**

   ```bash
   python -m venv .venv
   .venv\Scripts\activate          # Windows
   source .venv/bin/activate       # Linux / macOS
   pip install -r requirements-dev.txt
   ```

3. **Configurer** : copier `.env.example` vers `.env` (sous Windows : `copy .env.example .env`), puis renseigner au minimum les variables MySQL (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`). Le fichier `.env` n'est jamais versionné.

4. **Créer la base et appliquer les migrations** : créer une base MySQL vide (par exemple `ecosentinelle_iot`, en utf8mb4), puis lancer :

   ```bash
   flask --app wsgi db upgrade
   ```

5. **Créer un compte administrateur** : le dépôt ne contient aucun mot de passe. Pour tester l'application, créez votre propre compte :

   ```bash
   flask --app wsgi admin create --email vous@exemple.com --name "Votre Nom"
   ```

   Le mot de passe est demandé à la saisie : 12 caractères minimum, avec des majuscules, des minuscules et des chiffres.

6. **Lancer le serveur** :

   ```bash
   python wsgi.py
   ```

   Puis ouvrir http://127.0.0.1:5000 (le port se modifie avec `PORT` dans `.env`).

## 🧪 Tests réalisés

Les tests automatisés (pytest) s'exécutent sur une base SQLite en mémoire, sans connexion à MySQL.

| Domaine | Scénario vérifié | Fichier de test | Résultat |
|---|---|---|---|
| Inscription et vérification | Création de compte, vérification de l'adresse e-mail, code de vérification | `test_auth.py`, `test_verification_code.py` | Réussi |
| Connexion | Connexion avec le code envoyé par e-mail | `test_login_2fa.py` | Réussi |
| Mot de passe oublié | Réinitialisation du mot de passe | `test_recovery.py` | Réussi |
| Droits d'accès | Accès selon le rôle, gestion des rôles et des permissions | `test_rbac.py`, `test_roles.py` | Réussi |
| Utilisateurs | Gestion des comptes par l'administrateur | `test_users.py` | Réussi |
| Mesures | Réception des mesures envoyées par les capteurs | `test_measures.py` | Réussi |
| Alertes et tâches | Alertes et tâches automatiques | `test_alerts_tasks.py` | Réussi |
| Base de données | Migrations Alembic | `test_migrations.py` | Réussi |
| E-mails | Envoi des e-mails | `test_mail_resend.py` | Réussi |
| Fuseau horaire | Dates côté serveur et affichage côté navigateur | `test_datetime.py`, `test_clock_js.py` | Réussi |

Lancer les tests : `cd backend && python -m pytest`

**Résultats du 3 décembre 2026 : 237 tests réussis, 0 échec** (durée : environ 74 secondes, sous Windows avec pytest 8.4.2).

Pytest affiche 3 avertissements (`LegacyAPIWarning`) dans `tests/test_rbac.py`. Ils signalent l'utilisation de `Query.get()`, une méthode ancienne de SQLAlchemy 2.0. Ils ne font échouer aucun test et seront remplacés par `Session.get()` lors d'une prochaine mise à jour.

## 📄 Licence

Projet académique réalisé dans le cadre de la Licence 3 Informatique (Université de Djibouti). Aucune licence open source n'est accordée pour le moment : tous droits réservés aux auteurs.

## 🙏 Remerciements

- Dr Moubarek Barre Hassan, sponsor et encadrant, pour ses conseils et son suivi tout au long du projet.
- L'Université de Djibouti, pour la formation et le cadre du projet.
- Les membres de l'équipe, pour leur engagement pendant le projet.
