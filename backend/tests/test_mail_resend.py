"""Envoi par l'API HTTPS de Resend (MAIL_PROVIDER=resend) : l'appel HTTP est simulé, aucun e-mail réel."""
import pytest
import requests

from app.services import mail


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body if body is not None else {"id": "fake-id"}

    def json(self):
        return self._body


@pytest.fixture
def resend_app(app):
    """Application configurée pour Resend, avec le vrai expéditeur (pas la boîte en mémoire du conftest)."""
    app.extensions.pop("mail_sender")
    app.config.update(MAIL_PROVIDER="resend", RESEND_API_KEY="re_test_cle_factice",
                      MAIL_FROM="EcoSentinelle <alertes@test.dj>", SMTP_USERNAME=None, SMTP_PASSWORD=None)
    return app


class Calls(list):
    response = None  # réponse simulée ; None -> 200


@pytest.fixture
def calls(monkeypatch):
    calls = Calls()

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return calls.response or FakeResponse()

    monkeypatch.setattr(mail.requests, "post", fake_post)
    monkeypatch.setattr(mail.smtplib, "SMTP", lambda *a, **k: pytest.fail("SMTP ne doit pas être utilisé"))
    return calls


def test_resend_appel_https(resend_app, calls):
    mail.send("dest@test.dj", "Sujet", "Texte brut", "<p>HTML</p>")
    assert len(calls) == 1
    url, kw = calls[0]
    assert url == "https://api.resend.com/emails"
    assert kw["headers"]["Authorization"] == "Bearer re_test_cle_factice"
    assert kw["timeout"]
    body = kw["json"]
    assert body["from"] == "EcoSentinelle <alertes@test.dj>"
    assert body["to"] == ["dest@test.dj"]
    assert body["subject"] == "Sujet"
    assert body["html"].strip() == "<p>HTML</p>"
    assert body["text"].strip() == "Texte brut"
    assert "bcc" not in body


def test_resend_copie_cachee_pour_les_alertes(resend_app, calls):
    mail.send("alertes@test.dj", "Alerte", "t", "<p>h</p>", bcc=["a1@test.dj", "a2@test.dj"])
    assert calls[0][1]["json"]["bcc"] == ["a1@test.dj", "a2@test.dj"]


def test_resend_config_requise(resend_app):
    resend_app.config.update(RESEND_API_KEY=None)
    assert mail.missing_settings() == ["RESEND_API_KEY"]  # SMTP_* non exigés avec Resend
    with pytest.raises(mail.MailNotConfigured):
        mail.send("dest@test.dj", "s", "t", "<p>h</p>")


@pytest.mark.parametrize("status,transient", [(401, True), (429, True), (500, True), (422, False)])
def test_resend_erreurs_http(resend_app, calls, status, transient):
    calls.response = FakeResponse(status, {"message": "refus"})
    with pytest.raises(mail.MailSendError) as e:
        mail.send("dest@test.dj", "s", "t", "<p>h</p>")
    assert e.value.transient is transient
    assert len(calls) == 1  # une réponse HTTP n'est pas une coupure : pas de nouvel essai


def test_resend_coupure_reseau_un_seul_nouvel_essai(resend_app, monkeypatch):
    attempts = []

    def flaky(url, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise requests.ConnectionError("reset")
        return FakeResponse()

    monkeypatch.setattr(mail.requests, "post", flaky)
    mail.send("dest@test.dj", "s", "t", "<p>h</p>")
    assert len(attempts) == 2


def test_smtp_reste_le_defaut(app, monkeypatch):
    """Sans MAIL_PROVIDER=resend, le chemin SMTP est utilisé comme avant (aucun appel HTTP)."""
    app.extensions.pop("mail_sender")
    used = []
    monkeypatch.setattr(mail.requests, "post", lambda *a, **k: pytest.fail("Resend ne doit pas être appelé"))
    monkeypatch.setattr(mail, "smtp_send", lambda cfg, msg: used.append(msg["To"]))
    for provider in (None, "smtp", "autre"):
        app.config["MAIL_PROVIDER"] = provider
        mail.send("dest@test.dj", "s", "t", "<p>h</p>")
    assert used == ["dest@test.dj"] * 3
