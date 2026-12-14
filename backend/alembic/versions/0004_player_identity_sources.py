"""Add explicit source types and approval evidence to player identifiers."""
from alembic import op

revision = '0004_player_identity_sources'
down_revision = '0003_player_stats'
branch_labels = None
depends_on = None


EVIDENCE_CHECK = """
    (source_type = 'registry' AND review_sha256 IS NULL
        AND manifest_sha256 IS NULL AND approval_sha256 IS NULL)
    OR
    (review_sha256 IS NOT NULL AND review_sha256 ~ '^[0-9a-f]{64}$'
        AND manifest_sha256 IS NOT NULL AND manifest_sha256 ~ '^[0-9a-f]{64}$'
        AND approval_sha256 IS NOT NULL AND approval_sha256 ~ '^[0-9a-f]{64}$')
"""


def upgrade():
    op.execute(f"""
        ALTER TABLE public.player_identifiers
            ADD COLUMN source_type text NOT NULL DEFAULT 'registry',
            ADD COLUMN review_sha256 text,
            ADD COLUMN manifest_sha256 text,
            ADD COLUMN approval_sha256 text,
            ADD CONSTRAINT ck_player_identifiers_source_type CHECK (source_type IN ('registry', 'weekly')),
            ADD CONSTRAINT ck_player_identifiers_admission_evidence CHECK ({EVIDENCE_CHECK}),
            ADD CONSTRAINT ck_player_identifiers_weekly_gsis CHECK (
                source_type <> 'weekly' OR (namespace = 'gsis' AND external_id ~ '^00-[0-9]{{7}}$')
            );
        CREATE OR REPLACE FUNCTION public.player_stats_check_identifier() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            IF NOT public.player_stats_check_artifact(NEW.source_artifact_id, NEW.source_type) THEN
                RAISE EXCEPTION 'Unsupported player identifier provenance' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$;
    """)


def downgrade():
    op.execute("""
        LOCK TABLE public.player_identifiers IN ACCESS EXCLUSIVE MODE;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM public.player_identifiers
                       WHERE source_type <> 'registry' OR review_sha256 IS NOT NULL) THEN
                RAISE EXCEPTION 'Downgrade would discard player admission provenance';
            END IF;
        END $$;
        CREATE OR REPLACE FUNCTION public.player_stats_check_identifier() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            IF NOT public.player_stats_check_artifact(NEW.source_artifact_id, 'registry') THEN
                RAISE EXCEPTION 'Unsupported player identifier provenance' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$;
        ALTER TABLE public.player_identifiers
            DROP CONSTRAINT ck_player_identifiers_weekly_gsis,
            DROP CONSTRAINT ck_player_identifiers_admission_evidence,
            DROP CONSTRAINT ck_player_identifiers_source_type,
            DROP COLUMN approval_sha256,
            DROP COLUMN manifest_sha256,
            DROP COLUMN review_sha256,
            DROP COLUMN source_type;
    """)
