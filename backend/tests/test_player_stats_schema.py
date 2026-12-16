"""Synthetic PostgreSQL checks for the inactive player foundation."""
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.db.roles import PLAYER_STATS, SCHEDULE, STATS, installed_api_stats_columns
from app.models import (
    Game, Player, PlayerGameStatRevision, PlayerGameStatsAccepted,
    PlayerGameStatSelectionEvent, PlayerIdentifier, PlayerStatsBatch, SourceArtifact, Team, TeamAlias,
    TeamGameStatRevision, TeamStatsAccepted, TeamStatsBatch, TeamStatsPair,
)
from app.models.player_stats import DEFINITION, METRICS
from offline.player_identities import export

HASH = "a" * 64
PLAYER_ID = "00-0000001"


def insert(session, model, **values):
    session.execute(model.__table__.insert().values(**values))


def reject(session, state, operation):
    with pytest.raises(DBAPIError) as error, session.begin_nested():
        operation()
    assert error.value.orig.sqlstate == state


def artifact(session, kind, **changes):
    artifact_id = uuid4()
    values = dict(id=artifact_id, provider="nflverse", sha256=HASH, byte_size=100,
                  artifact_path=f"player-artifact://{kind}/{HASH}")
    insert(session, SourceArtifact, **(values | changes))
    return artifact_id


def batch(session, kind="IMPORT", **evidence):
    batch_id = uuid4()
    insert(session, PlayerStatsBatch, id=batch_id, kind=kind, candidate_sha256=HASH,
           baseline_sha256=HASH, review_token=HASH, evidence=evidence)
    return batch_id


@pytest.fixture
def player_data(db_session, synthetic_game):
    session = db_session
    schedule = artifact(session, "schedule")
    game = synthetic_game(provider="nflverse", source_game_id="game-one", source_artifact_id=schedule)
    later = synthetic_game(provider="nflverse", source_game_id="game-two", source_artifact_id=schedule, week=2)
    session.add_all([game, later])
    session.flush()
    for code, team_id in (("AAA", game.home_team_id), ("BBB", game.away_team_id)):
        insert(session, TeamAlias, provider="nflverse", source_team_code=code, team_id=team_id)

    registry = artifact(session, "registry")
    weekly = artifact(session, "weekly")
    player, other = uuid4(), uuid4()
    for key, uuid in ((PLAYER_ID, player), ("00-0000002", other)):
        insert(session, Player, id=uuid, display_name="Synthetic Same Name")
        insert(session, PlayerIdentifier, namespace="gsis", external_id=key, player_id=uuid,
               source_artifact_id=registry, source_line=2, source_record_sha256=HASH)
    return game, later, player, other, registry, weekly


def revision(session, game, player, weekly, batch_id, *, away=False, **changes):
    revision_id = uuid4()
    raw = dict(game_id=game.source_game_id, player_id=PLAYER_ID, season=str(game.season),
               season_type=game.season_type, week=str(game.week),
               team="BBB" if away else "AAA", opponent_team="AAA" if away else "BBB")
    values = dict(id=revision_id, game_id=game.id, player_id=player,
                  team_id=game.away_team_id if away else game.home_team_id,
                  batch_id=batch_id, source_artifact_id=weekly, identity_namespace="gsis",
                  source_player_id=PLAYER_ID, source_line=2, source_record_sha256=HASH,
                  content_sha256=HASH, definition_version=DEFINITION, raw_source_record=raw)
    insert(session, PlayerGameStatRevision, **(dict.fromkeys(METRICS, 0) | values | changes))
    return revision_id


def choose(session, game, player, batch_id, revision_id, generation):
    key = dict(player_id=player, game_id=game.id)
    values = dict(batch_id=batch_id, revision_id=revision_id, generation=generation)
    table = PlayerGameStatsAccepted.__table__
    if generation == 1:
        insert(session, PlayerGameStatsAccepted, **key, **values)
    else:
        session.execute(table.update().where(table.c.player_id == player, table.c.game_id == game.id).values(**values))


