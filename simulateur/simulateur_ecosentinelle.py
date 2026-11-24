#!/usr/bin/env python3
"""Simulateur de capteurs virtuels ÉcoSentinelle IoT (module VM-UBUNTU-01), à exécuter sous Ubuntu.

Envoie toutes les 60 s les 7 grandeurs (temp, hum, aqi, wind, dir, rain, press) vers POST /api/measures.
- Authentification : en-têtes lus dans ~/.config/ecosentinelle/headers (la clé n'est jamais affichée).
- Identifiant unique par mesure (« mid », UUID) : un renvoi ne crée jamais de doublon côté serveur (réponse 200
  « duplicate »), même si la réponse précédente a été perdue pendant une coupure.
- File d'attente LOCALE PERSISTANTE (~/.local/share/ecosentinelle/file_attente.json, écriture atomique) :
  coupure réseau Ubuntu VMware <-> Windows, Flask arrêté ou simulateur redémarré : aucune mesure n'est perdue,
  tout est renvoyé dans l'ordre avec l'horodatage d'origine dès que le serveur répond.
- Arrêt propre : Ctrl+C (ou SIGTERM) ; la file est enregistrée avant de quitter.
Bibliothèque standard uniquement (Python 3.8+).
"""
import argparse
import collections
import json
import logging
import math
import os
import random
import signal
import socket
import stat
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid

DEFAULT_URL = "http://192.168.219.1:5001/api/measures"
DEFAULT_HEADERS = os.path.expanduser("~/.config/ecosentinelle/headers")
DEFAULT_QUEUE = os.path.expanduser("~/.local/share/ecosentinelle/file_attente.json")
# Plages acceptées par le backend (app/models/device.py : METRIC_LIMITS)
LIMITS = {"temp": (-40, 85), "hum": (0, 100), "aqi": (0, 5000), "press": (300, 1100),
          "wind": (0, 250), "dir": (0, 359), "rain": (0, 500)}
MAX_PENDING = 10080         # 7 jours à une mesure par minute (le serveur refuse au-delà de 7 jours)
MAX_RESEND_PER_CYCLE = 60   # renvoi progressif après une panne (sans surcharger le serveur)
MAX_AGE_MS = 7 * 24 * 3600 * 1000 - 3600 * 1000  # au-delà, le serveur refuserait l'horodatage

log = logging.getLogger("simulateur")
stop = threading.Event()


class FatalError(Exception):
    """Erreur qui ne se corrigera pas en réessayant (clé refusée, fichier d'en-têtes invalide…)."""


# ------------------------------------------------------------------ authentification
def load_headers(path):
    """Lit les lignes « Nom: valeur ». Vérifie la présence de l'identifiant et de la clé, sans jamais les afficher."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise FatalError(f"Fichier d'en-têtes introuvable : {path}")
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        log.warning("%s est lisible par d'autres utilisateurs : exécutez « chmod 600 %s ».", path, path)
    headers = {}
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, sep, value = line.partition(":")
            if not sep or not name.strip() or not value.strip():
                raise FatalError(f"{path}, ligne {n} : format attendu « Nom: valeur ».")
            headers[name.strip()] = value.strip()
    lower = {k.lower(): k for k in headers}
    for required in ("x-device-id", "x-device-key"):
        if required not in lower:
            raise FatalError(f"En-tête manquant dans {path} : {required}")
    headers["Content-Type"] = "application/json"
    headers.setdefault("User-Agent", "ecosentinelle-simulateur/2.0")
    return headers, headers[lower["x-device-id"]]


# ------------------------------------------------------------------ file d'attente persistante
class Queue:
    """File FIFO sauvegardée sur disque à chaque modification (fichier temporaire + os.replace : atomique,
    jamais de fichier à moitié écrit même en cas de coupure de courant de la VM)."""

    def __init__(self, path):
        self.path, self.items = path, collections.deque(maxlen=MAX_PENDING)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            now = int(time.time() * 1000)
            fresh = [m for m in saved if isinstance(m, dict) and m.get("mid") and now - int(m.get("t", 0)) < MAX_AGE_MS]
            self.items.extend(fresh)
            if saved:
                log.info("File d'attente restaurée : %d mesure(s) à renvoyer (%d trop ancienne(s) abandonnée(s)).",
                         len(fresh), len(saved) - len(fresh))
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as e:
            log.error("File d'attente illisible (%s) : elle est mise de côté.", type(e).__name__)
            try:
                os.replace(path, path + ".corrompu")
            except OSError:
                pass

    def save(self):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".file_attente.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(list(self.items), f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except OSError as e:
            log.error("Impossible d'enregistrer la file d'attente (%s).", type(e).__name__)
            try:
                os.remove(tmp)
            except OSError:
                pass

    def __len__(self):
        return len(self.items)


# ------------------------------------------------------------------ valeurs simulées (climat type Djibouti)
class Weather:
    """Marche aléatoire lissée autour d'un cycle journalier : valeurs plausibles et continues d'un envoi à l'autre."""

    def __init__(self):
        self.aqi, self.wind, self.dir, self.press = 80.0, 15.0, 90.0, 1010.0
        self.raining = 0

    @staticmethod
    def _clamp(metric, v):
        lo, hi = LIMITS[metric]
        return min(max(v, lo), hi)

    def sample(self):
        lt = time.localtime()
        day = math.sin((lt.tm_hour + lt.tm_min / 60 - 9) / 24 * 2 * math.pi)   # maximum vers 15 h
        temp = 32 + 5 * day + random.gauss(0, 0.3)
        hum = 60 - 15 * day + random.gauss(0, 1.0)
        self.aqi += random.gauss(0, 4) + (80 - self.aqi) * 0.05
        self.wind += random.gauss(0, 1.5) + (15 - self.wind) * 0.05
        self.dir = (self.dir + random.gauss(0, 8)) % 360
        self.press += random.gauss(0, 0.1) + (1010 - self.press) * 0.02
        if self.raining:
            self.raining -= 1
        elif random.random() < 0.01:                          # averse rare : quelques minutes
            self.raining = random.randint(3, 15)
        rain = round(random.uniform(0.1, 2.0), 1) if self.raining else 0.0
        values = {"temp": round(temp, 1), "hum": round(hum, 1), "aqi": round(self.aqi),
                  "wind": round(max(self.wind, 0), 1), "dir": int(round(self.dir)) % 360,
                  "rain": rain, "press": round(self.press, 1)}
        return {m: self._clamp(m, v) for m, v in values.items()}


