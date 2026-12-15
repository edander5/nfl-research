"""Original read-only full-game research over the shared accepted history sample."""
from decimal import Decimal

from app.schemas.game_research import (GameResearchResponse, GameTotalResearch, GameTotalSummary,
    HistoricalSpreadReference, MarginObservation, MarginSummary, SpreadResearch, MoneylineResearch,
    PUNT_MARKETS, PuntObservation, PuntResearch, PuntSummary,
    GameTotalObservation, TeamTotalObservation, TeamTotalSummary, TeamTotalResearch, GameResearchMeta, HistoricalTotalReference, ReferenceTotalProvenance)
from app.services.markets import compare, number, source_record_error
from app.services.team_stats import TeamStatsService, validate_matchup, view


def total_outcome(points, line):
    if points is None or line is None:
        return 'UNDETERMINED'
    return {'WIN': 'OVER', 'LOSS': 'UNDER', 'PUSH': 'PUSH'}[compare(Decimal(points)-line)]


def reference_total(row, points):
    expected = dict(game_id=row['reference_source_game_id'], away_team=row['reference_away_team'],
                    home_team=row['reference_home_team'], season=str(row['reference_season']))
    problem = source_record_error(row['reference_raw_record'], expected, row['reference_record_sha256'])
    if problem:
        return HistoricalTotalReference(unavailable_reason=problem)
    warnings = []
    line = number(row['reference_raw_record'], 'total_line', warnings)
    provenance = ReferenceTotalProvenance(artifact_id=row['reference_artifact_id'],
        artifact_sha256=row['reference_artifact_sha256'], source_record_sha256=row['reference_record_sha256'],
        artifact_retrieved_at=row['reference_retrieved_at'], artifact_recorded_at=row['reference_recorded_at'],
        origin_status=row['reference_origin_status'], source_url=row['reference_source_url'],
        license_url=row['reference_license_url'], attribution=row['reference_attribution'])
    return HistoricalTotalReference(line=line, outcome=total_outcome(points, line), provenance=provenance,
        warnings=warnings, unavailable_reason=('invalid_total_line' if warnings else 'total_line_unavailable') if line is None else None)


def margin_outcome(margin, line=None, *, moneyline=False):
    if margin is None or not moneyline and line is None:
        return 'UNDETERMINED'
    result = compare(Decimal(margin) + (Decimal(0) if moneyline else line))
    return ({'WIN':'WIN', 'LOSS':'LOSS', 'PUSH':'TIE'} if moneyline else
            {'WIN':'COVER', 'LOSS':'FAIL', 'PUSH':'PUSH'})[result]


def reference_spread(row, margin):
    # Same original-record identity/hash validation and home sign as existing markets.
    expected = dict(game_id=row['reference_source_game_id'], away_team=row['reference_away_team'],
                    home_team=row['reference_home_team'], season=str(row['reference_season']))
    problem = source_record_error(row['reference_raw_record'], expected, row['reference_record_sha256'])
    if problem:
        return HistoricalSpreadReference(unavailable_reason=problem)
    warnings = []
    line = number(row['reference_raw_record'], 'spread_line', warnings)
    if line is not None and row['side'] == 'HOME':
        line = -line
    # Provenance is independent of whether a total line exists in the source record.
    provenance = reference_total(row, None).provenance
    return HistoricalSpreadReference(line=line, outcome=margin_outcome(margin,line), provenance=provenance,
        warnings=warnings, unavailable_reason=('invalid_spread_line' if warnings else 'spread_line_unavailable') if line is None else None)


