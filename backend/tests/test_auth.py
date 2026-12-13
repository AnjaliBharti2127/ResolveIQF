import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app import auth
from app.config import Settings, get_settings


def test_missing_and_malformed_tokens_are_rejected(client):
    r = client.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    r = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_expired_and_wrong_signature_tokens_are_rejected(client):
    s = get_settings()
    base = {"sub": str(uuid.uuid4()), "aud": "authenticated", "iss": auth.DEV_ISSUER}
    expired = jwt.encode({**base, "exp": datetime.now(UTC) - timedelta(minutes=1)}, s.dev_jwt_secret, algorithm="HS256")
    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"].lower()
    forged = jwt.encode({**base, "exp": datetime.now(UTC) + timedelta(hours=1)}, "x" * 40, algorithm="HS256")
    assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_valid_token_for_unknown_user_is_provisioned_but_not_a_member(client):
    s = get_settings()
    claims = {"sub": str(uuid.uuid4()), "email": f"new-{uuid.uuid4().hex[:6]}@example.com", "aud": "authenticated",
              "iss": auth.DEV_ISSUER, "exp": datetime.now(UTC) + timedelta(hours=1)}
    token = jwt.encode(claims, s.dev_jwt_secret, algorithm="HS256")
    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_a_member"


def test_supabase_hs256_verification(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: Settings(auth_mode="supabase", supabase_jwt_secret="s" * 40))
    good = jwt.encode({"sub": "u1", "aud": "authenticated", "exp": datetime.now(UTC) + timedelta(minutes=5)},
                      "s" * 40, algorithm="HS256")
    assert auth.verify_token(good)["sub"] == "u1"
    wrong_aud = jwt.encode({"sub": "u1", "aud": "anon", "exp": datetime.now(UTC) + timedelta(minutes=5)},
                           "s" * 40, algorithm="HS256")
    with pytest.raises(auth.Unauthorized):
        auth.verify_token(wrong_aud)


def test_supabase_jwks_verification(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(auth, "get_settings", lambda: Settings(auth_mode="supabase", supabase_url="https://x.supabase.co"))

    class FakeJwks:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": key.public_key()})()
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwks())
    token = jwt.encode({"sub": "u2", "aud": "authenticated", "exp": datetime.now(UTC) + timedelta(minutes=5)},
                       key, algorithm="RS256")
    assert auth.verify_token(token)["sub"] == "u2"
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad = jwt.encode({"sub": "u2", "aud": "authenticated", "exp": datetime.now(UTC) + timedelta(minutes=5)},
                     other, algorithm="RS256")
    with pytest.raises(auth.Unauthorized):
        auth.verify_token(bad)


@pytest.mark.parametrize("overrides", [
    {"auth_mode": "dev"},
    {"auth_mode": "supabase", "supabase_url": "https://x.supabase.co", "sandbox_mode": "local"},
    {"auth_mode": "supabase", "supabase_url": "https://x.supabase.co", "sandbox_mode": "disabled", "cors_origins": ["*"]},
])
def test_production_refuses_unsafe_configuration(overrides):
    with pytest.raises(ValueError):
        Settings(environment="production", **overrides)


def test_production_accepts_safe_configuration():
    s = Settings(environment="production", auth_mode="supabase", supabase_url="https://x.supabase.co",
                 sandbox_mode="disabled", cors_origins=["https://app.example.com"])
    assert s.environment == "production"


def test_dev_login_disabled_outside_dev_mode(client, monkeypatch):
    from app.routers import system
    monkeypatch.setattr(system, "get_settings", lambda: Settings(auth_mode="supabase", supabase_jwt_secret="s" * 40))
    r = client.post("/api/v1/auth/dev-login", json={"email": "sam@demo.resolveiq.dev"})
    assert r.status_code == 403


def _foreign_token(sub: str, email: str) -> str:
    """A token signed like a dev token but with an identity-provider subject that is not a profile id."""
    s = get_settings()
    return jwt.encode({"sub": sub, "email": email, "aud": "authenticated", "iss": auth.DEV_ISSUER,
                       "exp": datetime.now(UTC) + timedelta(minutes=5)}, s.dev_jwt_secret, algorithm="HS256")


def test_existing_email_is_not_linked_automatically_and_admin_link_grants_access(client):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import AuditEvent, User
    from scripts.link_user import link

    sub = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {_foreign_token(sub, 'Riya@demo.resolveiq.dev')}"}
    r = client.get("/api/v1/me", headers=headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_not_linked"
    with session_scope() as db:  # nothing was created by the refused sign-in
        assert db.scalar(select(User).where(User.id == uuid.UUID(sub))) is None

    assert "Linked riya@demo.resolveiq.dev" in link("riya@demo.resolveiq.dev", sub)
    r = client.get("/api/v1/me", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["user"]["email"] == "riya@demo.resolveiq.dev" and r.json()["role"] == "requester"
    with session_scope() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "member.auth_linked")) is not None

    with pytest.raises(SystemExit, match="already linked"):
        link("arjun@demo.resolveiq.dev", sub)


