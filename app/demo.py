from datetime import datetime, timezone

from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from app.config import settings
from app.domains.currency_catalog.models import CurrencyDefinition
from app.domains.item_catalog.models import ItemDefinition
from app.models import AdminUser, Document, Player, Role
from app.rbac import DEMO_ROLE_NAME, SHOWCASE_ROLE_NAME, VIEWER_ROLE_NAME
from app.services.rbac import seed_demo_role, seed_showcase_role, seed_viewer_role
from app.synthetic_data.generator import ensure_nonproduction_enabled, generate_dataset

DEMO_CATALOG_ITEMS = (
    {
        "code": "demo-healing-potion",
        "name": "Healing Potion",
        "description": "Synthetic stackable recovery item.",
        "is_stackable": True,
        "max_stack": 9999,
    },
    {
        "code": "demo-event-token",
        "name": "Event Token",
        "description": "Synthetic limited-stack event item.",
        "is_stackable": True,
        "max_stack": 99,
    },
    {
        "code": "demo-phoenix-feather",
        "name": "Phoenix Feather",
        "description": "Synthetic non-stackable revival item.",
        "is_stackable": False,
        "max_stack": 1,
    },
)
DEMO_CATALOG_CURRENCIES = (
    {"code": "demo-gold", "name": "Demo Gold", "description": "Synthetic soft currency."},
    {
        "code": "demo-crystal",
        "name": "Demo Crystal",
        "description": "Synthetic premium currency.",
    },
)
DEMO_DATASET_KEY = "public-demo"
DEMO_DATASET_SEED = 20261216
DEMO_PLAYER_COUNT = 60


def is_demo_login_environment() -> bool:
    """Return whether one-click login may run in this configured environment."""
    if settings.app_env.casefold() != "demo" or not settings.demo_mode:
        return False
    try:
        database_url = make_url(settings.database_url)
    except (ArgumentError, TypeError, ValueError):
        return False
    return (
        database_url.get_backend_name() == "postgresql"
        and database_url.database == "game_demo"
    )


def require_demo_environment() -> None:
    if settings.app_env.casefold() != "demo" or not settings.demo_mode:
        raise ValueError("This command is only permitted in the dedicated DEMO_MODE environment.")
    try:
        database_url = make_url(settings.database_url)
    except (ArgumentError, TypeError, ValueError) as exc:
        raise ValueError("The Demo database URL is invalid.") from exc
    if database_url.get_backend_name() != "postgresql" or database_url.database != "game_demo":
        raise ValueError("Demo data operations require the dedicated 'game_demo' database.")
    ensure_nonproduction_enabled(
        settings.app_env, settings.synthetic_data_enabled, settings.demo_mode
    )


def seed_demo_catalog(db: Session) -> None:
    """Create stable synthetic catalog entries without replacing existing IDs."""
    for values in DEMO_CATALOG_ITEMS:
        item = db.scalar(select(ItemDefinition).where(ItemDefinition.code == values["code"]))
        if item is None:
            item = ItemDefinition(**values)
            db.add(item)
        else:
            for field, value in values.items():
                setattr(item, field, value)
        item.is_active = True
        item.is_demo_seed = True

    for values in DEMO_CATALOG_CURRENCIES:
        currency = db.scalar(
            select(CurrencyDefinition).where(CurrencyDefinition.code == values["code"])
        )
        if currency is None:
            currency = CurrencyDefinition(**values)
            db.add(currency)
        else:
            for field, value in values.items():
                setattr(currency, field, value)
        currency.is_active = True
        currency.is_demo_seed = True
    db.flush()


def mark_protected_demo_admins(db: Session) -> None:
    """Mark configured demo accounts and system-role holders as seed data."""
    protected_usernames = {
        username
        for username in (settings.demo_showcase_username, settings.demo_viewer_username)
        if username
    }
    admins = list(db.scalars(select(AdminUser)).all())
    for admin in admins:
        role_names = {role.name for role in admin.roles if role.is_system}
        if admin.username in protected_usernames or role_names.intersection(
            {"Super Admin", DEMO_ROLE_NAME, SHOWCASE_ROLE_NAME, VIEWER_ROLE_NAME}
        ):
            admin.is_demo_seed = True
    db.flush()


def seed_demo_environment(db: Session) -> None:
    require_demo_environment()
    seed_demo_role(db)
    seed_showcase_role(db)
    seed_viewer_role(db)
    seed_demo_catalog(db)
    mark_protected_demo_admins(db)


def delete_visitor_created_data(db: Session) -> None:
    """Delete visitor-created rows while preserving protected demo seed data."""
    db.execute(delete(Player).where(Player.is_demo_seed.is_(False)))
    db.execute(delete(Document).where(Document.is_demo_seed.is_(False)))
    db.execute(delete(ItemDefinition).where(ItemDefinition.is_demo_seed.is_(False)))
    db.execute(
        delete(CurrencyDefinition).where(CurrencyDefinition.is_demo_seed.is_(False))
    )
    db.execute(delete(AdminUser).where(AdminUser.is_demo_seed.is_(False)))
    db.execute(delete(Role).where(Role.is_system.is_(False)))
    db.flush()


def reset_demo_data(db: Session) -> None:
    """Replace all synthetic player activity and audit history in the dedicated demo DB."""
    require_demo_environment()
    seed_demo_environment(db)

    # This command is guarded by APP_ENV=demo and DEMO_MODE=true and must only be run
    # against compose.demo.yaml's separate database volume.
    # TRUNCATE is deliberately confined to this confirmed, dedicated demo database. It clears
    # append-only ledgers without disabling or removing their PostgreSQL mutation triggers.
    db.execute(
        text(
            "TRUNCATE TABLE inventory_transactions, currency_transactions, player_inventory, "
            "player_currencies, players, audit_logs CASCADE"
        )
    )

    delete_visitor_created_data(db)
    seed_demo_environment(db)

    generate_dataset(
        db,
        players_count=DEMO_PLAYER_COUNT,
        seed=DEMO_DATASET_SEED,
        dataset_key=DEMO_DATASET_KEY,
        as_of=datetime.now(timezone.utc),
    )
