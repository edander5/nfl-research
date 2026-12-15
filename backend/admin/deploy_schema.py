"""Run the reviewed production release migrations through the owner session."""

import sys

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.config import Settings
from app.db.session import make_engine


def main(expected_database: str) -> None:
    settings = Settings()
    if (settings.db_host, settings.db_name, settings.db_purpose) != ("db", expected_database, "migration"):
        raise SystemExit("Unexpected migration configuration.")

    config = Config("alembic.ini")
    (head,) = ScriptDirectory.from_config(config).get_heads()
    engine = make_engine(settings)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '60s'")
            identity = connection.exec_driver_sql("SELECT current_database(), current_user, current_schema()").one()
            if identity != (expected_database, "nfl_owner", "public"):
                raise SystemExit("Unexpected migration database, role, or schema.")
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(202426, 1)")
            migration = MigrationContext.configure(connection)
            if len(migration.get_current_heads()) != 1:
                raise SystemExit("Expected an existing database with one Alembic revision.")

            config.attributes["connection"] = connection
            command.upgrade(config, head)
            if migration.get_current_heads() != (head,):
                raise SystemExit("Database did not reach the reviewed Alembic head.")
    finally:
        engine.dispose()
    print(f"Alembic head verified: {head}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m admin.deploy_schema EXPECTED_DATABASE")
    main(sys.argv[1])
