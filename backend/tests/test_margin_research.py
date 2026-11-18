"""Synthetic signed-handicap and descriptive score research, without database provisioning."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select, event

from app.models import Game
from app.schemas.game_research import GameResearchFilters, GameResearchResponse
from app.services.game_research import margin_outcome
from test_game_research import anchor, research
from test_team_trends import dataset


@pytest.mark.parametrize('margin,line,expected',[(3,'-3','PUSH'),(3,'-2.999999','COVER'),(3,'-3.000001','FAIL'),(-3,'3','PUSH'),(-3,'3.000001','COVER'),(-3,'2.999999','FAIL'),(0,'0','PUSH'),(7,'-6.5','COVER'),(-7,'6.5','FAIL')])
def test_exact_signed_handicap(margin,line,expected):
    assert margin_outcome(margin,Decimal(line))==expected


@pytest.mark.parametrize('market',['SPREAD','MONEYLINE'])
@pytest.mark.parametrize('window',['L3','L5','L10','L20','SEASON','H2H'])
def test_margin_windows_share_accepted_selection(dataset,market,window):
    for i in range(1,22):dataset[-1](i,scores=(i,12),home=i%2==0)
    matchup=anchor(dataset)
    result=research(dataset,matchup_id=matchup,market=market,window=window,**({'line':'-3.5'} if market=='SPREAD' else {}))
    baseline=research(dataset,matchup_id=matchup,window=window)
    assert [g.game_id for g in result.data.observations]==[g.game_id for g in baseline.data.observations]
    margins=[g.reported_points_scored-g.reported_points_allowed for g in result.data.observations]
    assert [g.scoring_margin for g in result.data.observations]==margins
    assert result.data.summary.average_margin==sum(margins)/len(margins)
    assert result.data.summary.hit_rate_denominator==len(margins)
    assert all(g.status=='UNKNOWN' and g.score_finality=='UNVERIFIED' for g in result.data.observations)
    assert GameResearchResponse.model_validate_json(result.model_dump_json()).data.market==market


def set_reference(dataset,game_id,line):
    session,tables,*_=dataset
    raw=dict(session.scalar(select(tables[Game].c.raw_source_record).where(tables[Game].c.id==game_id)))
    raw['spread_line']=line
    digest=hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    session.execute(tables[Game].update().where(tables[Game].c.id==game_id).values(raw_source_record=raw,source_record_sha256=digest))


@pytest.mark.parametrize('raw',['3.5','-3.5','0'])
def test_reference_sign_team_flip_and_manual_independence(dataset,raw):
    session,tables,team,opponent,_,add=dataset
    game_id=add(1,scores=(24,14))[0];set_reference(dataset,game_id,raw)
    matchup=anchor(dataset)
    for subject,margin,reference in [(team,10,-Decimal(raw)),(opponent,-10,Decimal(raw))]:
        result=research(dataset,team=subject,matchup_id=matchup,market='SPREAD',line='-10')
        row=result.data.observations[0]
        assert row.scoring_margin==margin and row.reference_spread.line==reference
        assert row.outcome==('PUSH' if subject==team else 'FAIL')
        assert row.reference_spread.outcome==margin_outcome(margin,reference)
        assert row.reference_spread.provenance.artifact_id and row.reference_spread.quote_updated_at is None
        assert result.meta.games_with_reference_spread==1 and result.meta.games_without_reference_spread==0
        assert row.reference_total.line is None
    session.execute(tables[Game].update().where(tables[Game].c.id==game_id).values(source_record_sha256='0'*64))
    damaged=research(dataset,matchup_id=matchup,market='SPREAD',line='-10')
    assert damaged.data.observations[0].reference_spread.line is None
    assert damaged.data.observations[0].outcome=='PUSH'


def test_moneyline_ties_missing_pairs_and_denominator(dataset):
    add=dataset[-1]
    add(1,scores=(30,20));add(2,scores=(14,20));add(3,scores=(0,0));add(4,scores=(10,None))
    result=research(dataset,matchup_id=anchor(dataset),market='MONEYLINE')
    summary=result.data.summary
    assert (summary.win_count,summary.loss_count,summary.tie_count)==(1,1,1)
    assert summary.hit_rate==1/3 and summary.hit_rate_denominator==3
    assert summary.hit_rate_denominator_policy=='usable_scores_including_ties'
    assert summary.push_count is None and summary.over_count is None and result.data.line is None
    assert [g.outcome for g in result.data.observations]==['UNDETERMINED','TIE','LOSS','WIN']
    assert summary.games_without_usable_scores==1 and summary.eligible_game_count==4
    assert all(g.reference_spread.line is None for g in result.data.observations)


def test_spread_push_missing_reference_and_no_line(dataset):
    add=dataset[-1]
    add(1,scores=(24,20));add(2,scores=(20,20));add(3,scores=(14,20));add(4,scores=(None,20))
    matchup=anchor(dataset)
    result=research(dataset,matchup_id=matchup,market='SPREAD',line='0')
    summary=result.data.summary
    assert (summary.cover_count,summary.fail_count,summary.push_count)==(1,1,1)
    assert summary.hit_rate==1/3 and summary.games_without_usable_scores==1
    assert all(g.reference_spread.line is None for g in result.data.observations)
    no_line=research(dataset,matchup_id=matchup,market='SPREAD')
    assert no_line.data.summary.hit_rate is None and no_line.data.summary.cover_count is None
    assert all(g.outcome=='UNDETERMINED' for g in no_line.data.observations)


@pytest.mark.parametrize('market',['SPREAD','MONEYLINE'])
@pytest.mark.parametrize('season,stage',[(2024,'REG'),(2025,'POST'),(2026,'REG')])
def test_scope_cutoff_eligibility_read_only_and_unavailable(dataset,market,season,stage):
    session,tables,team,opponent,stranger,add=dataset
    early=add(1,season=season,stage=stage,scores=(24,14))[0]
    add(2,season=season,stage=stage,scores=(99,99),accepted=False)
    add(3,season=season,stage=stage,scores=(99,99),reciprocal=False)
    add(4,season=season,stage=stage,scores=(99,99),opponent_id=stranger)
    when=datetime(2028,1,1,tzinfo=timezone.utc)
    matchup=add(5,season=season,stage=stage,kickoff=when,scores=(10,20))[0]
    add(6,season=season,stage=stage,kickoff=when);add(7,season=season,stage=stage,kickoff=when+timedelta(days=1))
    unknown=add(8,season=season,stage=stage,dated=False)[0]
    before={m:[dict(r) for r in session.execute(select(t)).mappings()] for m,t in tables.items()}
    statements=[]
    def capture(connection,cursor,statement,params,context,many):statements.append(statement)
    event.listen(session.bind,'before_cursor_execute',capture)
    try:result=research(dataset,matchup_id=matchup,season=season,season_type=stage,market=market,window='H2H')
    finally:event.remove(session.bind,'before_cursor_execute',capture)
    assert [g.game_id for g in result.data.observations]==[early]
    assert len(statements)==2 and all(q.lstrip().startswith(('SELECT','WITH')) for q in statements)
    assert before=={m:[dict(r) for r in session.execute(select(t)).mappings()] for m,t in tables.items()}
    assert not result.meta.cross_season and not result.meta.completion_before_cutoff_verified
    assert research(dataset,matchup_id=unknown,season=season,season_type=stage,market=market).data.availability=='UNAVAILABLE'


@pytest.mark.parametrize('changes',[{'market':'MONEYLINE','line':'0'},{'market':'SPREAD','side':'UNDER'},{'market':'MONEYLINE','side':'UNDER'},{'market':'GAME_TOTAL','line':'-1'},{'market':'TEAM_TOTAL','line':'-1'},{'market':'SPREAD','line':'-1000001'},{'market':'SPREAD','line':'-3.0000001'}])
def test_invalid_market_inputs(changes):
    with pytest.raises(ValidationError):GameResearchFilters(season=2026,season_type='REG',matchup_id=uuid4(),**changes)


@pytest.mark.parametrize('market',['SPREAD','MONEYLINE'])
def test_margin_empty_all_missing_and_no_fabricated_rate(dataset,market):
    first=dataset[-1](1,scores=(None,14))[0]
    kwargs={'line':'-3'} if market=='SPREAD' else {}
    empty=research(dataset,matchup_id=first,market=market,**kwargs)
    assert empty.data.availability=='EMPTY' and empty.data.summary.hit_rate is None
    assert empty.data.summary.hit_rate_denominator==0 and empty.data.summary.average_margin is None
    unknown=research(dataset,matchup_id=anchor(dataset),market=market,**kwargs)
    assert unknown.data.summary.games_with_usable_scores==0 and unknown.data.summary.games_without_usable_scores==1
    assert unknown.data.summary.outcomes_unavailable_reason=='no_usable_scores'
    assert unknown.data.observations[0].outcome=='UNDETERMINED'
