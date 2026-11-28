"""Remove retired second-factor columns.

Revision ID: 20261031_password_auth
Revises: 6f11baa
"""

import sqlalchemy as sa
from alembic import op

revision = "20261031_password_auth"
down_revision = "6f11baa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("users")}
    for name in ("totp_secret_enc", "totp_enabled"):
        if name in columns:
            op.drop_column("users", name)


def downgrade() -> None:
    op.add_column("users", sa.Column("totp_secret_enc", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("totp_enabled", sa.Boolean(), nullable=True))
