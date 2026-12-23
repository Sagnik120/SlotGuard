"""initial schema: resources, guarded/lab/temporal bookings, outbox, notifications, seat pools

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

BOOKING_COLUMNS = """
  id           bigserial PRIMARY KEY,
  resource_id  bigint      NOT NULL REFERENCES resources(id),
  user_id      bigint      NOT NULL,
  during       tstzrange   NOT NULL CHECK (NOT isempty(during) AND NOT lower_inf(during) AND NOT upper_inf(during)),
  status       text        NOT NULL DEFAULT 'confirmed'
                           CHECK (status IN ('held','confirmed','cancelled','expired')),
  idem_key     text        NOT NULL CHECK (length(idem_key) BETWEEN 1 AND 128),
  request_hash text        NOT NULL,
  expires_at   timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  CHECK (status <> 'held' OR expires_at IS NOT NULL)
"""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    # Optional diagnostics; some managed providers refuse it, which must not block the migration.
    op.execute(
        "DO $$ BEGIN CREATE EXTENSION IF NOT EXISTS pg_stat_statements; "
        "EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'pg_stat_statements unavailable: %', SQLERRM; END $$"
    )

    op.execute(
        """
        CREATE TABLE resources (
          id         bigserial PRIMARY KEY,
          kind       text NOT NULL CHECK (kind IN ('gpu','exam_seat','lab_bench')),
          name       text NOT NULL,
          capacity   int  NOT NULL DEFAULT 1 CHECK (capacity >= 1),
          version    bigint NOT NULL DEFAULT 0,        -- optimistic CAS token
          created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    # ---- production table: the database itself enforces the invariant --------------
    op.execute(
        f"""
        CREATE TABLE bookings (
          {BOOKING_COLUMNS},
          CONSTRAINT bookings_user_idem_key UNIQUE (user_id, idem_key),
          CONSTRAINT no_overlap EXCLUDE USING gist (resource_id WITH =, during WITH &&)
              WHERE (status IN ('held','confirmed'))   -- cancelled / expired rows free the slot
        )
        """
    )
    op.execute("CREATE INDEX bookings_user_recent ON bookings (user_id, created_at DESC)")
    op.execute("CREATE INDEX bookings_held_expiry ON bookings (expires_at) WHERE status = 'held'")

    # ---- lab table: same shape, NO exclusion constraint ------------------------------
    # naive / pessimistic / optimistic / serializable write here so each strategy's own
    # correctness is measured in isolation (the constraint would otherwise mask bugs).
    op.execute(
        f"""
        CREATE TABLE bookings_lab (
          {BOOKING_COLUMNS},
          CONSTRAINT bookings_lab_user_idem_key UNIQUE (user_id, idem_key)
        )
        """
    )
    # a plain (non-unique) GiST index so overlap checks are equally fast in the lab
    op.execute("CREATE INDEX bookings_lab_overlap ON bookings_lab USING gist (resource_id, during)")

    # ---- PG18 temporal primary key (compared variant) ---------------------------------
    op.execute(
        """
        DO $$
        BEGIN
          IF current_setting('server_version_num')::int >= 180000 THEN
            EXECUTE $ddl$
              CREATE TABLE bookings_temporal (
                id           bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
                resource_id  bigint      NOT NULL REFERENCES resources(id),
                user_id      bigint      NOT NULL,
                during       tstzrange   NOT NULL,
                status       text        NOT NULL DEFAULT 'confirmed' CHECK (status = 'confirmed'),
                idem_key     text        NOT NULL,
                request_hash text        NOT NULL,
                created_at   timestamptz NOT NULL DEFAULT now(),
                CONSTRAINT bookings_temporal_pk PRIMARY KEY (resource_id, during WITHOUT OVERLAPS),
                CONSTRAINT bookings_temporal_user_idem_key UNIQUE (user_id, idem_key)
              )
            $ddl$;
          END IF;
        END $$;
        """
    )

    # ---- transactional outbox + idempotent consumer -----------------------------------
    op.execute(
        """
        CREATE TABLE outbox (
          id           bigserial PRIMARY KEY,
          topic        text        NOT NULL,
          aggregate_id bigint      NOT NULL,
          payload      jsonb       NOT NULL,
          created_at   timestamptz NOT NULL DEFAULT now(),
          published_at timestamptz,
          attempts     int         NOT NULL DEFAULT 0,
          next_attempt_at timestamptz NOT NULL DEFAULT now(),   -- exponential backoff between relay attempts
          last_error   text,
          dead_at      timestamptz             -- dead-letter: parked after max attempts
        )
        """
    )
    op.execute("CREATE INDEX outbox_unpublished ON outbox (next_attempt_at, id) WHERE published_at IS NULL AND dead_at IS NULL")
    op.execute(
        """
        CREATE TABLE notifications (
          booking_id  bigint PRIMARY KEY,          -- dedupe key: at-least-once in, effectively-once out
          outbox_id   bigint NOT NULL,
          channel     text   NOT NULL DEFAULT 'email',
          sent_at     timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    # ---- capacity > 1 alternative: anonymous counter --------------------------------
    op.execute(
        """
        CREATE TABLE seat_pools (
          id        bigserial PRIMARY KEY,
          name      text NOT NULL,
          capacity  int  NOT NULL CHECK (capacity >= 1),
          booked    int  NOT NULL DEFAULT 0,
          CONSTRAINT seat_pools_not_oversold CHECK (booked BETWEEN 0 AND capacity)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE seat_claims (
          pool_id    bigint NOT NULL REFERENCES seat_pools(id),
          user_id    bigint NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (pool_id, user_id)
        )
        """
    )


def downgrade() -> None:
    for t in ("seat_claims", "seat_pools", "notifications", "outbox", "bookings_temporal", "bookings_lab", "bookings", "resources"):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
