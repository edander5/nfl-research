"""Store source punt attempts alongside immutable team-stat revisions."""
from alembic import op
import sqlalchemy as sa

revision = '0005_team_punts'
down_revision = '0004_player_identity_sources'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'team_game_punt_revisions',
        sa.Column('pair_id', sa.Uuid(), primary_key=True),
        sa.Column('team_id', sa.Uuid(), primary_key=True),
        sa.Column('punt_attempts', sa.Integer(), nullable=False),
        sa.CheckConstraint('punt_attempts >= 0', name=op.f('ck_team_game_punt_revisions_nonnegative_attempts')),
        sa.ForeignKeyConstraint(
            ['pair_id', 'team_id'], ['team_game_stat_revisions.pair_id', 'team_game_stat_revisions.team_id'],
            name='fk_team_game_punt_revisions_stat_revision', ondelete='RESTRICT',
        ),
    )
    op.execute("""
        CREATE TRIGGER team_game_punt_revisions_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON public.team_game_punt_revisions
        FOR EACH STATEMENT EXECUTE FUNCTION public.team_stats_append_only()
    """)
    op.execute('REVOKE ALL ON public.team_game_punt_revisions FROM PUBLIC, nfl_api, nfl_ingest')
    op.execute('GRANT SELECT, INSERT ON public.team_game_punt_revisions TO nfl_ingest')


def downgrade():
    op.execute('LOCK TABLE public.team_game_punt_revisions IN ACCESS EXCLUSIVE MODE')
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM public.team_game_punt_revisions) THEN
                RAISE EXCEPTION 'Downgrade would discard retained team punt counts';
            END IF;
        END $$;
    """)
    op.drop_table('team_game_punt_revisions')
