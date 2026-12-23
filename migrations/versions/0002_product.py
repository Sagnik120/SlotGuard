"""product layer: users + auth, richer spaces with booking rules, notes, runtime config, audit log

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

KINDS = "'room','desk','gpu','lab_bench','exam_seat','studio','equipment'"


def upgrade() -> None:
    # ---- spaces: more kinds + the policy columns the booking rules read ---------------
    op.execute("ALTER TABLE resources DROP CONSTRAINT IF EXISTS resources_kind_check")
    op.execute(f"ALTER TABLE resources ADD CONSTRAINT resources_kind_check CHECK (kind IN ({KINDS}))")
    op.execute(
        """
        ALTER TABLE resources
          ADD COLUMN description  text    NOT NULL DEFAULT '',
          ADD COLUMN location     text    NOT NULL DEFAULT '',
          ADD COLUMN features     text[]  NOT NULL DEFAULT '{}',
          ADD COLUMN open_minute  int     CHECK (open_minute BETWEEN 0 AND 1439),     -- NULL = open 24h
          ADD COLUMN close_minute int     CHECK (close_minute BETWEEN 1 AND 1440),
          ADD COLUMN max_minutes  int     CHECK (max_minutes > 0),                    -- NULL = no cap (7-day domain cap still applies)
          ADD COLUMN slot_minutes int     NOT NULL DEFAULT 30 CHECK (slot_minutes IN (15, 30, 60)),
          ADD COLUMN is_active    boolean NOT NULL DEFAULT true,
          ADD COLUMN internal     boolean NOT NULL DEFAULT false,                     -- lab / benchmark rows, hidden from the catalog
          ADD CONSTRAINT resources_hours_ordered CHECK (open_minute IS NULL OR close_minute IS NULL OR open_minute < close_minute)
        """
    )
    # Rows created by the 0001-era benchmark seeders are lab/bench fixtures, not bookable spaces.
    op.execute("UPDATE resources SET internal = true WHERE name ~ '^(seed|bench|k6|lab|race)-'")
    op.execute("CREATE INDEX resources_catalog ON resources (kind, id) WHERE is_active AND NOT internal")

    # ---- users: email/password accounts, two roles -----------------------------------
    # bookings.user_id deliberately has no FK: benchmark and race-lab traffic books as
    # synthetic users that never sign up, and the hot INSERT path stays FK-check free.
    op.execute(
        """
        CREATE TABLE users (
          id            bigserial PRIMARY KEY,
          email         text NOT NULL CHECK (position('@' IN email) > 1),
          name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
          password_hash text NOT NULL,
          role          text NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'admin')),
          is_demo       boolean NOT NULL DEFAULT false,
          created_at    timestamptz NOT NULL DEFAULT now(),
          last_login_at timestamptz
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX users_email_lower ON users (lower(email))")

    # ---- human-facing booking details, kept off the hot booking row ------------------
    op.execute(
        """
        CREATE TABLE booking_notes (
          booking_id bigint PRIMARY KEY REFERENCES bookings(id) ON DELETE CASCADE,
          title      text NOT NULL CHECK (length(title) BETWEEN 1 AND 120)
        )
        """
    )

    # ---- runtime switches an admin can flip without a deploy ------------------------
    op.execute(
        """
        CREATE TABLE runtime_config (
          key        text PRIMARY KEY,
          value      jsonb NOT NULL,
          updated_at timestamptz NOT NULL DEFAULT now(),
          updated_by bigint
        )
        """
    )

    # ---- append-only audit trail of admin actions ----------------------------------
    op.execute(
        """
        CREATE TABLE audit_log (
          id         bigserial PRIMARY KEY,
          actor_id   bigint,
          action     text NOT NULL,
          target     text,
          details    jsonb NOT NULL DEFAULT '{}',
          created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX audit_log_recent ON audit_log (created_at DESC)")

    # ---- read paths the product added --------------------------------------------------
    op.execute("CREATE INDEX outbox_aggregate ON outbox (aggregate_id)")  # per-user notification inbox
    op.execute("CREATE INDEX bookings_start_live ON bookings (lower(during)) WHERE status = 'confirmed'")  # analytics by day


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS bookings_start_live")
    op.execute("DROP INDEX IF EXISTS outbox_aggregate")
    for t in ("audit_log", "runtime_config", "booking_notes", "users"):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("DROP INDEX IF EXISTS resources_catalog")
    op.execute(
        "ALTER TABLE resources DROP COLUMN description, DROP COLUMN location, DROP COLUMN features, DROP COLUMN open_minute, "
        "DROP COLUMN close_minute, DROP COLUMN max_minutes, DROP COLUMN slot_minutes, DROP COLUMN is_active, DROP COLUMN internal"
    )
    op.execute("ALTER TABLE resources DROP CONSTRAINT IF EXISTS resources_kind_check")
    op.execute("ALTER TABLE resources ADD CONSTRAINT resources_kind_check CHECK (kind IN ('gpu','exam_seat','lab_bench'))")