def test_identity_and_revision_constraints(db_session, player_data):
    session = db_session
    game, later, player, other, registry, weekly = player_data

    def map_id(key, player_id, source=registry):
        insert(session, PlayerIdentifier, namespace="gsis", external_id=key, player_id=player_id,
               source_artifact_id=source, source_line=2, source_record_sha256=HASH)

    reject(session, "23505", lambda: map_id(PLAYER_ID, other))
    reject(session, "23503", lambda: map_id("missing-player", uuid4()))
    reject(session, "23514", lambda: map_id("wrong-artifact-kind", player, weekly))
    private_path = artifact(session, "registry", artifact_path="/private/registry.csv")
    private_note = artifact(session, "registry", provenance_notes="private receipt")
    reject(session, "23514", lambda: map_id("private-path", player, private_path))
    reject(session, "23514", lambda: map_id("private-note", player, private_note))

    def weekly_mapping(source, **changes):
        values = dict(namespace="gsis", external_id="00-0000003", player_id=other,
                      source_artifact_id=source, source_line=2, source_record_sha256=HASH,
                      source_type="weekly", review_sha256=HASH, manifest_sha256=HASH,
                      approval_sha256=HASH)
        insert(session, PlayerIdentifier, **(values | changes))

    reject(session, "23514", lambda: weekly_mapping(registry))
    reject(session, "23514", lambda: weekly_mapping(weekly, review_sha256=None))
    reject(session, "23514", lambda: weekly_mapping(weekly, approval_sha256="bad"))
    reject(session, "23514", lambda: weekly_mapping(weekly, namespace="pfr"))
    reject(session, "23514", lambda: weekly_mapping(weekly, source_type="other"))
    reject(session, "23505", lambda: weekly_mapping(weekly, external_id=PLAYER_ID))
    weekly_mapping(weekly)
    reject(session, "23514", lambda: session.execute(text(
        "UPDATE player_identifiers SET source_type='registry' WHERE external_id='00-0000003'")))

    import_batch = batch(session)
    reject(session, "23503", lambda: revision(session, game, other, weekly, import_batch))
    reject(session, "23514", lambda: revision(session, game, player, weekly, import_batch, attempts=-1))
    reject(session, "23514", lambda: revision(session, game, player, weekly, import_batch, receptions=1))
    reject(session, "23514", lambda: revision(session, game, player, weekly, import_batch, team_id=game.away_team_id))
    reject(session, "23514", lambda: revision(session, game, player, registry, import_batch))
    original = revision(session, game, player, weekly, import_batch, rushing_yards=-1)
    reject(session, "23505", lambda: revision(session, game, player, weekly, import_batch))
    reject(session, "23503", lambda: revision(session, later, player, weekly, import_batch, previous_revision_id=original))
    moved = revision(session, later, player, weekly, import_batch, away=True)
    choose(session, game, player, import_batch, original, 1)
    choose(session, later, player, import_batch, moved, 1)
    log = session.execute(
        select(PlayerGameStatRevision.team_id, PlayerGameStatRevision.rushing_yards)
        .join(PlayerGameStatsAccepted, PlayerGameStatsAccepted.revision_id == PlayerGameStatRevision.id)
        .join(Game, Game.id == PlayerGameStatsAccepted.game_id)
        .where(PlayerGameStatsAccepted.player_id == player).order_by(Game.week)
    ).all()
    assert log == [(game.home_team_id, -1), (later.away_team_id, 0)]