def test_me_reports_sample_data_and_integration_status(api):
    ws = api.as_("riya").get("/me").json()["workspace"]
    assert ws["sample_data"] is True  # the seeded organisations are labelled as sample data
    assert set(ws) == {"sample_data", "ai_provider", "ai_configured", "routine_model", "hard_model",
                       "github_configured", "sandbox_mode"}
    assert ws["ai_provider"] == "groq" and ws["ai_configured"] is False  # tests run without a key
    assert isinstance(ws["github_configured"], bool)


def test_integration_checks_report_real_reachability(api, monkeypatch):
    import httpx

    from app.config import get_settings
    from app.services import integrations as ig
    s = get_settings()
    body = api.as_("riya").get("/integrations?refresh=true").json()["integrations"]
    assert body["database"]["state"] == "verified"
    assert body["ai"] == {"state": "not_configured", "provider": "groq",
                          "detail": "GROQ_API_KEY is not set; agent runs fail with an explicit error"}
    assert body["sandbox"]["state"] == "verified" and body["sandbox"]["isolation"] == "jail"

    ok = httpx.MockTransport(lambda r: httpx.Response(200, json={"id": r.url.path.rsplit("/", 1)[-1]}))
    missing = httpx.MockTransport(lambda r: httpx.Response(404 if "opus" in r.url.path else 200, json={}))
    rejected = httpx.MockTransport(lambda r: httpx.Response(401, json={}))
    keyed = s.model_copy(update={"anthropic_api_key": "test-key"})
    assert ig.check_claude(keyed, ok)["state"] == "verified"
    assert "claude-opus-5-5 (hard)" in ig.check_claude(keyed, missing)["detail"]
    assert ig.check_claude(keyed, rejected)["state"] == "unavailable"
    assert "test-key" not in str(ig.check_claude(keyed, rejected))

    grq = s.model_copy(update={"ai_provider": "groq", "groq_api_key": "grq-key", "groq_model": "openai/gpt-oss-120b",
                               "groq_model_hard": "", "groq_fallback_model": "openai/gpt-oss-20b"})
    gseen = []
    def groq_ok(r):
        gseen.append((r.url.path, r.headers.get("authorization")))
        return httpx.Response(200, json={})
    assert ig.check_ai(grq, httpx.MockTransport(groq_ok))["state"] == "verified"
    assert gseen == [("/openai/v1/models/openai/gpt-oss-120b", "Bearer grq-key"),
                     ("/openai/v1/models/openai/gpt-oss-20b", "Bearer grq-key")]   # metadata only, no completion
    no_20b = httpx.MockTransport(lambda r: httpx.Response(404 if r.url.path.endswith("20b") else 200, json={}))
    assert "openai/gpt-oss-20b (fallback)" in ig.check_ai(grq, no_20b)["detail"]
    assert "grq-key" not in str(ig.check_ai(grq, httpx.MockTransport(lambda r: httpx.Response(401, json={}))))

    gem = s.model_copy(update={"ai_provider": "gemini", "gemini_api_key": "gem-key", "gemini_model": "gemini-a", "gemini_model_hard": "gemini-b"})
    seen = []
    def gem_ok(r):
        seen.append((r.url.path, r.headers.get("x-goog-api-key")))
        return httpx.Response(200, json={})
    assert ig.check_ai(gem, httpx.MockTransport(gem_ok))["state"] == "verified"
    assert seen == [("/v1beta/models/gemini-a", "gem-key"), ("/v1beta/models/gemini-b", "gem-key")]  # metadata only
    gem_missing = httpx.MockTransport(lambda r: httpx.Response(404 if r.url.path.endswith("-b") else 200, json={}))
    assert "gemini-b (hard)" in ig.check_ai(gem, gem_missing)["detail"]
    bad_key = httpx.MockTransport(lambda r: httpx.Response(400, json={"error": {"message": "API key not valid"}}))
    assert ig.check_ai(gem, bad_key)["state"] == "unavailable"
    assert "gem-key" not in str(ig.check_ai(gem, bad_key))
    claude_selected = keyed.model_copy(update={"ai_provider": "anthropic"})
    assert ig.check_ai(claude_selected, ok)["provider"] == "anthropic"

    gh = s.model_copy(update={"github_token": "t", "github_repo": "acme/app"})
    no_push = httpx.MockTransport(lambda r: httpx.Response(200, json={"permissions": {"push": False}}))
    assert ig.check_github(gh, no_push)["state"] == "unavailable"
    yes = httpx.MockTransport(lambda r: httpx.Response(200, json={"permissions": {"push": True}}))
    assert ig.check_github(gh, yes)["state"] == "verified"
    gone = httpx.MockTransport(lambda r: httpx.Response(404, json={}))
    assert ig.check_github(gh, gone)["state"] == "unavailable"
