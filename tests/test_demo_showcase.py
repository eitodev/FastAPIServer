from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.demo import delete_visitor_created_data, seed_demo_catalog
from app.domains.currency_catalog.models import CurrencyDefinition
from app.domains.item_catalog.models import ItemDefinition
from app.main import app
from app.models import AdminUser, Document, Player, Role
from app.rate_limit import demo_login_rate_limiter
from app.rbac import PERMISSIONS
from app.security import create_access_token, decode_access_token
from app.services.rbac import seed_showcase_role, seed_viewer_role
from tests.conftest import TEST_PASSWORD_HASH


@pytest.fixture
def demo_settings(monkeypatch):
    demo_login_rate_limiter.clear()
    monkeypatch.setattr(settings, "app_env", "demo")
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://demo:demo@db:5432/game_demo",
    )
    monkeypatch.setattr(settings, "demo_showcase_username", "showcase")
    monkeypatch.setattr(settings, "demo_viewer_username", "viewer")
    monkeypatch.setattr(settings, "demo_login_rate_limit", 30)
    monkeypatch.setattr(settings, "demo_login_rate_window_seconds", 60)
    yield
    demo_login_rate_limiter.clear()


def create_demo_accounts(test_engine):
    with Session(test_engine) as session:
        showcase_role = seed_showcase_role(session)
        viewer_role = seed_viewer_role(session)
        showcase = AdminUser(
            id=uuid4(),
            username="showcase",
            email="showcase@example.com",
            hashed_password=TEST_PASSWORD_HASH,
            is_demo_seed=True,
            roles=[showcase_role],
        )
        viewer = AdminUser(
            id=uuid4(),
            username="viewer",
            email="viewer@example.com",
            hashed_password=TEST_PASSWORD_HASH,
            is_demo_seed=True,
            roles=[viewer_role],
        )
        session.add_all([showcase, viewer])
        session.commit()
        session.refresh(showcase)
        session.refresh(viewer)
        return showcase, viewer


def token_client(admin: AdminUser) -> TestClient:
    return TestClient(
        app,
        headers={"Authorization": f"Bearer {create_access_token(admin.id)}"},
    )


def test_demo_login_is_hidden_outside_demo_environment(unauthenticated_client, test_engine):
    create_demo_accounts(test_engine)
    response = unauthenticated_client.post(
        "/api/v1/auth/demo-login", json={"account": "showcase"}
    )
    assert response.status_code == 404


def test_demo_login_showcase_and_viewer(
    unauthenticated_client, test_engine, demo_settings
):
    showcase, viewer = create_demo_accounts(test_engine)

    showcase_response = unauthenticated_client.post(
        "/api/v1/auth/demo-login", json={"account": "showcase"}
    )
    assert showcase_response.status_code == 200
    showcase_token = showcase_response.json()["access_token"]
    assert decode_access_token(showcase_token) == showcase.id

    me = unauthenticated_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {showcase_token}"}
    )
    assert me.status_code == 200
    assert me.json()["is_demo_seed"] is True
    assert me.json()["roles"] == ["Demo Showcase"]
    assert set(me.json()["permission_codes"]) == set(PERMISSIONS)

    viewer_response = unauthenticated_client.post(
        "/api/v1/auth/demo-login", json={"account": "viewer"}
    )
    assert viewer_response.status_code == 200
    viewer_token = viewer_response.json()["access_token"]
    assert decode_access_token(viewer_token) == viewer.id
    viewer_me = unauthenticated_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {viewer_token}"}
    )
    assert viewer_me.json()["roles"] == ["Viewer"]
    assert viewer_me.json()["permission_codes"] == ["player:read"]


def test_demo_login_fails_closed_when_account_is_not_configured(
    unauthenticated_client, demo_settings, monkeypatch
):
    monkeypatch.setattr(settings, "demo_showcase_username", None)
    response = unauthenticated_client.post(
        "/api/v1/auth/demo-login", json={"account": "showcase"}
    )
    assert response.status_code == 404


def test_demo_login_rate_limit(unauthenticated_client, test_engine, demo_settings, monkeypatch):
    create_demo_accounts(test_engine)
    monkeypatch.setattr(settings, "demo_login_rate_limit", 2)
    for _ in range(2):
        assert (
            unauthenticated_client.post(
                "/api/v1/auth/demo-login", json={"account": "showcase"}
            ).status_code
            == 200
        )
    assert (
        unauthenticated_client.post(
            "/api/v1/auth/demo-login", json={"account": "showcase"}
        ).status_code
        == 429
    )


