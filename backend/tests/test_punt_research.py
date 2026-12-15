"""Punt markets over synthetic accepted pair revisions."""
import asyncio
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import literal, select

from app.api.team_stats import get_game_research_service
from app.models import TeamStatsPair
from app.models.team_stats import TeamGamePuntRevision
from app.schemas.game_research import GameResearchResponse
from test_game_research import anchor, request, research
from test_team_trends import application, dataset


def add_punts(dataset, pair, own, other):
    session, tables, team, opponent, *_ = dataset
    session.execute(tables[TeamGamePuntRevision].insert(), [
        dict(pair_id=pair, team_id=identity, punt_attempts=value)
        for identity, value in [(team, own), (opponent, other)] if value is not None
    ])


@pytest.mark.parametrize('market,expected,outcomes', [
    ('TEAM_PUNTS', [None, 3, 0], ['UNDETERMINED', 'PUSH', 'UNDER']),
    ('TOTAL_GAME_PUNTS', [None, 8, None], ['UNDETERMINED', 'OVER', 'UNDETERMINED']),
])
def test_punts_use_accepted_pair_without_score_or_reference_dependency(dataset, market, expected, outcomes):
    add = dataset[-1]
    first, incomplete = add(1)
    add_punts(dataset, incomplete, 0, None)
    second, complete = add(2, home=False)
    add_punts(dataset, complete, 3, 5)
    third, missing = add(3)
    add_punts(dataset, missing, None, 4)
    session, tables, *_ = dataset
    other_pair = uuid4()
    session.execute(tables[TeamStatsPair].insert().from_select(
        ('id', 'game_id', 'source_artifact_id', 'definition_version', 'recorded_at'),
        select(literal(other_pair, type_=TeamStatsPair.id.type),
            TeamStatsPair.game_id, TeamStatsPair.source_artifact_id, TeamStatsPair.definition_version,
            TeamStatsPair.recorded_at).where(TeamStatsPair.id == incomplete)))
    add_punts(dataset, other_pair, 9, 9)
    matchup = add(4)[0]
    add(5)
    response = research(dataset, matchup_id=matchup, window='L3', market=market, line='3', side='OVER')
    data = GameResearchResponse.model_validate_json(response.model_dump_json()).data
    assert [row.game_id for row in data.observations] == [third, second, first]
    assert [row.punt_count for row in data.observations] == expected
    assert [row.outcome for row in data.observations] == outcomes
    assert all(row.reference_total.line is None and not row.scores_available for row in data.observations)
    assert data.summary.games_with_usable_scores == 0
    assert data.summary.hit_rate_denominator == sum(value is not None for value in expected)
    assert data.summary.games_without_usable_punt_counts == expected.count(None)
    assert data.summary.push_count == (1 if market == 'TEAM_PUNTS' else 0)
    assert data.availability == 'PARTIAL'


@pytest.mark.parametrize('market', ['TEAM_PUNTS', 'TOTAL_GAME_PUNTS'])
def test_fully_covered_punts_and_manual_decimal_line(dataset, market):
    _, pair = dataset[-1](1)
    add_punts(dataset, pair, 0, 3)
    matchup = anchor(dataset)
    response = research(dataset, matchup_id=matchup, window='H2H', market=market, line='2.999999')
    assert response.data.availability == 'AVAILABLE'
    assert response.data.observations[0].outcome == ('UNDER' if market == 'TEAM_PUNTS' else 'OVER')
    assert response.data.summary.average_punt_count == (0 if market == 'TEAM_PUNTS' else 3)
    absent = research(dataset, matchup_id=matchup, window='H2H', market=market)
    assert absent.data.observations[0].outcome == 'UNDETERMINED'
    assert absent.data.summary.hit_rate is None and absent.data.summary.hit_rate_denominator is None


def test_punt_research_http_serialization(dataset):
    _, _, team, *_ = dataset
    _, pair = dataset[-1](1)
    add_punts(dataset, pair, 2, 3)
    matchup = anchor(dataset)
    service = Mock()
    service.research.return_value = research(dataset, matchup_id=matchup, market='TOTAL_GAME_PUNTS', line='5')
    app = application()

    async def dependency():
        return service

    app.dependency_overrides[get_game_research_service] = dependency
    path = f'/api/teams/{team}/game-research?season=2026&season_type=REG&matchup_id={matchup}&line=5&market=TOTAL_GAME_PUNTS'
    response = asyncio.run(request(app, path))
    assert response.status_code == 200
    data = response.json()['data']
    assert data['market'] == 'TOTAL_GAME_PUNTS'
    assert (data['line'], data['observations'][0]['punt_count'], data['observations'][0]['outcome']) == ('5', 5, 'PUSH')
    assert data['summary']['hit_rate_denominator'] == 1
    assert service.research.call_args.args[1].market == 'TOTAL_GAME_PUNTS'
