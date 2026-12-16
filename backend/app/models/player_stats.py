"""Canonical player IDs and append-only recorded game statistics."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DEFINITION = "nflverse_weekly_recorded_v1"
YARDS = ("passing_yards", "rushing_yards", "receiving_yards")
COUNTS = (
    "attempts", "completions", "passing_tds", "passing_interceptions", "carries",
    "rushing_tds", "receptions", "targets", "receiving_tds",
)
METRICS = YARDS + COUNTS


def digest_check(column):
    return CheckConstraint(f"{column} ~ '^[0-9a-f]{{64}}$'", name=column)


def revision_fk(column, name):
    return ForeignKeyConstraint(
        [column, "player_id", "game_id"],
        ["player_game_stat_revisions.id", "player_game_stat_revisions.player_id", "player_game_stat_revisions.game_id"],
        name=name, ondelete="RESTRICT",
    )


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (CheckConstraint("btrim(display_name) <> ''", name="name_nonblank"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    display_name: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlayerIdentifier(Base):
    __tablename__ = "player_identifiers"
    __table_args__ = (
        UniqueConstraint("namespace", "external_id", "player_id", name="uq_player_identifiers_key_player"),
        CheckConstraint("btrim(namespace) <> '' AND btrim(external_id) <> ''", name="key_nonblank"),
        CheckConstraint("source_line >= 2", name="source_line"),
        digest_check("source_record_sha256"),
        CheckConstraint("source_type IN ('registry', 'weekly')", name="source_type"),
        CheckConstraint(
            "(source_type = 'registry' AND review_sha256 IS NULL AND manifest_sha256 IS NULL "
            "AND approval_sha256 IS NULL) OR (review_sha256 IS NOT NULL AND review_sha256 ~ '^[0-9a-f]{64}$' "
            "AND manifest_sha256 IS NOT NULL AND manifest_sha256 ~ '^[0-9a-f]{64}$' "
            "AND ((approval_sha256 IS NOT NULL AND approval_sha256 ~ '^[0-9a-f]{64}$') "
            "OR (source_type = 'weekly' AND approval_sha256 IS NULL)))",
            name="admission_evidence",
        ),
        CheckConstraint(
            "source_type <> 'weekly' OR (namespace = 'gsis' AND external_id ~ '^00-[0-9]{7}$')",
            name="weekly_gsis",
        ),
    )

    namespace: Mapped[str] = mapped_column(Text, primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id", ondelete="RESTRICT"), index=True)
    source_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("source_artifacts.id", ondelete="RESTRICT"))
    source_line: Mapped[int] = mapped_column(Integer)
    source_record_sha256: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, server_default="registry")
    review_sha256: Mapped[str | None] = mapped_column(Text)
    manifest_sha256: Mapped[str | None] = mapped_column(Text)
    approval_sha256: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlayerStatsBatch(Base):
    __tablename__ = "player_stats_batches"
    __table_args__ = (
        CheckConstraint("kind IN ('IMPORT', 'ROLLBACK', 'RETRACT')", name="kind"),
        CheckConstraint("jsonb_typeof(evidence) = 'object'", name="evidence_object"),
        CheckConstraint(
            "kind <> 'RETRACT' OR (jsonb_typeof(evidence->'reason') = 'string' "
            "AND coalesce(btrim(evidence->>'reason'), '') <> '')", name="retraction_reason",
        ),
        *(digest_check(col) for col in ("candidate_sha256", "baseline_sha256", "review_token")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(Text)
    candidate_sha256: Mapped[str] = mapped_column(Text)
    baseline_sha256: Mapped[str] = mapped_column(Text)
    review_token: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSONB)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlayerGameStatRevision(Base):
    __tablename__ = "player_game_stat_revisions"
    __table_args__ = (
        UniqueConstraint("id", "player_id", "game_id", name="uq_player_stat_revision_key"),
        UniqueConstraint("batch_id", "player_id", "game_id", name="uq_player_stat_revision_batch_key"),
        Index("ix_player_stat_revision_player_game", "player_id", "game_id"),
        revision_fk("previous_revision_id", "fk_player_stat_revision_previous"),
        ForeignKeyConstraint(
            ["identity_namespace", "source_player_id", "player_id"],
            ["player_identifiers.namespace", "player_identifiers.external_id", "player_identifiers.player_id"],
            name="fk_player_stat_revision_identifier", ondelete="RESTRICT",
        ),
        CheckConstraint(f"definition_version = '{DEFINITION}'", name="definition"),
        CheckConstraint("source_line >= 2", name="source_line"),
        CheckConstraint("jsonb_typeof(raw_source_record) = 'object'", name="raw_object"),
        CheckConstraint(
            " AND ".join(f"({count} >= 0 OR {count} IS NULL)" for count in COUNTS), name="counts",
        ),
        CheckConstraint("completions <= attempts", name="completions_attempts"),
        CheckConstraint("receptions <= targets", name="receptions_targets"),
        digest_check("source_record_sha256"),
        digest_check("content_sha256"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id", ondelete="RESTRICT"))
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id", ondelete="RESTRICT"))
    team_id: Mapped[UUID] = mapped_column(ForeignKey("teams.id", ondelete="RESTRICT"))
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("player_stats_batches.id", ondelete="RESTRICT"))
    previous_revision_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    identity_namespace: Mapped[str] = mapped_column(Text)
    source_player_id: Mapped[str] = mapped_column(Text)
    source_artifact_id: Mapped[UUID] = mapped_column(ForeignKey("source_artifacts.id", ondelete="RESTRICT"), index=True)
    source_line: Mapped[int] = mapped_column(Integer)
    source_record_sha256: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(Text)
    definition_version: Mapped[str] = mapped_column(Text)
    raw_source_record: Mapped[dict] = mapped_column(JSONB)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    passing_yards: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int | None] = mapped_column(Integer)
    completions: Mapped[int | None] = mapped_column(Integer)
    passing_tds: Mapped[int | None] = mapped_column(Integer)
    passing_interceptions: Mapped[int | None] = mapped_column(Integer)
    rushing_yards: Mapped[int | None] = mapped_column(Integer)
    carries: Mapped[int | None] = mapped_column(Integer)
    rushing_tds: Mapped[int | None] = mapped_column(Integer)
    receiving_yards: Mapped[int | None] = mapped_column(Integer)
    receptions: Mapped[int | None] = mapped_column(Integer)
    targets: Mapped[int | None] = mapped_column(Integer)
    receiving_tds: Mapped[int | None] = mapped_column(Integer)


class PlayerGameStatsAccepted(Base):
    __tablename__ = "player_game_stats_accepted"
    __table_args__ = (
        revision_fk("revision_id", "fk_player_stat_accepted_revision"),
        CheckConstraint("generation >= 1", name="generation"),
        Index("ix_player_stat_accepted_game_player", "game_id", "player_id"),
    )

    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id", ondelete="RESTRICT"), primary_key=True)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id", ondelete="RESTRICT"), primary_key=True)
    revision_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("player_stats_batches.id", ondelete="RESTRICT"))
    generation: Mapped[int] = mapped_column(Integer)


class PlayerGameStatSelectionEvent(Base):
    __tablename__ = "player_game_stat_selection_events"
    __table_args__ = (
        revision_fk("before_revision_id", "fk_player_stat_event_before"),
        revision_fk("after_revision_id", "fk_player_stat_event_after"),
        UniqueConstraint("batch_id", "player_id", "game_id", name="uq_player_stat_event_batch_key"),
        CheckConstraint("generation >= 1 AND (generation > 1 OR kind = 'INSERT')", name="generation"),
        CheckConstraint(
            "(kind = 'INSERT' AND before_revision_id IS NULL AND after_revision_id IS NOT NULL) OR "
            "(kind = 'REPLACE' AND before_revision_id IS NOT NULL AND after_revision_id IS NOT NULL "
            "AND before_revision_id <> after_revision_id) OR "
            "(kind = 'RETRACT' AND before_revision_id IS NOT NULL AND after_revision_id IS NULL)", name="transition",
        ),
    )

    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id", ondelete="RESTRICT"), primary_key=True)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id", ondelete="RESTRICT"), primary_key=True)
    generation: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("player_stats_batches.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(Text)
    before_revision_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    after_revision_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