def test_selection_correction_rollback_retraction_and_reacceptance(db_session, player_data):
    session = db_session
    game, later, player, other, _, weekly = player_data
    session.execute(text("SET LOCAL ROLE nfl_owner"))
    first_batch = batch(session)
    first = revision(session, game, player, weekly, first_batch, receiving_yards=38)
    reject(session, "23514", lambda: choose(session, later, player, first_batch, first, 1))
    reject(session, "23514", lambda: choose(session, game, other, first_batch, first, 1))

    partial_batch = batch(session)
    partial = revision(session, game, player, weekly, partial_batch, targets=None)
    assert session.get(PlayerGameStatRevision, partial).targets is None
    reject(session, "23514", lambda: choose(session, game, player, partial_batch, partial, 1))

    choose(session, game, player, first_batch, first, 1)
    reject(session, "23514", lambda: batch(session, "RETRACT", reason=""))
    retract = batch(session, "RETRACT", reason="Synthetic initial fact was incorrectly admitted",
                    player_id=str(player), game_id=str(game.id), revision_id=str(first), generation=1)
    wrong_target = batch(session, "RETRACT", reason="Synthetic stale review",
                         player_id=str(player), game_id=str(game.id), revision_id=str(partial), generation=1)
    reject(session, "23514", lambda: choose(session, game, player, wrong_target, None, 2))
    reject(session, "23514", lambda: choose(session, game, player, retract, None, 3))
    reject(session, "23514", lambda: choose(session, game, player, first_batch, None, 2))
    # Exercise the authorization check even with a temporary simulated future DML grant.
    session.execute(text("GRANT SELECT ON player_game_stats_accepted, player_game_stat_selection_events, "
                         "player_stats_batches TO nfl_ingest"))
    session.execute(text("GRANT UPDATE (batch_id, revision_id, generation) ON player_game_stats_accepted TO nfl_ingest"))
    session.execute(text("SET LOCAL ROLE nfl_ingest"))
    reject(session, "23514", lambda: choose(session, game, player, retract, None, 2))
    session.execute(text("SET LOCAL ROLE nfl_owner"))
    choose(session, game, player, retract, None, 2)
    assert session.get(PlayerGameStatsAccepted, (player, game.id)).revision_id is None

    restart_batch = batch(session)
    restart = revision(session, game, player, weekly, restart_batch, receiving_yards=38)
    choose(session, game, player, restart_batch, restart, 3)
    correction_batch = batch(session)
    correction = revision(session, game, player, weekly, correction_batch,
                          previous_revision_id=restart, receiving_yards=41)
    choose(session, game, player, correction_batch, correction, 4)
    rollback = batch(session, "ROLLBACK")
    reject(session, "23514", lambda: choose(session, game, player, rollback, partial, 5))
    reject(session, "23514", lambda: choose(session, game, player, rollback, first, 5))
    choose(session, game, player, rollback, restart, 5)

    events = session.scalars(select(PlayerGameStatSelectionEvent)
                             .where(PlayerGameStatSelectionEvent.player_id == player,
                                    PlayerGameStatSelectionEvent.game_id == game.id)
                             .order_by(PlayerGameStatSelectionEvent.generation))
    assert [(e.generation, e.kind, e.before_revision_id, e.after_revision_id) for e in events] == [
        (1, "INSERT", None, first), (2, "RETRACT", first, None), (3, "INSERT", None, restart),
        (4, "REPLACE", restart, correction), (5, "REPLACE", correction, restart),
    ]
    event = session.get(PlayerGameStatSelectionEvent, (player, game.id, 2))
    assert event.batch_id == retract
    assert event.actor == session.scalar(text("SELECT session_user"))
    assert session.get(PlayerGameStatRevision, first).receiving_yards == 38
    assert session.get(PlayerGameStatRevision, correction).receiving_yards == 41

    for statement in (
        "UPDATE player_game_stat_revisions SET receiving_yards=99",
        "DELETE FROM player_game_stat_revisions",
        "DELETE FROM player_game_stat_selection_events",
        "DELETE FROM player_game_stats_accepted",
        "UPDATE player_identifiers SET external_id='another-id'",
        "UPDATE player_stats_batches SET kind='ROLLBACK'",
    ):
        reject(session, "23514", lambda: session.execute(text(statement)))


@pytest.mark.parametrize("role", ["nfl_api", "nfl_ingest"])
def test_runtime_permissions(db_session, player_data, role):
    session = db_session
    _, _, _, _, _, weekly = player_data
    session.execute(text(f"SET LOCAL ROLE {role}"))
    for table in PLAYER_STATS:
        reject(session, "42501", lambda: session.execute(text(f"SELECT * FROM {table}")))
        reject(session, "42501", lambda: session.execute(text(f"INSERT INTO {table} DEFAULT VALUES")))
        reject(session, "42501", lambda: session.execute(text(f"DELETE FROM {table}")))
        reject(session, "42501", lambda: session.execute(text(f"TRUNCATE {table}")))
    reject(session, "42501", lambda: session.execute(text("UPDATE player_game_stats_accepted SET revision_id=NULL")))
    reject(session, "42501", lambda: session.execute(text("SELECT player_stats_check_artifact(NULL, 'weekly')")))
    locator, notes = session.execute(text(
        "SELECT artifact_path, provenance_notes FROM source_artifacts WHERE id=:id"
    ), {"id": weekly}).one()
    assert (locator, notes) == (f"player-artifact://weekly/{HASH}", None)
    assert session.scalar(text("SELECT count(*) FROM games")) >= 2
    session.execute(text("SELECT pair_id FROM team_stats_accepted LIMIT 1"))
    if role == "nfl_api":
        reject(session, "42501", lambda: session.execute(text("UPDATE games SET status=status")))


def test_additive_upgrade_catalog(pg_engine):
    with pg_engine.connect() as connection:
        catalog = inspect(connection)
        assert set(PLAYER_STATS) <= set(catalog.get_table_names())
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) in ("0005_team_punts", "0006_player_routine_review")
        assert catalog.get_pk_constraint("player_game_stats_accepted")["constrained_columns"] == ["player_id", "game_id"]
        assert any(index["column_names"] == ["game_id", "player_id"] for index in
                   catalog.get_indexes("player_game_stats_accepted"))
        assert catalog.has_table("team_stats_accepted")


