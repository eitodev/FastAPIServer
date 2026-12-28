"""Add demo seed protection flags.

Revision ID: 20261228_10
Revises: 20261215_09
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_10"
down_revision: str | None = "20261215_09"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "documents",
    "admin_users",
    "players",
    "item_definitions",
    "currency_definitions",
)


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "is_demo_seed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    op.execute(
        """
        UPDATE item_definitions
        SET is_demo_seed = true
        WHERE code IN ('demo-healing-potion', 'demo-event-token', 'demo-phoenix-feather')
        """
    )
    op.execute(
        """
        UPDATE currency_definitions
        SET is_demo_seed = true
        WHERE code IN ('demo-gold', 'demo-crystal')
        """
    )
    op.execute(
        """
        UPDATE players
        SET is_demo_seed = true
        WHERE player_code LIKE 'synthetic-public-demo-%'
        """
    )
    op.execute(
        """
        UPDATE admin_users AS admin
        SET is_demo_seed = true
        WHERE EXISTS (
            SELECT 1
            FROM admin_user_roles AS assignment
            JOIN roles AS role ON role.id = assignment.role_id
            WHERE assignment.admin_user_id = admin.id
              AND role.is_system = true
              AND role.name IN ('Super Admin', 'Demo Operator', 'Demo Showcase', 'Viewer')
        )
        """
    )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_column(table, "is_demo_seed")
