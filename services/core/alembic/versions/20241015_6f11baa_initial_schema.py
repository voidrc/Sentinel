"""initial schema

Revision ID: 6f11baa
Revises:
Create Date: 2024-10-15 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from sentinel.storage.database import Base

# revision identifiers, used by Alembic.
revision: str = "6f11baa"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(conn)

    # audit_log: append-only, prevent update/delete
    conn.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION audit_log_no_mutation() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'audit_log is append-only';
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER audit_log_no_update
                BEFORE UPDATE OR DELETE ON audit_log
                FOR EACH ROW EXECUTE FUNCTION audit_log_no_mutation();
            """
        )
    )
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER audit_log_no_truncate
                BEFORE TRUNCATE ON audit_log
                FOR EACH STATEMENT EXECUTE FUNCTION audit_log_no_mutation();
            """
        )
    )

    # settings_history: append-only
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER settings_history_no_update
                BEFORE UPDATE OR DELETE ON settings_history
                FOR EACH ROW EXECUTE FUNCTION audit_log_no_mutation();
            """
        )
    )
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER settings_history_no_truncate
                BEFORE TRUNCATE ON settings_history
                FOR EACH STATEMENT EXECUTE FUNCTION audit_log_no_mutation();
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DROP TRIGGER IF EXISTS settings_history_no_truncate ON settings_history"))
    conn.execute(sa.text("DROP TRIGGER IF EXISTS settings_history_no_update ON settings_history"))
    conn.execute(sa.text("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log"))
    conn.execute(sa.text("DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log"))
    conn.execute(sa.text("DROP FUNCTION IF EXISTS audit_log_no_mutation"))
    Base.metadata.drop_all(conn)
