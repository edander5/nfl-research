"""Synthetic Team Total tests; in-memory SQL, no migrations/imports."""
import asyncio
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy import event, select

from app.api.team_stats import get_game_research_service
from app.schemas.game_research import GameResearchResponse
from test_game_research import anchor, research, request
from test_team_trends import application, dataset


@pytest.mark.parametrize('window', ['L3','L5','L10','L20','SEASON','H2H'])
def test_team_windows_share_selection_but_project_own_score(dataset, window):
    for i in range(1,22):dataset[-1](i,scores=(i,30),home=i%2==0)
    matchup=anchor(dataset)
    team=research(dataset,matchup_id=matchup,window=window,market='TEAM_TOTAL',line='20')
    game=research(dataset,matchup_id=matchup,window=window,line='20')
    assert [g.game_id for g in team.data.observations]==[g.game_id for g in game.data.observations]
    values=[g.reported_points_scored for g in team.data.observations]
    assert [g.team_points for g in team.data.observations]==values
    assert team.data.summary.average_team_points==sum(values)/len(values)
    assert team.data.summary.average_combined_points is None
    assert team.data.summary.hit_rate_denominator==len(values)
    assert team.data.summary.over_count==sum(v>20 for v in values)
    assert all(g.reference_total.line is None and g.reference_total.provenance is None for g in team.data.observations)
    assert all(g.combined_points==g.reported_points_scored+g.reported_points_allowed for g in team.data.observations)
    assert all(g.status=='UNKNOWN' and g.score_finality=='UNVERIFIED' for g in team.data.observations)
    assert game.data.market=='GAME_TOTAL' and team.data.market=='TEAM_TOTAL'


@pytest.mark.parametrize('line,expected', [('23.999999','OVER'),('24','PUSH'),('24.000001','UNDER')])
def test_exact_team_decimal_not_combined_or_implied_reference(dataset,line,expected):
    dataset[-1](1,scores=(24,10),reference='44.5')
    response=research(dataset,matchup_id=anchor(dataset),market='TEAM_TOTAL',line=line)
    row=response.data.observations[0]
    assert row.outcome==expected and row.team_points==24 and row.combined_points==34
    assert row.reference_total.line is None and row.reference_total.outcome=='UNDETERMINED'
    assert row.reference_total.unavailable_reason=='team_total_reference_unavailable'
    assert 'No implied' in response.meta.reference_semantics
    parsed=GameResearchResponse.model_validate_json(response.model_dump_json())
    assert parsed.data.summary.average_team_points==24 and parsed.data.line==Decimal(line)


def test_missing_opponent_zero_missing_team_and_push_denominator(dataset):
    add=dataset[-1]
    zero=add(1,scores=(0,None))[0]
    missing=add(2,scores=(22,None),home=False)[0]
    add(3,scores=(24,10));add(4,scores=(25,10))
    matchup=anchor(dataset)
    result=research(dataset,matchup_id=matchup,market='TEAM_TOTAL',window='L5',line='24')
    rows={g.game_id:g for g in result.data.observations}
    assert rows[zero].team_points==0 and rows[zero].scores_available and rows[zero].combined_points is None
    assert rows[missing].team_points is None and rows[missing].outcome=='UNDETERMINED'
    summary=result.data.summary
    assert (summary.over_count,summary.under_count,summary.push_count)==(1,1,1)
    assert summary.hit_rate==1/3 and summary.hit_rate_denominator==3
    assert summary.eligible_game_count==4 and not result.meta.window_complete and not result.meta.scores_complete
    assert research(dataset,matchup_id=matchup,market='TEAM_TOTAL',line='24',side='UNDER').data.summary.hit_rate==1/3
    absent=research(dataset,matchup_id=matchup,market='TEAM_TOTAL')
    assert absent.data.summary.hit_rate is None and absent.data.summary.over_count is None
    assert all(g.outcome=='UNDETERMINED' for g in absent.data.observations)