# ------------------------------------------------------------------ envoi
def post(url, headers, payload, timeout):
    """Renvoie (statut HTTP, message). Lève OSError (réseau) ; ne journalise jamais les en-têtes."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(500).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read(500).decode("utf-8", "replace")
        try:
            body = json.loads(body).get("error") or body
        except (ValueError, AttributeError):
            pass
        return e.code, body


def deliver(url, headers, item, timeout):
    """True : livré (ou déjà reçu) ou définitivement refusé. False : à réessayer plus tard."""
    status, msg = post(url, headers, item, timeout)
    if status == 201:
        log.info("Mesure enregistrée (id %s) : %s", _id(msg), _summary(item))
        return True
    if status == 200:          # même « mid » déjà reçu : la réponse précédente s'était perdue
        log.info("Mesure déjà reçue par le serveur (id %s) : retirée de la file.", _id(msg))
        return True
    if status == 401:
        raise FatalError("Module non autorisé (401) : vérifiez X-Device-Id et X-Device-Key dans le fichier d'en-têtes.")
    if status == 400:
        log.error("Mesure refusée par le serveur (400 : %s) : abandonnée.", msg)
        return True
    log.warning("Serveur indisponible (HTTP %s : %s) : nouvel essai au prochain cycle.", status, msg)
    return False


def _id(body):
    try:
        return json.loads(body).get("id")
    except (ValueError, AttributeError):
        return "?"


def _summary(v):
    return (f"temp {v['temp']} °C, hum {v['hum']} %, aqi {v['aqi']}, vent {v['wind']} km/h {v['dir']}°, "
            f"pluie {v['rain']} mm, pression {v['press']} hPa")


# ------------------------------------------------------------------ boucle principale
def run(args):
    headers, device_id = load_headers(args.headers)
    queue = Queue(args.queue)
    log.info("Module %s -> %s, toutes les %d s (Ctrl+C pour arrêter).", device_id, args.url, args.interval)
    weather = Weather()
    sent = failed = 0
    was_down = False
    next_run = time.monotonic()
    while not stop.is_set():
        # mesure horodatée (ms UTC) + identifiant unique : conservée telle quelle jusqu'à sa livraison
        queue.items.append({"mid": str(uuid.uuid4()), "t": int(time.time() * 1000), **weather.sample()})
        queue.save()
        delivered = 0
        for _ in range(min(len(queue), MAX_RESEND_PER_CYCLE)):
            if stop.is_set():
                break
            try:
                if not deliver(args.url, headers, queue.items[0], args.timeout):
                    break
            except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
                reason = getattr(e, "reason", e)
                if not was_down:
                    log.warning("Erreur réseau (%s) : les mesures sont gardées dans la file locale.", reason)
                was_down = True
                failed += 1
                break
            queue.items.popleft()
            delivered += 1
            sent += 1
        if delivered:
            queue.save()
            if was_down:
                log.info("Connexion rétablie : %d mesure(s) renvoyée(s), %d encore en attente.", delivered, len(queue))
            was_down = False
        elif was_down:
            log.warning("Toujours hors ligne : %d mesure(s) en attente dans %s.", len(queue), args.queue)
        if len(queue) == MAX_PENDING:
            log.warning("File d'attente pleine (%d) : les mesures les plus anciennes sont abandonnées.", MAX_PENDING)
        if args.once:
            break
        next_run += args.interval
        stop.wait(max(0.0, next_run - time.monotonic()))   # interrompu immédiatement par Ctrl+C
    queue.save()
    log.info("Arrêt : %d mesure(s) envoyée(s), %d erreur(s) réseau, %d en attente (conservée(s) pour le "
             "prochain démarrage).", sent, failed, len(queue))
    return 0 if not len(queue) else 3


def main():
    p = argparse.ArgumentParser(description="Simulateur de capteurs virtuels ÉcoSentinelle IoT")
    p.add_argument("--url", default=os.environ.get("ECOSENTINELLE_URL", DEFAULT_URL))
    p.add_argument("--headers", default=DEFAULT_HEADERS, help="fichier d'en-têtes (X-Device-Id, X-Device-Key)")
    p.add_argument("--queue", default=DEFAULT_QUEUE, help="fichier de la file d'attente locale")
    p.add_argument("--interval", type=int, default=60, help="secondes entre deux mesures (défaut : 60)")
    p.add_argument("--timeout", type=float, default=10, help="délai maximal d'une requête en secondes")
    p.add_argument("--once", action="store_true", help="une seule mesure puis arrêt (test)")
    args = p.parse_args()
    if args.interval < 5:
        p.error("--interval doit être d'au moins 5 secondes.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")

    def on_signal(signum, _frame):
        if not stop.is_set():
            log.info("Signal %s reçu : arrêt après l'opération en cours…", signal.Signals(signum).name)
        stop.set()
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    try:
        sys.exit(run(args))
    except FatalError as e:
        log.error("%s", e)
        sys.exit(2)


if __name__ == "__main__":
    main()
