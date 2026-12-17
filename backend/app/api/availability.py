"""Read the latest availability snapshot for the two teams in an upcoming matchup."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schedule import no_query_parameters
from app.db.session import get_session
from app.models import AvailabilitySnapshot, SourceArtifact, TeamAvailability
from app.repositories.schedule import ScheduleRepository
from app.services.schedule import GameNotFound

router = APIRouter(prefix='/api', tags=['player availability'], dependencies=[Depends(no_query_parameters)])

Unit = Literal['offense', 'defense', 'special_teams']
Designation = Literal['Out', 'Doubtful', 'Questionable', 'Unknown']
UNAVAILABLE_ROSTER_CODES = {'RES', 'PUP', 'RSN', 'SUS', 'EXE', 'CUT', 'RET'}
INJURED_RESERVE_CODES = {'R01', 'R48'}


class Feed(BaseModel):
    label: str
    attribution: str | None
    url: str | None
    updated_at: datetime | None
    license_url: str | None


class PlayerAvailability(BaseModel):
    name: str
    designation: Designation
    practice_status: str | None
    injuries: list[str]
    roster_status: str | None
    injured_reserve: bool = False


class DepthPlayer(PlayerAvailability):
    rank: int
    potential_replacement: bool
    unavailable: bool


class DepthSlot(BaseModel):
    unit: Unit
    formation: str
    position: str
    position_name: str
    slot: int
    players: list[DepthPlayer]


class StarterSummary(BaseModel):
    unavailable: int = 0
    doubtful: int = 0
    questionable: int = 0
    unknown: int = 0


class AvailableTeam(BaseModel):
    team_id: UUID
    starter_summary: StarterSummary
    has_injury_report: bool
    has_weekly_roster: bool
    slots: list[DepthSlot]
    other_injuries: list[PlayerAvailability]


class AvailabilityResponse(BaseModel):
    state: Literal['available', 'no_snapshot', 'past_game', 'unknown_kickoff']
    updated_at: datetime | None = None
    depth_observed_at: datetime | None = None
    sources: list[Feed] = Field(default_factory=list)
    teams: list[AvailableTeam] = Field(default_factory=list)


def player_status(name, report, roster_entry):
    designation = report.get('report_status')
    roster = roster_entry if isinstance(roster_entry, dict) else {'status': roster_entry}
    return PlayerAvailability(
        name=name, designation=designation if designation in {'Out', 'Doubtful', 'Questionable'} else 'Unknown',
        practice_status=report.get('practice_status'), roster_status=roster.get('status'),
        injured_reserve=roster.get('status') == 'RES' and roster.get('status_description_abbr') in INJURED_RESERVE_CODES,
        injuries=list(dict.fromkeys(value for field in (
            'report_primary_injury', 'report_secondary_injury', 'practice_primary_injury', 'practice_secondary_injury',
        ) if (value := report.get(field)))),
    )


def summary_status(player):
    if player.designation == 'Out' or player.roster_status in UNAVAILABLE_ROSTER_CODES:
        return 'unavailable'
    return player.designation.lower()


def team_view(data, week_key):
    reports = data.injuries.get(week_key, {})
    roster = data.roster.get(week_key, {})
    by_slot = defaultdict(list)
    chart_ids = set()
    for row in data.depth:
        by_slot[row['formation_id'], row['position_id'], row['slot']].append(row)
        if row['gsis_id']:
            chart_ids.add(row['gsis_id'])

    slots, starter_statuses = [], {}
    for rows in by_slot.values():
        ranked = []
        for row in sorted(rows, key=lambda item: item['rank']):
            gsis = row['gsis_id']
            player = player_status(row['name'], reports.get(gsis, {}), roster.get(gsis))
            key = gsis or row['espn_id']
            status = summary_status(player)
            ranked.append((row['rank'], key, player, status))
            if row['rank'] == 1:
                starter_statuses[key] = status

        # A plausible same-slot backup retains their own weekly designation.
        rank, starter_key, starter, starter_status = ranked[0]
        replacement = None
        if rank == 1 and (starter_status != 'unknown' or starter.injuries):
            replacement = next((rank for rank, key, _, status in ranked[1:]
                                if key != starter_key and status != 'unavailable'), None)
        first = rows[0]
        slots.append(DepthSlot(
            unit=first['unit'], formation=first['formation'], position=first['position'],
            position_name=first['position_name'], slot=first['slot'],
            players=[DepthPlayer(rank=rank, potential_replacement=rank == replacement,
                                 unavailable=status == 'unavailable', **player.model_dump())
                     for rank, _, player, status in ranked],
        ))

    summary = StarterSummary(**Counter(starter_statuses.values()))
    others = sorted([
        player_status(report.get('full_name') or gsis, report, roster.get(gsis))
        for gsis, report in reports.items() if gsis not in chart_ids
    ], key=lambda player: player.name)
    return AvailableTeam(team_id=data.team_id, starter_summary=summary, has_injury_report=bool(reports),
                         has_weekly_roster=bool(roster), slots=slots, other_injuries=others)


@router.get('/games/{game_id}/availability', response_model=AvailabilityResponse)
def game_availability(game_id: UUID, session: Session = Depends(get_session)):
    game = ScheduleRepository(session).game(game_id)
    if game is None:
        raise GameNotFound()
    if game.scheduled_kickoff_utc is None:
        return AvailabilityResponse(state='unknown_kickoff')
    if game.status == 'FINAL' or game.scheduled_kickoff_utc <= datetime.now(timezone.utc):
        return AvailabilityResponse(state='past_game')

    team_ids = (game.away_team_id, game.home_team_id)
    rows = session.execute(
        select(AvailabilitySnapshot, TeamAvailability)
        .join(TeamAvailability, TeamAvailability.season == AvailabilitySnapshot.season)
        .where(AvailabilitySnapshot.season == game.season, TeamAvailability.team_id.in_(team_ids))
    ).all()
    if not rows:
        return AvailabilityResponse(state='no_snapshot')
    snapshot = rows[0][0]
    feeds = {'Depth charts': snapshot.depth_artifact_id, 'Weekly rosters': snapshot.roster_artifact_id,
             'Injury reports': snapshot.injury_artifact_id}
    artifacts = {item.id: item for item in session.scalars(
        select(SourceArtifact).where(SourceArtifact.id.in_(feeds.values()))
    )}
    sources = [Feed(label=label, attribution=artifacts[key].attribution,
                    url=artifacts[key].documented_source_url, updated_at=artifacts[key].provider_published_at,
                    license_url=artifacts[key].license_url) for label, key in feeds.items()]
    by_team = {team.team_id: team for _, team in rows}
    week_key = f'{game.season_type}:{game.week}'
    return AvailabilityResponse(
        state='available', updated_at=snapshot.updated_at, depth_observed_at=snapshot.depth_observed_at,
        sources=sources, teams=[team_view(by_team[key], week_key) for key in team_ids if key in by_team],
    )
