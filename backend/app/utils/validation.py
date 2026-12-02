"""Validation des données reçues (reprise de server/app.py)."""
import base64
import re
import zoneinfo
from functools import lru_cache
from urllib.parse import urlparse

from .errors import ApiError

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
PHOTO_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$")
MAGIC = {"jpeg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n", "webp": b"RIFF"}
MAX_PHOTO_B64 = 400_000  # ~300 Ko d'image


def clean_name(v):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    if not 2 <= len(v) <= 80 or re.search(r"[\x00-\x1f<>]", v):
        raise ApiError("Entrez un nom valide (2 à 80 caractères).", field="name")
    return v


def clean_email(v):
    v = str(v or "").strip().lower()
    if len(v) > 254 or not EMAIL_RE.match(v):
        raise ApiError("Veuillez saisir une adresse e-mail valide.", field="email")
    return v


def check_password(v):
    v = v if isinstance(v, str) else ""
    if not 8 <= len(v) <= 128:
        raise ApiError("Le mot de passe doit contenir entre 8 et 128 caractères.", field="password")
    return v


def clean_photo(v):
    """Data URL JPEG/PNG/WebP de taille bornée, signature du fichier vérifiée."""
    m = PHOTO_RE.match(v or "")
    if not m or len(v) > MAX_PHOTO_B64:
        raise ApiError("Photo invalide (JPG, PNG ou WebP, 300 Ko maximum).", field="photo")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        raise ApiError("Photo invalide.", field="photo")
    if not raw.startswith(MAGIC[m.group(1)]) or (m.group(1) == "webp" and raw[8:12] != b"WEBP"):
        raise ApiError("Photo invalide.", field="photo")
    return v


def clean_remote_photo(url):
    """URL de photo fournie par un fournisseur OAuth : https uniquement."""
    if isinstance(url, str) and len(url) <= 600 and urlparse(url).scheme == "https":
        return url
    return None


@lru_cache(maxsize=1)
def _timezones():
    return frozenset(zoneinfo.available_timezones())


def clean_timezone(v, strict=False):
    """Fuseau IANA (ex. « Africa/Djibouti »). Valeur invalide : None, ou erreur 400 si strict (modification de profil)."""
    if isinstance(v, str) and len(v) <= 64 and v in _timezones():
        return v
    if strict:
        raise ApiError("Fuseau horaire invalide.", field="timezone")
    return None


def _tz_table(name):
    """Lignes utiles d'un fichier .tab de la base IANA (paquet tzdata, sinon /usr/share/zoneinfo)."""
    text = None
    try:
        from importlib.resources import files
        text = files("tzdata").joinpath("zoneinfo", name).read_text(encoding="utf-8")
    except (ImportError, FileNotFoundError, ModuleNotFoundError):
        for base in ("/usr/share/zoneinfo", "/usr/lib/zoneinfo"):
            try:
                with open(f"{base}/{name}", encoding="utf-8") as f:
                    text = f.read()
                break
            except OSError:
                continue
    if text is None:
        return []
    return [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]


@lru_cache(maxsize=1)
def country_timezones():
    """{ code ISO 3166-1 alpha-2 : [fuseaux IANA] } d'après zone.tab ; seuls les fuseaux disponibles sont gardés."""
    zones, out = _timezones(), {}
    for cols in _tz_table("zone.tab"):
        if len(cols) >= 3 and cols[2] in zones:
            out.setdefault(cols[0], []).append(cols[2])
    return out


@lru_cache(maxsize=1)
def _countries():
    codes = {cols[0] for cols in _tz_table("iso3166.tab") if cols and len(cols[0]) == 2}
    return frozenset(codes or country_timezones())


def clean_country(v):
    """Code pays ISO 3166-1 alpha-2 (ex. « DJ ») ; erreur 400 sinon."""
    if isinstance(v, str) and re.fullmatch(r"[A-Z]{2}", v) and v in _countries():
        return v
    raise ApiError("Pays invalide.", field="country")


def json_body(request):
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError("Requête invalide.")
    return d
