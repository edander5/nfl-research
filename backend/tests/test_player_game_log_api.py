"""Exercise the HTTP route using synthetic PostgreSQL records and the runtime login."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.session import make_engine
from app.main import create_app
from app.models import Game, Player, PlayerIdentifier, Team, TeamAlias
from app.models.player_stats import DEFINITION, METRICS
from test_player_read_projections import ROOT, scratch
from test_player_stats_schema import HASH, PLAYER_ID, artifact, batch, choose, insert, reject, revision


PROJECTION = ROOT / "offline/player_game_log_projection.sql"


def test_player_game_log(scratch):
    engine, settings = scratch
    player, empty_player = uuid4(), uuid4()
    home, away = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql(PROJECTION.read_text())
        with Session(bind=connection) as session:
            for team_id, code in ((home, "AAA"), (away, "BBB")):
                insert(session, Team, id=team_id, code=code, name=code)
                insert(session, TeamAlias, provider="nflverse", source_team_code=code, team_id=team_id)
            for player_id in (player, empty_player):
                insert(session, Player, id=player_id)
            insert(session, PlayerIdentifier, namespace="gsis", external_id=PLAYER_ID, player_id=player,
                   source_artifact_id=artifact(session, "registry"), source_line=2, source_record_sha256=HASH)
            schedule = artifact(session, "schedule")
            weekly = artifact(session, "weekly")

            def game(key, season, week, kickoff=None, game_type="REG"):
                item = Game(id=uuid4(), provider="nflverse", source_game_id=key, season=season,
                            season_type="REG" if game_type == "REG" else "POST",
                            game_type=game_type, week=week, home_team_id=home, away_team_id=away,
                            source_home_team="AAA", source_away_team="BBB",
                            source_artifact_id=schedule, source_record_sha256=HASH,
                            scheduled_kickoff_utc=kickoff,
                            source_gameday=kickoff.date() if kickoff else None,
                            source_gametime=kickoff.time() if kickoff else None)
                session.add(item)
                session.flush()
                return item

            def accept(item, generation=1, **values):
                batch_id = batch(session)
                rev = revision(session, item, player, weekly, batch_id, **values)
                choose(session, item, player, batch_id, rev, generation)
                return rev

            post = game("post", 2025, 19, datetime(2026, 1, 11, 18, tzinfo=timezone.utc), "WC")
            traded = game("after-trade", 2025, 3, datetime(2025, 9, 21, 18, tzinfo=timezone.utc))
            initial = game("initial", 2025, 2, datetime(2025, 9, 14, 18, tzinfo=timezone.utc))
            unknown_kickoff = game("unknown-kickoff", 2025, 1)
            prior = game("prior-season", 2024, 17)
            partial = game("partial", 2025, 4)
            withdrawn = game("withdrawn", 2025, 5)
            game("schedule-only", 2025, 6)

            for item in (post, unknown_kickoff, prior):
                accept(item)
            accept(traded, away=True)
            first = accept(initial, receiving_yards=12)
            corrected = accept(initial, 2, previous_revision_id=first, rushing_yards=-2, receiving_yards=18)
            incomplete_batch = batch(session)
            incomplete = revision(session, partial, player, weekly, incomplete_batch, targets=None)
            reject(session, "23514", lambda: choose(session, partial, player, incomplete_batch, incomplete, 1))
            retracted = accept(withdrawn, passing_yards=19)
            retract = batch(session, "RETRACT", reason="Synthetic retraction", player_id=str(player),
                            game_id=str(withdrawn.id), revision_id=str(retracted), generation=1)
            choose(session, withdrawn, player, retract, None, 2)
            ids = [str(item.id) for item in (prior, initial, traded, post, unknown_kickoff)]

    path = f"/api/players/{player}/games"
    with TestClient(create_app(settings)) as client:
        result = client.get(path)
        assert result.status_code == 200, result.text
        payload = result.json()
        assert [item["game_id"] for item in payload["data"]] == ids
        assert payload["meta"]["player_id"] == str(player)
        assert payload["meta"]["returned_count"] == 5
        assert payload["meta"]["season"] is None and payload["meta"]["season_type"] is None
        current = payload["data"][1]
        assert current["accepted_revision_id"] == str(corrected)
        assert current["selection_generation"] == 2
        assert current["definition_version"] == DEFINITION
        assert current["status"] == "UNKNOWN"
        assert current["provider"] == "nflverse" and current["source_game_id"] == "initial"
        assert current["scheduled_kickoff_utc"] == "2025-09-14T18:00:00Z"
        assert payload["data"][-1]["scheduled_kickoff_utc"] is None
        assert {metric: current[metric] for metric in METRICS} == (
            dict.fromkeys(METRICS, 0) | {"receiving_yards": 18, "rushing_yards": -2}
        )
        assert "raw_source_record" not in current
        assert str(first) not in result.text and str(retracted) not in result.text

        for params, expected in (
            ({"season": 2024}, [ids[0]]),
            ({"season": 2025}, ids[1:]),
            ({"season": 2025, "season_type": "REG"}, [ids[1], ids[2], ids[4]]),
            ({"season_type": "REG"}, [ids[0], ids[1], ids[2], ids[4]]),
            ({"season_type": "POST"}, [ids[3]]),
            ({"season": 2024, "season_type": "POST"}, []),
        ):
            response = client.get(path, params=params)
            assert response.status_code == 200
            assert [item["game_id"] for item in response.json()["data"]] == expected

        moved = payload["data"][2]
        assert (current["team"]["id"], current["opponent"]["id"], current["side"]) == (str(home), str(away), "HOME")
        assert (moved["team"]["id"], moved["opponent"]["id"], moved["side"]) == (str(away), str(home), "AWAY")

        assert client.get(f"/api/players/{empty_player}/games").json()["data"] == []
        unknown = client.get(f"/api/players/{uuid4()}/games")
        assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "PLAYER_NOT_FOUND"
        assert client.get("/api/players/not-a-uuid/games").status_code == 422
        for query in ("season=2023", "season_type=ALL", "season=2025&season=2026", "week=2"):
            assert client.get(f"{path}?{query}").status_code == 422
        assert client.post(path).status_code == 405


def test_projection_permissions_and_unavailable_error(scratch):
    engine, settings = scratch
    path = f"/api/players/{uuid4()}/games"
    with TestClient(create_app(settings)) as client:
        unavailable = client.get(path)
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert "player_game_log_v1" not in unavailable.text

    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql(PROJECTION.read_text())
    runtime = make_engine(settings)
    try:
        with runtime.connect() as connection:
            assert connection.scalar(text("SELECT session_user")) == "nfl_api"
            connection.exec_driver_sql("SELECT * FROM public.player_game_log_v1")
            for privilege in ("INSERT", "UPDATE", "DELETE"):
                assert not connection.scalar(text(
                    "SELECT has_table_privilege('public.player_game_log_v1', :privilege)"
                ), {"privilege": privilege})
            for statement, sqlstate in (
                ("SELECT * FROM public.player_game_stat_revisions", "42501"),
                ("SELECT * FROM public.player_game_stats_accepted", "42501"),
                ("SELECT * FROM public.players", "42501"),
                ("DELETE FROM public.player_game_log_v1", "55000"),
                ("UPDATE public.player_game_log_v1 SET player_id = NULL", "55000"),
                ("INSERT INTO public.player_game_log_v1 (player_id) VALUES (NULL)", "55000"),
            ):
                with pytest.raises(DBAPIError) as error, connection.begin_nested():
                    connection.exec_driver_sql(statement)
                assert error.value.orig.sqlstate == sqlstate
        with engine.connect() as connection:
            assert not connection.scalar(text(
                "SELECT has_table_privilege('nfl_ingest', 'public.player_game_log_v1', 'SELECT')"
            ))
    finally:
        runtime.dispose()
