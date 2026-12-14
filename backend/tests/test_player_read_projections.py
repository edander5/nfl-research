"""End-to-end tests with synthetic data and a real nfl_api login."""
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import make_engine
from app.models import Game, Player, PlayerIdentifier, Team, TeamAlias
from offline.player_identities import export
from test_offline_player_stats import GAME, GSIS, game, player
from test_player_candidates import Setup
from test_player_stats_schema import HASH, artifact, batch, choose, insert, revision

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scratch(pg_engine):
    database = f"nfl_player_projection_test_{uuid4().hex}"
    restored = os.environ.get("TEST_USE_RESTORED_SCHEMA") == "1"
    template = ""
    if restored:
        pg_engine.dispose()  # PostgreSQL requires no connections to the source template.
        template = " TEMPLATE nfl_research_test"
    admin_engine = create_engine(pg_engine.url.set(database="postgres"), hide_parameters=True,
                                 isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as admin:
            admin.exec_driver_sql(f"CREATE DATABASE {database} OWNER nfl_owner{template}")
            engine = create_engine(pg_engine.url.set(database=database), hide_parameters=True)
            try:
                if not restored:
                    with engine.begin() as connection:
                        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
                        cfg = Config(str(ROOT / "alembic.ini"))
                        cfg.attributes["connection"] = connection
                        command.upgrade(cfg, "head")
                        connection.exec_driver_sql("GRANT SELECT ON teams, team_aliases, games, source_artifacts TO nfl_api")
                settings = Settings().model_copy(update={
                    "db_name": database, "db_user": "nfl_api", "db_purpose": "runtime",
                    "db_password": SecretStr("SYNTHETIC_API_PASSWORD_123456789"),
                })
                yield engine, settings
            finally:
                engine.dispose()
                admin.exec_driver_sql(f"DROP DATABASE {database}")
    finally:
        admin_engine.dispose()


def game_key(week):
    return GAME if week == 1 else f"2026_{week:02d}_ARI_BUF"


def source_game(week):
    return game(game_id=game_key(week), week=str(week))


def test_current_projections_and_offline_reconciliation(scratch, tmp_path):
    engine, settings = scratch
    with pytest.raises(ValueError, match="player_export_projections_required"):
        export(settings, [2026])
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql((ROOT / "offline/player_read_projections.sql").read_text())
    empty = export(settings, [2026])
    assert empty["version"] == 2 and empty["accepted_player_baseline"] == []
    assert empty["player_mappings"] == []

    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        with Session(bind=connection) as session:
            ari, buf, identity = uuid4(), uuid4(), uuid4()
            for team_id, code in ((ari, "ARI"), (buf, "BUF")):
                insert(session, Team, id=team_id, code=code, name=code)
                insert(session, TeamAlias, provider="nflverse", source_team_code=code, team_id=team_id)
            schedule = artifact(session, "schedule")
            registry = artifact(session, "registry")
            weekly = artifact(session, "weekly", documented_source_url="https://example.invalid/synthetic")
            insert(session, Player, id=identity, display_name="Test Player")
            insert(session, Player, id=uuid4(), display_name="Test Player")
            for namespace, key in (("gsis", GSIS), ("pfr", "TestPl00")):
                insert(session, PlayerIdentifier, namespace=namespace, external_id=key,
                       player_id=identity, source_artifact_id=registry, source_line=2,
                       source_record_sha256=HASH)
            games = []
            for week in range(1, 6):
                item = Game(id=uuid4(), provider="nflverse", source_game_id=game_key(week), season=2026,
                            season_type="REG", game_type="REG", week=week, home_team_id=buf, away_team_id=ari,
                            source_home_team="BUF", source_away_team="ARI",
                            source_artifact_id=schedule, source_record_sha256=HASH)
                session.add(item)
                games.append(item)
            session.flush()

            def recorded(week, yards, previous=None):
                item = games[week - 1]
                team, opponent = ("BUF", "ARI") if week == 2 else ("ARI", "BUF")
                raw = player(game_id=item.source_game_id, week=str(week), team=team, opponent_team=opponent)
                batch_id = batch(session, archive_path="/private/do-not-export")
                rev = revision(session, item, identity, weekly, batch_id,
                               team_id=buf if week == 2 else ari, source_player_id=GSIS,
                               raw_source_record=raw, receiving_yards=yards, previous_revision_id=previous)
                choose(session, item, identity, batch_id, rev, 2 if previous else 1)
                return rev

            first = recorded(1, 37)
            current = recorded(1, 40, previous=first)
            recorded(2, 0)
            withdrawn = recorded(4, 11)
            missing = recorded(5, 12)
            retract = batch(session, "RETRACT", reason="synthetic invalid acceptance",
                            player_id=str(identity), game_id=str(games[3].id),
                            revision_id=str(withdrawn), generation=1)
            choose(session, games[3], identity, retract, None, 2)
            session.flush()
            keys = [str(item.id) for item in games]

    read = make_engine(settings)
    try:
        with read.connect() as connection:
            assert connection.scalar(text("SELECT session_user")) == "nfl_api"
            for statement, sqlstate in (
                ("SELECT * FROM players", "42501"),
                ("SELECT * FROM player_game_stat_revisions", "42501"),
                ("SELECT evidence FROM player_stats_batches", "42501"),
                ("SELECT raw_source_record FROM player_accepted_export_v1", "42703"),
            ):
                with pytest.raises(ProgrammingError) as error, connection.begin_nested():
                    connection.exec_driver_sql(statement)
                assert error.value.orig.sqlstate == sqlstate
            for view in ("player_identity_export_v1", "player_accepted_export_v1"):
                for privilege in ("INSERT", "UPDATE", "DELETE"):
                    assert not connection.scalar(text("SELECT has_table_privilege(:view, :privilege)"),
                                                 {"view": view, "privilege": privilege})
    finally:
        read.dispose()

    projected = export(settings, [2026])
    assert projected == export(settings, [2026])
    assert export(settings, [2025])["accepted_player_baseline"] == []
    assert {(r["namespace"], r["external_id"]) for r in projected["player_mappings"]
            if r["player_id"] == str(identity)} == {("gsis", GSIS), ("pfr", "TestPl00")}
    pointers = {r["game_id"]: r for r in projected["accepted_player_baseline"]}
    assert pointers[keys[0]]["revision_id"] == str(current)
    assert pointers[keys[0]]["source_sha256"] == HASH
    assert pointers[keys[0]]["generation"] == 2
    assert [pointers[key]["team_id"] for key in keys[:2]] == [str(ari), str(buf)]
    assert pointers[keys[3]]["revision_id"] is None and pointers[keys[3]]["generation"] == 2
    assert str(first) not in str(projected) and str(withdrawn) not in str(projected)
    assert "/private" not in str(projected)

    inputs = Setup(tmp_path, identities=projected, rows=[
        player(receiving_yards="45"),
        player(game_id=game_key(2), week="2", team="BUF", opponent_team="ARI"),
        player(game_id=game_key(3), week="3"),
        player(game_id=game_key(4), week="4"),
    ])
    inputs.f.csv("schedule.csv", [source_game(week) for week in range(1, 6)], "schedule")
    inputs.save_manifest()
    result = inputs.run()
    assert result == inputs.run()
    changes = {change["game_id"]: change for change in result["proposed_changes"]}
    assert [changes[key]["action"] for key in keys[:4]] == [
        "correction_candidate", "unchanged_accepted_record", "new_candidate", "new_candidate",
    ]
    assert changes[keys[0]]["changed_statistics"] == {"receiving_yards": {"before": 40, "after": 45}}
    assert changes[keys[3]]["prior_selection_state"] == "retracted"
    assert changes[keys[3]]["acceptance_generation"] == 2
    assert result["missing_prior_records"][0]["accepted_revision_id"] == str(missing)
    assert all(row["canonical_player_id"] == str(identity) for row in result["recorded_statistics_candidates"])

    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.execute(text("UPDATE games SET source_game_id = 'changed-source-id' WHERE id = :id"),
                           {"id": keys[0]})
    assert next(row for row in export(settings, [2026])["accepted_player_baseline"]
                if row["game_id"] == keys[0])["context_valid"] is False
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql("REVOKE SELECT ON player_accepted_export_v1 FROM nfl_api")
    with pytest.raises(ProgrammingError) as error:
        export(settings, [2026])
    assert error.value.orig.sqlstate == "42501"