@pytest.mark.parametrize('season,stage',[(2024,'REG'),(2025,'POST'),(2026,'REG')])
def test_team_flip_scope_chronology_and_accepted_only(dataset,season,stage):
    _,_,team,opponent,stranger,add=dataset
    prior=add(1,season=season,stage=stage,scores=(24,14))[0]
    add(2,season=season,stage=stage,scores=(99,99),accepted=False)
    add(3,season=season,stage=stage,scores=(99,99),reciprocal=False)
    add(4,season=season,stage=stage,scores=(99,99),opponent_id=stranger)
    matchup=add(5,season=season,stage=stage,scores=(10,20))[0]
    add(6,season=season,stage=stage,scores=(99,99))
    add(7,season=season,stage=stage,dated=False,scores=(99,99))
    add(1,season=2023,scores=(99,99))
    for subject,score in [(team,24),(opponent,14)]:
        response=research(dataset,team=subject,season=season,season_type=stage,matchup_id=matchup,market='TEAM_TOTAL',window='H2H',line='20')
        assert [(g.game_id,g.team_points) for g in response.data.observations]==[(prior,score)]
        assert not response.meta.cross_season and not response.meta.completion_before_cutoff_verified
    unknown=add(8,season=season,stage=stage,dated=False)[0]
    unavailable=research(dataset,season=season,season_type=stage,matchup_id=unknown,market='TEAM_TOTAL')
    assert unavailable.meta.unavailable_reason=='matchup_kickoff_unknown' and not unavailable.data.observations


def test_team_total_read_only_and_typed_serialization(dataset):
    session,tables,team,*_=dataset
    dataset[-1](1,scores=(24,14));matchup=anchor(dataset)
    before={model:[dict(row) for row in session.execute(select(table)).mappings()] for model,table in tables.items()}
    statements=[]
    def capture(connection,cursor,statement,params,context,many):statements.append(statement)
    event.listen(session.bind,'before_cursor_execute',capture)
    try:result=research(dataset,matchup_id=matchup,market='TEAM_TOTAL',line='24')
    finally:event.remove(session.bind,'before_cursor_execute',capture)
    assert len(statements)==2 and all(sql.lstrip().startswith(('SELECT','WITH')) for sql in statements)
    assert before=={model:[dict(row) for row in session.execute(select(table)).mappings()] for model,table in tables.items()}
    parsed=GameResearchResponse.model_validate_json(result.model_dump_json())
    assert parsed.data.market=='TEAM_TOTAL' and parsed.data.observations[0].team_points==24


@pytest.mark.api
def test_team_total_http(dataset):
    dataset[-1](1,scores=(24,14));matchup=anchor(dataset);team=dataset[2]
    result=research(dataset,matchup_id=matchup,market='TEAM_TOTAL',line='24')
    service=Mock();service.research.return_value=result
    app=application();app.dependency_overrides[get_game_research_service]=lambda:service
    response=asyncio.run(request(app,f'/api/teams/{team}/game-research?season=2026&season_type=REG&matchup_id={matchup}&market=TEAM_TOTAL&line=24'))
    assert response.status_code==200
    data=response.json()['data']
    assert data['market']=='TEAM_TOTAL' and data['observations'][0]['team_points']==24
    assert data['summary']['average_team_points']==24 and data['summary']['push_count']==1
    assert service.research.call_args.args[1].market=='TEAM_TOTAL'


def test_team_total_empty_and_all_missing_are_explicit(dataset):
    first=dataset[-1](1,scores=(None,10))[0]
    empty=research(dataset,matchup_id=first,market='TEAM_TOTAL',line='20')
    assert empty.data.availability=='EMPTY' and empty.data.summary.average_team_points is None
    assert empty.data.summary.hit_rate is None and empty.data.summary.hit_rate_denominator==0
    all_missing=research(dataset,matchup_id=anchor(dataset),market='TEAM_TOTAL',line='20')
    assert all_missing.data.summary.games_with_usable_scores==0
    assert all_missing.data.summary.outcomes_unavailable_reason=='no_usable_scores'
    assert all_missing.data.summary.over_count==all_missing.data.summary.under_count==all_missing.data.summary.push_count==0
    assert all_missing.data.observations[0].outcome=='UNDETERMINED'