def test_pointer_writes_serialize_with_schedule(pg_engine):
    with pg_engine.connect() as schedule, pg_engine.connect() as player:
        schedule.execute(text("SELECT pg_advisory_xact_lock(202426, 1)"))
        player.execute(text("SET LOCAL ROLE nfl_owner"))
        player.execute(text("SET LOCAL lock_timeout = '100ms'"))
        with pytest.raises(DBAPIError) as error:
            player.execute(text("UPDATE player_game_stats_accepted SET generation=generation+1 WHERE false"))
        assert error.value.orig.sqlstate == "55P03"


def test_upgrade_preserves_existing_schedule_and_accepted_team_stats(pg_engine):
    # The shared fixture guards the cluster and provisions roles. Use a fresh,
    # uniquely named scratch database for the populated 0002 -> 0003 upgrade.
    database = f"nfl_player_upgrade_test_{uuid4().hex}"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        admin.exec_driver_sql(f"CREATE DATABASE {database} OWNER nfl_owner")
        scratch = create_engine(pg_engine.url.set(database=database), hide_parameters=True)
        try:
            with scratch.begin() as connection:
                config.attributes["connection"] = connection
                connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
                command.upgrade(config, "0002_team_stats")
                home, away = uuid4(), uuid4()
                insert(connection, Team, id=home, code="AAA", name="Synthetic Home")
                insert(connection, Team, id=away, code="BBB", name="Synthetic Away")
                insert(connection, TeamAlias, provider="nflverse", source_team_code="AAA", team_id=home)
                insert(connection, TeamAlias, provider="nflverse", source_team_code="BBB", team_id=away)
                source = artifact(connection, "schedule")
                game, pair, batch_id = uuid4(), uuid4(), uuid4()
                insert(connection, Game, id=game, provider="nflverse", source_game_id="synthetic-game",
                       season=2024, season_type="REG", game_type="REG", week=1,
                       home_team_id=home, away_team_id=away, source_home_team="AAA", source_away_team="BBB",
                       source_artifact_id=source, source_record_sha256=HASH,
                       reported_home_score=20, reported_away_score=17)
                insert(connection, TeamStatsBatch, id=batch_id, kind="IMPORT", candidate_sha256=HASH,
                       review_token=HASH, evidence={})
                insert(connection, TeamStatsPair, id=pair, game_id=game, home_team_id=home, away_team_id=away,
                       batch_id=batch_id, source_artifact_id=source,
                       definition_version="net_pass_negative_sacks_v1", content_sha256=HASH)
                for side, team, opponent in (("HOME", home, away), ("AWAY", away, home)):
                    insert(connection, TeamGameStatRevision, pair_id=pair, side=side, team_id=team,
                           opponent_team_id=opponent, game_id=game, gross_passing_yards=10,
                           net_passing_yards=9, original_sack_yards=-1, rushing_yards=0,
                           source_record_sha256=HASH, source_line=2, raw_source_record={})
                insert(connection, TeamStatsAccepted, game_id=game, pair_id=pair, batch_id=batch_id, generation=1)
                corrected_pair, correction_batch = uuid4(), uuid4()
                insert(connection, TeamStatsBatch, id=correction_batch, kind="IMPORT", candidate_sha256=HASH,
                       review_token=HASH, evidence={})
                insert(connection, TeamStatsPair, id=corrected_pair, game_id=game, home_team_id=home, away_team_id=away,
                       batch_id=correction_batch, previous_pair_id=pair, source_artifact_id=source,
                       definition_version="net_pass_negative_sacks_v1", content_sha256=HASH)
                for side, team, opponent in (("HOME", home, away), ("AWAY", away, home)):
                    insert(connection, TeamGameStatRevision, pair_id=corrected_pair, side=side, team_id=team,
                           opponent_team_id=opponent, game_id=game, gross_passing_yards=11,
                           net_passing_yards=10, original_sack_yards=-1, rushing_yards=0,
                           source_record_sha256=HASH, source_line=2, raw_source_record={})
                connection.execute(TeamStatsAccepted.__table__.update().where(
                    TeamStatsAccepted.game_id == game,
                ).values(pair_id=corrected_pair, batch_id=correction_batch, generation=2))
                connection.exec_driver_sql("GRANT SELECT ON teams, team_aliases, games, source_artifacts TO nfl_api")
                for table, columns in installed_api_stats_columns(connection).items():
                    connection.exec_driver_sql(f"GRANT SELECT ({', '.join(columns)}) ON {table} TO nfl_api")
            with scratch.begin() as connection:
                config.attributes["connection"] = connection
                connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
                preserved = SCHEDULE + STATS
                before = {table: connection.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text")).all()
                          for table in preserved}
                command.upgrade(config, "0003_player_stats")
                projection_file = Path(__file__).resolve().parents[1] / "offline/player_read_projections.sql"
                connection.exec_driver_sql(projection_file.read_text())
                for table in preserved:
                    assert connection.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text")).all() == before[table]
                for table in PLAYER_STATS:
                    assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0
                    for role in ("nfl_api", "nfl_ingest"):
                        assert not connection.scalar(text(
                            "SELECT has_any_column_privilege(:role, :table, 'SELECT,INSERT,UPDATE,REFERENCES') "
                            "OR has_table_privilege(:role, :table, 'DELETE,TRUNCATE,TRIGGER')"
                        ), {"role": role, "table": table})
                for view in ("player_identity_export_v1", "player_accepted_export_v1"):
                    assert connection.scalar(text("SELECT has_table_privilege('nfl_api', :view, 'SELECT')"),
                                             {"view": view})
                    assert not connection.scalar(text(
                        "SELECT has_any_column_privilege('nfl_ingest', :view, 'SELECT,INSERT,UPDATE,REFERENCES')"
                    ), {"view": view})
                legacy_id = uuid4()
                insert(connection, Player, id=legacy_id)
                registry = artifact(connection, "registry")
                connection.execute(text("""
                    INSERT INTO player_identifiers
                        (namespace, external_id, player_id, source_artifact_id, source_line, source_record_sha256)
                    VALUES ('gsis', :key, :player, :source, 2, :hash)
                """), {"key": PLAYER_ID, "player": legacy_id, "source": registry, "hash": HASH})
                before_identity = connection.execute(text("SELECT * FROM player_identifiers")).mappings().one()
                weekly = artifact(connection, "weekly")
                legacy_game = connection.execute(select(
                    Game.id, Game.source_game_id, Game.season, Game.season_type, Game.week,
                    Game.home_team_id, Game.away_team_id,
                ).where(Game.id == game)).one()
                legacy_batch = batch(connection)
                legacy_revision = revision(connection, legacy_game, legacy_id, weekly, legacy_batch)
                choose(connection, legacy_game, legacy_id, legacy_batch, legacy_revision, 1)
                preserved = (*preserved, *(table for table in PLAYER_STATS if table != "player_identifiers"))
                before = {table: connection.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text")).all()
                          for table in preserved}
                command.upgrade(config, "0004_player_identity_sources")
                after_identity = dict(connection.execute(text("SELECT * FROM player_identifiers")).mappings().one())
                assert after_identity.pop("source_type") == "registry"
                for field in ("review_sha256", "manifest_sha256", "approval_sha256"):
                    assert after_identity.pop(field) is None
                assert after_identity == before_identity
                for table in preserved:
                    assert connection.execute(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text")).all() == before[table]
                command.upgrade(config, "0005_team_punts")
                historical_player = uuid4()
                insert(connection, Player, id=historical_player)
                insert(connection, PlayerIdentifier, namespace="gsis", external_id="00-0000003",
                       player_id=historical_player, source_artifact_id=weekly, source_line=2,
                       source_record_sha256=HASH, source_type="weekly", review_sha256=HASH,
                       manifest_sha256=HASH, approval_sha256="b" * 64)
                before_upgrade = connection.execute(text(
                    "SELECT * FROM player_identifiers ORDER BY external_id"
                )).all()
                command.upgrade(config, "0006_player_routine_review")
                assert connection.execute(text(
                    "SELECT * FROM player_identifiers ORDER BY external_id"
                )).all() == before_upgrade
                for table in preserved:
                    if table == "players":
                        continue
                    assert connection.execute(text(
                        f"SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text"
                    )).all() == before[table]
            settings = Settings().model_copy(update={
                "db_name": database, "db_user": "nfl_api", "db_purpose": "runtime",
                "db_password": SecretStr("SYNTHETIC_API_PASSWORD_123456789"),
            })
            snapshot = export(settings, [2024])
            assert snapshot["version"] == 2 and snapshot["games"][0]["id"] == str(game)
            assert {row["external_id"]: row["player_id"] for row in snapshot["player_mappings"]} == {
                PLAYER_ID: str(legacy_id), "00-0000003": str(historical_player),
            }
            assert snapshot["accepted_player_baseline"][0]["revision_id"] == str(legacy_revision)
        finally:
            scratch.dispose()
            admin.exec_driver_sql(f"DROP DATABASE {database}")
