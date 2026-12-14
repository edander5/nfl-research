"""Canonical search against the disposable database and restricted API login."""
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.session import make_engine
from app.main import create_app
from app.models import Player, PlayerIdentifier
from test_player_read_projections import ROOT, scratch
from test_player_stats_schema import HASH, artifact, insert

FIRST, SECOND, UNLABELED = (UUID(int=value) for value in (1, 2, 3))
GSIS = "00-9999003"
PROJECTION = ROOT / "offline/player_search_projection.sql"


def test_canonical_player_search(scratch):
    engine, settings = scratch
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql(PROJECTION.read_text())
        with Session(bind=connection) as session:
            for player in (SECOND, FIRST, UNLABELED):
                insert(session, Player, id=player, display_name="Private Legacy Label")
            registry = artifact(session, "registry")
            for namespace, key in (("gsis", "00-9999002"), ("gsis", GSIS), ("pfr", "private-key")):
                insert(session, PlayerIdentifier, namespace=namespace, external_id=key, player_id=UNLABELED,
                       source_artifact_id=registry, source_line=2, source_record_sha256=HASH)
        for player in (SECOND, FIRST):
            connection.execute(text("""
                INSERT INTO public.player_search_labels VALUES (:id, 'Synthetic % Receiver', :position)
            """), {"id": player, "position": "WR" if player == SECOND else "LB"})

    with TestClient(create_app(settings)) as client:
        def search(query, **params):
            response = client.get("/api/players", params={"search": query, **params})
            assert response.status_code == 200, response.text
            return response.json()

        unlabeled = dict(player_id=str(UNLABELED), gsis_id=GSIS,
                         position=None, display_name=None, display_label_available=False)
        assert search(GSIS)["data"] == [unlabeled]
        assert search(str(UNLABELED))["data"] == [dict(unlabeled, gsis_id="00-9999002")]
        assert search(str(FIRST))["data"] == [dict(
            player_id=str(FIRST), gsis_id=None, position="LB", display_name="Synthetic % Receiver", display_label_available=True,
        )]
        payload = search("  sYnThEtIc %  ")
        assert [item["player_id"] for item in payload["data"]] == [str(FIRST), str(SECOND)]
        assert search("receiver", offense_only=True, limit=1)["data"] == [payload["data"][1]]
        assert search("receiver") == search("receiver")
        assert search("receiver", limit=1) == {
            "data": payload["data"][:1], "meta": {"limit": 1, "returned_count": 1, "has_more": True},
        }
        for query in (str(UUID(int=99)), "00-9999", "unknown", "Private Legacy Label", "private-key", "_"):
            assert search(query) == {"data": [], "meta": {"limit": 20, "returned_count": 0, "has_more": False}}
        for query in ("", "?search=+", "?search=%00", "?search=x&search=y", "?search=x&limit=51",
                      "?search=x&limit=0", "?search=x&offset=1"):
            assert client.get(f"/api/players{query}").status_code == 422
        assert client.post("/api/players").status_code == 405


def test_search_projection_permissions(scratch):
    engine, settings = scratch
    with TestClient(create_app(settings)) as client:
        unavailable = client.get("/api/players?search=synthetic")
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert "player_search_v1" not in unavailable.text

    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE nfl_owner")
        connection.exec_driver_sql(PROJECTION.read_text())
    runtime = make_engine(settings)
    try:
        with runtime.connect() as connection:
            assert connection.scalar(text("SELECT session_user")) == "nfl_api"
            assert list(connection.exec_driver_sql("SELECT * FROM public.player_search_v1").keys()) == [
                "player_id", "gsis_id", "display_name", "position",
            ]
            for statement in (
                "SELECT * FROM public.players",
                "SELECT * FROM public.player_identifiers",
                "SELECT * FROM public.player_search_labels",
            ):
                with pytest.raises(DBAPIError) as error, connection.begin_nested():
                    connection.exec_driver_sql(statement)
                assert error.value.orig.sqlstate == "42501"
            for privilege in ("INSERT", "UPDATE", "DELETE"):
                assert not connection.scalar(text(
                    "SELECT has_table_privilege('public.player_search_v1', :privilege)"
                ), {"privilege": privilege})
        with engine.connect() as connection:
            assert not connection.scalar(text(
                "SELECT has_table_privilege('nfl_ingest', 'public.player_search_v1', 'SELECT')"
            ))
    finally:
        runtime.dispose()
