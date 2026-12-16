"""Permit review and manifest evidence for routine weekly identity admission."""
from alembic import op

revision = '0006_player_routine_review'
down_revision = '0005_team_punts'
branch_labels = None
depends_on = None

HISTORICAL = """
    (source_type = 'registry' AND review_sha256 IS NULL
        AND manifest_sha256 IS NULL AND approval_sha256 IS NULL)
    OR
    (review_sha256 IS NOT NULL AND review_sha256 ~ '^[0-9a-f]{64}$'
        AND manifest_sha256 IS NOT NULL AND manifest_sha256 ~ '^[0-9a-f]{64}$'
        AND approval_sha256 IS NOT NULL AND approval_sha256 ~ '^[0-9a-f]{64}$')
"""
ROUTINE = """
    OR
    (source_type = 'weekly' AND approval_sha256 IS NULL
        AND review_sha256 IS NOT NULL AND review_sha256 ~ '^[0-9a-f]{64}$'
        AND manifest_sha256 IS NOT NULL AND manifest_sha256 ~ '^[0-9a-f]{64}$')
"""


def replace_constraint(expression):
    op.execute(f"""
        ALTER TABLE public.player_identifiers
            DROP CONSTRAINT ck_player_identifiers_admission_evidence,
            ADD CONSTRAINT ck_player_identifiers_admission_evidence CHECK ({expression})
    """)


def upgrade():
    replace_constraint(HISTORICAL + ROUTINE)


def downgrade():
    replace_constraint(HISTORICAL)
