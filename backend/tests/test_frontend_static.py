"""Le bouton « Continuer avec Google » (et Microsoft / Facebook) est RÉELLEMENT retiré du frontend : pas seulement masqué."""
import re
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[2]
FILES = ["index.html", "js/auth.js", "css/auth.css"]
FORBIDDEN = [r"data-social", r"logo-google", r"logo-microsoft", r"logo-facebook", r"gModal", r"g-overlay", r"g-panel",
             r"Continuer avec Google", r"Continue with Google", r"/auth/google", r"\bMicrosoft\b", r"\bFacebook\b",
             r'class="socials?"', r'class="divider"', r"\.socials?\b", r"\.divider\b", r"openG\b", r"handleGmail"]


@pytest.mark.parametrize("name", FILES)
def test_no_google_social_button_code_in_login_frontend(name):
    text = (FRONT / name).read_text(encoding="utf-8")
    found = [p for p in FORBIDDEN if re.search(p, text)]
    assert not found, f"{name} contient encore : {found}"


def test_no_hiding_tricks_for_social_buttons():
    css = (FRONT / "css" / "auth.css").read_text(encoding="utf-8")
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"social[^{]*\{[^}]*(display\s*:\s*none|visibility\s*:\s*hidden)", css)
    assert "google" not in html.lower().replace("fonts.googleapis.com", "")


def test_no_clock_or_greeting_on_login_page():
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    js = (FRONT / "js" / "auth.js").read_text(encoding="utf-8")
    css = (FRONT / "css" / "auth.css").read_text(encoding="utf-8")
    for text in (html, js, css):
        assert not re.search(r"data-clock|auth-clock|EnviClock|clock\.js", text)
    assert not re.search(r"Bon midi|Bon après-midi|Bonsoir|Bonjour", html)


def test_login_page_is_served_without_google_markup(client):
    html = client.get("/index.html").get_data(as_text=True)
    assert "data-social" not in html and "Continuer avec Google" not in html and "data-clock" not in html
    assert 'id="loginForm"' in html and 'id="registerForm"' in html and 'id="view-mfa"' in html


def test_other_login_methods_untouched():
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    for needle in ('id="l-email"', 'id="l-pass"', 'id="l-remember"', 'data-go="forgot"', 'data-go="register"',
                   'id="verifyForm"', 'id="mfaForm"', 'id="forgotForm"', 'id="resetForm"'):
        assert needle in html, needle
