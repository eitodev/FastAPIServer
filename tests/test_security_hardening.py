from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.client_ip import get_client_ip
from app.config import Settings, settings
from app.domains.currency_catalog.schemas import CurrencyCreate
from app.domains.item_catalog.schemas import ItemCreate
from app.main import app
from app.models import AuditLog
from app.rate_limit import login_rate_limiter
from app.schemas import DocumentCreate, RoleCreate
from app.security import create_access_token

STRONG_SECRET = "test-only-strong-secret-value-0123456789abcdef"


@pytest.fixture(autouse=True)
def clear_login_limiter():
    login_rate_limiter.clear()
    yield
    login_rate_limiter.clear()


def test_login_rate_limit_blocks_after_limit_and_isolates_username(
    unauthenticated_client, monkeypatch
):
    monkeypatch.setattr(settings, "login_rate_limit", 3)
    payload = {"username": "test-actor", "password": "WrongPassword123!"}
    for _ in range(3):
        assert unauthenticated_client.post("/api/v1/auth/login", json=payload).status_code == 401
    blocked = unauthenticated_client.post("/api/v1/auth/login", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == str(settings.login_rate_window_seconds)

    # A different username from the same client is a separate bucket.
    other = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"username": "someone-else", "password": "WrongPassword123!"},
    )
    assert other.status_code == 401


def test_login_rate_limit_records_security_audit(unauthenticated_client, test_engine, monkeypatch):
    monkeypatch.setattr(settings, "login_rate_limit", 1)
    payload = {"username": "test-actor", "password": "WrongPassword123!"}
    assert unauthenticated_client.post("/api/v1/auth/login", json=payload).status_code == 401
    assert unauthenticated_client.post("/api/v1/auth/login", json=payload).status_code == 429
    with Session(test_engine) as session:
        events = list(
            session.scalars(select(AuditLog).where(AuditLog.action == "auth.login"))
        )
    assert any(
        event.status == "failure" and event.error_message == "rate_limited" for event in events
    )


def _fake_request(peer: str, forwarded: str | None = None):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)


def test_forwarded_for_ignored_from_untrusted_peer(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_ips", "")
    assert get_client_ip(_fake_request("203.0.113.9", "198.51.100.7")) == "203.0.113.9"


def test_forwarded_for_honoured_from_trusted_proxy(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_ips", "172.18.0.0/16")
    # Client -> trusted proxy: real client is the untrusted hop.
    assert get_client_ip(_fake_request("172.18.0.5", "198.51.100.7")) == "198.51.100.7"
    # Spoofed entries prepended by the client stay left of the address the
    # trusted proxy appended, so the rightmost untrusted hop wins.
    assert (
        get_client_ip(_fake_request("172.18.0.5", "1.2.3.4, 198.51.100.7"))
        == "198.51.100.7"
    )
    # Malformed header falls back to the peer address.
    assert get_client_ip(_fake_request("172.18.0.5", "not-an-ip")) == "172.18.0.5"


def test_placeholder_secrets_are_rejected():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://game_demo:real-password@db:5432/game_demo",
            jwt_secret_key="replace-with-a-random-secret-of-at-least-32-characters",
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url=(
                "postgresql+psycopg://game_demo:"
                "replace-with-a-long-random-url-safe-password@db:5432/game_demo"
            ),
            jwt_secret_key=STRONG_SECRET,
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://documents:documents@db:5432/documents",
            jwt_secret_key=STRONG_SECRET,
        )


def test_strong_secrets_are_accepted():
    configured = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://game_demo:real-password@db:5432/game_demo",
        jwt_secret_key=STRONG_SECRET,
    )
    assert configured.login_rate_limit == 10
    assert configured.trusted_proxy_ips == ""


def test_unbounded_write_fields_are_capped():
    with pytest.raises(ValidationError):
        DocumentCreate(title="note", content="x" * 10_001)
    with pytest.raises(ValidationError):
        RoleCreate(name="Support", description="x" * 1_001)
    with pytest.raises(ValidationError):
        ItemCreate(code="potion", name="Potion", description="x" * 1_001)
    with pytest.raises(ValidationError):
        CurrencyCreate(code="gold", name="Gold", description="x" * 1_001)
    # Values at the cap remain valid.
    assert DocumentCreate(title="note", content="x" * 10_000).content
    assert RoleCreate(name="Support", description="x" * 1_000).description


def test_non_stackable_grant_cap_and_stackable_unaffected(client):
    player = client.post(
        "/api/v1/players", json={"player_code": "cap-player", "nickname": "Cap"}
    ).json()
    relic = client.post(
        "/api/v1/items",
        json={"code": "cap_relic", "name": "Relic", "is_stackable": False},
    ).json()
    potion = client.post(
        "/api/v1/items", json={"code": "cap_potion", "name": "Potion", "is_stackable": True}
    ).json()

    def grant(item_id, quantity):
        return client.post(
            f"/api/v1/players/{player['id']}/inventory/items/{item_id}/grant",
            json={"operation_id": str(uuid4()), "quantity": quantity, "reason": "cap test"},
        )

    assert grant(relic["id"], 101).status_code == 400
    assert grant(relic["id"], 100).status_code == 200
    assert grant(potion["id"], 101).status_code == 200


def test_admin_update_cannot_modify_super_admin_except_themselves(client, test_admin):
    # Give a second admin only admin:update.
    role = client.post("/api/v1/roles", json={"name": "Account Editor"}).json()
    permissions = client.get("/api/v1/permissions").json()
    admin_update = next(item for item in permissions if item["code"] == "admin:update")
    assert (
        client.put(
            f"/api/v1/roles/{role['id']}/permissions",
            json={"permission_ids": [admin_update["id"]]},
        ).status_code
        == 200
    )
    editor = client.post(
        "/api/v1/admin-users",
        json={
            "username": "account-editor",
            "email": "editor@example.com",
            "password": "EditorPassword123!",
        },
    ).json()
    assert client.post(f"/api/v1/admin-users/{editor['id']}/roles/{role['id']}").status_code == 200

    editor_client = TestClient(
        app, headers={"Authorization": f"Bearer {create_access_token(UUID(editor['id']))}"}
    )
    blocked = editor_client.put(
        f"/api/v1/admin-users/{test_admin.id}", json={"password": "HijackedPassword123!"}
    )
    assert blocked.status_code == 403

    # The Super Admin themselves may still rotate their own password.
    rotated = client.put(
        f"/api/v1/admin-users/{test_admin.id}", json={"password": "RotatedPassword123!"}
    )
    assert rotated.status_code == 200