def test_showcase_can_crud_visitor_data_but_not_seed_data(
    db_override, test_engine, demo_settings
):
    showcase, viewer = create_demo_accounts(test_engine)
    with Session(test_engine) as session:
        seed_demo_catalog(session)
        seed_player = Player(
            id=uuid4(),
            player_code="synthetic-public-demo-000001",
            nickname="Seed Player",
            is_demo_seed=True,
        )
        session.add(seed_player)
        session.commit()
        seed_player_id = seed_player.id
        seed_item_id = session.scalar(
            select(ItemDefinition.id).where(ItemDefinition.code == "demo-gold")
        )
        if seed_item_id is None:
            seed_item_id = session.scalar(
                select(ItemDefinition.id).where(
                    ItemDefinition.code == "demo-healing-potion"
                )
            )

    with token_client(showcase) as client:
        created_player = client.post(
            "/api/v1/players",
            json={"player_code": "visitor-player", "nickname": "Visitor"},
        )
        assert created_player.status_code == 201
        assert created_player.json()["is_demo_seed"] is False
        player_id = created_player.json()["id"]
        assert (
            client.put(
                f"/api/v1/players/{player_id}", json={"email": "visitor@example.com"}
            ).status_code
            == 200
        )
        assert client.delete(f"/api/v1/players/{player_id}").status_code == 204

        assert client.delete(f"/api/v1/players/{seed_player_id}").status_code == 403
        assert (
            client.put(
                f"/api/v1/players/{seed_player_id}",
                json={"email": "seed-updated@example.com"},
            ).status_code
            == 200
        )
        assert client.delete(f"/api/v1/items/{seed_item_id}").status_code == 403
        assert (
            client.put(
                f"/api/v1/items/{seed_item_id}", json={"is_active": False}
            ).status_code
            == 403
        )

        created_item = client.post(
            "/api/v1/items",
            json={"code": "visitor-item", "name": "Visitor Item"},
        )
        assert created_item.status_code == 201
        item_id = created_item.json()["id"]
        assert (
            client.put(f"/api/v1/items/{item_id}", json={"name": "Renamed"}).status_code
            == 200
        )
        assert client.delete(f"/api/v1/items/{item_id}").status_code == 204

        assert client.delete(f"/api/v1/admin-users/{viewer.id}").status_code == 403
        assert (
            client.put(
                f"/api/v1/admin-users/{viewer.id}", json={"email": "changed@example.com"}
            ).status_code
            == 403
        )

        created_admin = client.post(
            "/api/v1/admin-users",
            json={
                "username": "visitor-admin",
                "email": "visitor-admin@example.com",
                "password": "VisitorPassword123!",
            },
        )
        assert created_admin.status_code == 201
        admin_id = created_admin.json()["id"]

        roles = {role["name"]: role for role in client.get("/api/v1/roles").json()}
        assert (
            client.post(
                f"/api/v1/admin-users/{admin_id}/roles/{roles['Demo Showcase']['id']}"
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/admin-users/{admin_id}/roles/{roles['Super Admin']['id']}"
            ).status_code
            == 403
        )

        custom_role = client.post(
            "/api/v1/roles", json={"name": "Visitor Role"}
        )
        assert custom_role.status_code == 201
        role_id = custom_role.json()["id"]
        permissions = client.get("/api/v1/permissions").json()
        player_delete = next(
            permission for permission in permissions if permission["code"] == "player:delete"
        )
        assert (
            client.put(
                f"/api/v1/roles/{role_id}/permissions",
                json={"permission_ids": [player_delete["id"]]},
            ).status_code
            == 200
        )
        assert (
            client.post(f"/api/v1/admin-users/{admin_id}/roles/{role_id}").status_code
            == 200
        )

    with Session(test_engine) as session:
        visitor_admin = session.scalar(
            select(AdminUser).where(AdminUser.username == "visitor-admin")
        )
        assert visitor_admin is not None
        session.expunge(visitor_admin)

    with token_client(visitor_admin) as client:
        # A custom role cannot bypass seed protection.
        assert client.delete(f"/api/v1/players/{seed_player_id}").status_code == 403


def test_demo_creation_cap(db_override, test_engine, demo_settings, monkeypatch):
    showcase, _ = create_demo_accounts(test_engine)
    monkeypatch.setattr(settings, "demo_max_created_players", 1)
    with token_client(showcase) as client:
        assert (
            client.post(
                "/api/v1/players",
                json={"player_code": "visitor-one", "nickname": "One"},
            ).status_code
            == 201
        )
        response = client.post(
            "/api/v1/players",
            json={"player_code": "visitor-two", "nickname": "Two"},
        )
        assert response.status_code == 409
        assert "Demo limit reached" in response.json()["detail"]


def test_delete_visitor_created_data_preserves_seed_data(test_engine):
    showcase, viewer = create_demo_accounts(test_engine)
    with Session(test_engine) as session:
        seed_demo_catalog(session)
        session.add_all(
            [
                Player(
                    player_code="synthetic-public-demo-000001",
                    nickname="Seed",
                    is_demo_seed=True,
                ),
                Player(player_code="visitor-player", nickname="Visitor"),
                ItemDefinition(code="visitor-item", name="Visitor Item"),
                CurrencyDefinition(code="visitor-currency", name="Visitor Currency"),
                Document(title="Visitor doc", content="Delete me"),
                Document(title="Seed doc", content="Keep me", is_demo_seed=True),
                AdminUser(
                    username="visitor-admin",
                    email="visitor-admin@example.com",
                    hashed_password=TEST_PASSWORD_HASH,
                ),
                Role(name="Visitor Role", is_system=False),
            ]
        )
        session.commit()

        delete_visitor_created_data(session)
        session.commit()

        assert session.scalar(select(Player).where(Player.player_code == "visitor-player")) is None
        assert (
            session.scalar(
                select(Player).where(Player.player_code == "synthetic-public-demo-000001")
            )
            is not None
        )
        assert session.scalar(select(ItemDefinition).where(ItemDefinition.code == "visitor-item")) is None
        assert (
            session.scalar(
                select(ItemDefinition).where(ItemDefinition.code == "demo-healing-potion")
            )
            is not None
        )
        assert (
            session.scalar(
                select(CurrencyDefinition).where(
                    CurrencyDefinition.code == "visitor-currency"
                )
            )
            is None
        )
        assert session.scalar(select(Document).where(Document.title == "Visitor doc")) is None
        assert session.scalar(select(Document).where(Document.title == "Seed doc")) is not None
        assert (
            session.scalar(select(AdminUser).where(AdminUser.username == "visitor-admin"))
            is None
        )
        assert session.get(AdminUser, showcase.id) is not None
        assert session.get(AdminUser, viewer.id) is not None
        assert session.scalar(select(Role).where(Role.name == "Visitor Role")) is None
        assert session.scalar(select(Role).where(Role.name == "Demo Showcase")) is not None
