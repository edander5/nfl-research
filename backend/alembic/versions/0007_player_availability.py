"""Store the latest nflverse depth chart, weekly roster and injury snapshot."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = '0007_player_availability'
down_revision = '0006_player_routine_review'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'availability_snapshots',
        sa.Column('season', sa.Integer, primary_key=True),
        sa.Column('depth_observed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('depth_artifact_id', sa.Uuid, sa.ForeignKey('source_artifacts.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('roster_artifact_id', sa.Uuid, sa.ForeignKey('source_artifacts.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('injury_artifact_id', sa.Uuid, sa.ForeignKey('source_artifacts.id', ondelete='RESTRICT'), nullable=False),
    )
    op.create_table(
        'team_availability',
        sa.Column('season', sa.Integer, sa.ForeignKey('availability_snapshots.season', ondelete='RESTRICT'), primary_key=True),
        sa.Column('team_id', sa.Uuid, sa.ForeignKey('teams.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('depth', JSONB, nullable=False),
        sa.Column('roster', JSONB, nullable=False),
        sa.Column('injuries', JSONB, nullable=False),
    )
    op.execute('REVOKE ALL ON public.availability_snapshots, public.team_availability FROM PUBLIC')
    op.execute('GRANT SELECT ON public.availability_snapshots, public.team_availability TO nfl_api')
    op.execute('GRANT SELECT, INSERT, UPDATE ON public.availability_snapshots, public.team_availability TO nfl_ingest')


def downgrade():
    op.drop_table('team_availability')
    op.drop_table('availability_snapshots')