class GameResearchService(TeamStatsService):
    def research(self, team_id, filters):
        team = self.require_team(team_id)
        meta, rows = self.repository.research(team_id, filters)
        validate_matchup(meta, team_id, filters)
        reason = None
        if meta['matchup_scheduled_kickoff_utc'] is None:
            reason = 'matchup_kickoff_unknown'
        elif filters.window == 'H2H' and meta['matchup_opponent_id'] is None:
            reason = 'opponent_identity_unknown'
        elif not rows:
            reason = 'no_h2h_games' if filters.window == 'H2H' else 'no_eligible_games'
        team_total = filters.market == 'TEAM_TOTAL'
        margin_market = filters.market in ('SPREAD', 'MONEYLINE')
        moneyline = filters.market == 'MONEYLINE'
        punt_market = filters.market in PUNT_MARKETS
        observations, values = [], []
        for row in rows:
            record = view(row)
            own, other = record.reported_points_scored, record.reported_points_allowed
            combined = own+other if own is not None and other is not None else None
            if punt_market:
                own_punts, other_punts = row['team_punt_attempts'], row['opponent_punt_attempts']
                value = own_punts
                if filters.market == 'TOTAL_GAME_PUNTS':
                    value = own_punts + other_punts if own_punts is not None and other_punts is not None else None
                if value is not None:
                    values.append(value)
                observations.append(PuntObservation(**record.model_dump(), combined_points=combined,
                    scores_available=combined is not None, team_punt_attempts=own_punts,
                    opponent_punt_attempts=other_punts, punt_count=value, outcome=total_outcome(value, filters.line),
                    outcome_unavailable_reason=('punts_unavailable' if value is None else
                                                'threshold_required' if filters.line is None else None),
                    reference_total=HistoricalTotalReference(unavailable_reason='not_applicable')))
                continue
            margin = own-other if own is not None and other is not None else None
            points = margin if margin_market else own if team_total else combined
            if points is not None:
                values.append(points)
            observation_model = MarginObservation if margin_market else TeamTotalObservation if team_total else GameTotalObservation
            observations.append(observation_model(**record.model_dump(), combined_points=combined,
                **({'scoring_margin': margin, 'reference_spread': reference_spread(row,margin) if not moneyline else HistoricalSpreadReference(unavailable_reason='not_applicable')} if margin_market else {'team_points': own} if team_total else {}),
                scores_available=points is not None, outcome=margin_outcome(points,filters.line,moneyline=moneyline) if margin_market else total_outcome(points, filters.line),
                outcome_unavailable_reason=('scores_unavailable' if points is None else
                                            'threshold_required' if filters.line is None and not moneyline else None),
                reference_total=(HistoricalTotalReference(unavailable_reason='team_total_reference_unavailable')
                                 if team_total else HistoricalTotalReference(unavailable_reason='not_applicable') if margin_market else reference_total(row, points))))
        count = len(observations)
        usable = len(values)
        counts = {side: sum(game.outcome == side for game in observations) for side in ('OVER', 'UNDER', 'PUSH', 'WIN', 'LOSS', 'TIE', 'COVER', 'FAIL')}
        threshold = filters.line is not None or moneyline
        numerator = counts['WIN' if moneyline else 'COVER' if margin_market else filters.side] if threshold else None
        reference_count = sum((game.reference_spread.line if margin_market else game.reference_total.line) is not None for game in observations)
        complete = filters.game_limit is None or count == filters.game_limit
        unavailable = reason in ('matchup_kickoff_unknown', 'opponent_identity_unknown')
        availability = ('UNAVAILABLE' if unavailable else 'EMPTY' if count == 0 else
                        'PARTIAL' if not complete or usable < count or
                        (not moneyline and not punt_market and reference_count < count) else 'AVAILABLE')
        summary_model = PuntSummary if punt_market else MarginSummary if margin_market else TeamTotalSummary if team_total else GameTotalSummary
        average = sum(values)/usable if usable else None
        if punt_market:
            summary_fields = dict(average_punt_count=average, games_with_usable_punt_counts=usable,
                                  games_without_usable_punt_counts=count-usable)
        elif margin_market:
            summary_fields = dict(average_margin=average,
                win_count=counts['WIN'] if moneyline else None,
                loss_count=counts['LOSS'] if moneyline else None,
                tie_count=counts['TIE'] if moneyline else None,
                cover_count=counts['COVER'] if threshold and not moneyline else None,
                fail_count=counts['FAIL'] if threshold and not moneyline else None,
                hit_rate_denominator_policy='usable_scores_including_ties' if moneyline else 'usable_scores_including_pushes')
        else:
            summary_fields = {'average_team_points' if team_total else 'average_combined_points': average}
        scored = sum(game.scores_available for game in observations)
        summary = summary_model(eligible_game_count=count, games_with_usable_scores=scored,
            games_without_usable_scores=count-scored, **summary_fields,
            over_count=counts['OVER'] if threshold and not margin_market else None, under_count=counts['UNDER'] if threshold and not margin_market else None,
            push_count=counts['PUSH'] if threshold and not moneyline else None, hit_rate=numerator/usable if threshold and usable else None,
            hit_rate_numerator=numerator, hit_rate_denominator=usable if threshold else None,
            outcomes_unavailable_reason='threshold_required' if not threshold else
                ('no_usable_punt_counts' if punt_market else 'no_usable_scores') if not usable else None)
        market_fields = {'market': filters.market} if punt_market else {}
        research_model = PuntResearch if punt_market else MoneylineResearch if moneyline else SpreadResearch if margin_market else TeamTotalResearch if team_total else GameTotalResearch
        return GameResearchResponse(data=research_model(team=team, season=filters.season,
            season_type=filters.season_type, matchup_id=filters.matchup_id, opponent_id=meta['matchup_opponent_id'],
            window=filters.window, requested_game_count=filters.game_limit, line=filters.line,
            threshold_origin='MANUAL' if filters.line is not None else None, side=filters.side, availability=availability,
            observations=observations, summary=summary, **market_fields), meta=GameResearchMeta(
                cutoff_utc=meta['matchup_scheduled_kickoff_utc'], unavailable_reason=reason,
                **({
                    'score_semantics': 'Team Punts uses the selected team count. Total Game Punts requires both counts from the same accepted pair. The metric uses nflverse pt_att, which excludes blocked punts classified in pt_blocked. Missing counts remain unavailable.',
                    'threshold_semantics': 'Manual Decimal line compares punt counts. Hit rate is selected-side hits divided by games with usable punt counts, including pushes. No line or no usable punt counts means unavailable rate.',
                    'reference_semantics': 'Historical punt lines are unavailable. Manual lines are hypothetical research thresholds.',
                } if punt_market else {
                    'score_semantics': 'Scoring margin is selected-team points minus opponent points, requiring both reported scores. UNKNOWN and unverified finality remain explicit.',
                    'threshold_semantics': ('Descriptive WIN/LOSS/TIE by score margin. Win rate = wins / usable score pairs, including ties; not sportsbook settlement, prices or implied probability.' if moneyline else 'Selected-team signed handicap: COVER when margin + Decimal handicap > 0, FAIL when < 0, PUSH on equality. Hit rate = covers / usable score pairs, including pushes; no line means unavailable ATS outcomes. Margin chart threshold is the negative of the handicap.'),
                    'reference_semantics': 'No moneyline prices are supplied. Spread references use existing identity/hash-validated nflverse orientation (raw spread for away, negated for home); unknown bookmaker/publication timing, never verified closing odds.',
                } if margin_market else {
                    'score_semantics': 'Team points are selected-team source-reported points scored. Opponent score is not required for this metric. Missing team scores remain unavailable; UNKNOWN and unverified finality are preserved.',
                    'threshold_semantics': 'Manual Decimal threshold: OVER when selected-team points > line, UNDER when < line, PUSH on equality. Hit rate is selected-side hits / usable team-score observations, including pushes. No line or no usable scores means unavailable rate, not a prediction.',
                    'reference_semantics': 'Team-total sportsbook reference lines are unavailable. No implied team totals are derived from spreads or game totals. Manual thresholds are research inputs, not sportsbook offers.',
                } if team_total else {}),
                available_eligible_games=meta['eligible_count'], accepted_games_in_scope=meta['accepted_count'],
                excluded_unknown_kickoff_games=meta['unknown_kickoff_count'],
                excluded_at_or_after_matchup_games=(meta['accepted_count']-meta['unknown_kickoff_count']-meta['eligible_count']
                                                    if not unavailable else 0),
                scheduled_games_in_scope=meta['scheduled_count'],
                scheduled_games_without_accepted_statistics=meta['scheduled_count']-meta['eligible_count'],
                selected_unknown_status_games=sum(game.status == 'UNKNOWN' for game in observations),
                selected_unverified_score_games=sum(game.score_finality != 'CONFIRMED_FINAL' for game in observations),
                games_with_reference_total=0 if margin_market else reference_count,
                games_without_reference_total=0 if punt_market else count if margin_market else count-reference_count,
                **({'games_with_reference_spread': reference_count, 'games_without_reference_spread': count-reference_count} if margin_market else {}),
                window_complete=complete and count > 0, scores_complete=count > 0 and scored == count,
                references_complete=count > 0 and (moneyline or (not punt_market and reference_count == count))))
