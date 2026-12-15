"""Review punt counts from the original archives of previously accepted team-stat revisions."""
import csv
import io
from collections import defaultdict
from uuid import UUID

from sqlalchemy import insert, select

from app.models.team_stats import TeamGamePuntRevision
from ingestion.team_stats.candidate import StatsRejected, fingerprint, require
from ingestion.team_stats.source import SEASONS
from ingestion.team_stats.storage import inspect, read_stored_archive, validate_stored_pair
from ingestion.team_stats.validation import punt_attempts


def archived_rows(artifact, season, lines):
    data = read_stored_archive(artifact, season)
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
        require(reader.fieldnames and len(reader.fieldnames) == len(set(reader.fieldnames)), 'invalid_archive_headers')
        retained = {}
        for raw in reader:
            if reader.line_num in lines:
                require(None not in raw and None not in raw.values(), 'invalid_archive_row_width')
                retained[reader.line_num] = raw
        return retained
    except (UnicodeError, csv.Error):
        raise StatsRejected('invalid_archive_csv') from None


def verified_count(raw, row, game, aliases):
    require(raw is not None and raw == row.raw_source_record, 'archive_source_row_mismatch')
    require(raw.get('season') == str(game.season) and raw.get('season_type') == game.season_type
            and raw.get('game_id', game.source_game_id) == game.source_game_id
            and aliases.get(raw.get('team')) == str(row.team_id)
            and aliases.get(raw.get('opponent_team')) == str(row.opponent_team_id)
            and row.side == ('HOME' if row.team_id == game.home_team_id else 'AWAY')
            and row.game_id == game.id, 'archive_source_identity_mismatch')
    try:
        week = int(raw['week'])
    except (KeyError, TypeError, ValueError):
        raise StatsRejected('archive_source_identity_mismatch') from None
    require(week == game.week, 'archive_source_identity_mismatch')
    try:
        return punt_attempts(raw.get('pt_att'))
    except ValueError:
        raise StatsRejected('invalid_punt_attempts') from None


def plan_punt_backfill(session):
    state = inspect(session, verify_selected_archives=False)
    accepted_ids = {str(event.after_pair_id) for events in state['history'].values() for event in events}
    existing = {(str(row.pair_id), str(row.team_id)): row.punt_attempts
                for row in session.scalars(select(TeamGamePuntRevision))}
    coverage = {str(year): {stage: dict(pair_revisions=0, team_revisions=0, inserts=0, unchanged=0,
                                       unavailable=0, blocked=0)
                            for stage in ('REG', 'POST')} for year in SEASONS}
    plan = dict(operation='PUNT_BACKFILL', version=1, baseline_sha256=state['baseline_sha256'],
                coverage=coverage, inserts=[], already_present=[], gaps=[], blockers=[])
    groups = defaultdict(list)
    for pair_id in sorted(accepted_ids):
        pair = state['pairs'].get(pair_id)
        game = state['games'].get(str(pair.game_id)) if pair else None
        if game is None:
            plan['blockers'].append(dict(pair_id=pair_id, code='missing_stored_pair_or_game'))
        elif game.season in SEASONS:
            groups[(str(pair.source_artifact_id), game.season)].append((pair_id, game))

    for (artifact_id, season), pairs in sorted(groups.items()):
        artifact = state['artifacts'].get(artifact_id)
        try:
            require(artifact is not None, 'stored_provenance_invalid')
            lines = {row.source_line for pair_id, _ in pairs for row in state['rows'].get(pair_id, [])}
            archived = archived_rows(artifact, season, lines)
            archive_error = None
        except StatsRejected as exc:
            archive_error = str(exc)
            archived = {}

        for pair_id, game in pairs:
            counts = coverage[str(season)][game.season_type]
            counts['pair_revisions'] += 1
            counts['team_revisions'] += 2
            context = dict(pair_id=pair_id, game_id=str(game.id), source_game_id=game.source_game_id,
                           season=season, stage=game.season_type, artifact_id=artifact_id)
            try:
                require(archive_error is None, archive_error)
                validate_stored_pair(pair_id, state['games'], state['pairs'], state['rows'],
                                     state['artifacts'], verify_archive=False)
            except StatsRejected as exc:
                plan['blockers'].append(dict(context, code=str(exc)))
                counts['blocked'] += 2
                continue
            for row in sorted(state['rows'][pair_id], key=lambda row: str(row.team_id)):
                evidence = dict(context, team_id=str(row.team_id), source_line=row.source_line,
                                row_sha256=row.source_record_sha256, artifact_sha256=artifact.sha256,
                                pair_sha256=state['pairs'][pair_id].content_sha256)
                current = existing.get((pair_id, str(row.team_id)))
                try:
                    raw = archived.get(row.source_line)
                    count = verified_count(raw, row, game, state['aliases'])
                    require(current is None or current == count, 'punt_count_conflict')
                except StatsRejected as exc:
                    plan['blockers'].append(dict(evidence, code=str(exc), stored_punt_attempts=current))
                    counts['blocked'] += 1
                    continue
                if count is None:
                    code = 'blank_punt_attempts' if 'pt_att' in raw else 'missing_punt_attempts_header'
                    plan['gaps'].append(dict(evidence, code=code))
                    counts['unavailable'] += 1
                elif current is not None:
                    plan['already_present'].append(dict(evidence, punt_attempts=count))
                    counts['unchanged'] += 1
                else:
                    plan['inserts'].append(dict(evidence, punt_attempts=count))
                    counts['inserts'] += 1
    plan['review_token'] = fingerprint(plan)
    return plan


def apply_punt_backfill(session, approval):
    plan = plan_punt_backfill(session)
    require(not plan['blockers'], 'blocked_punt_backfill')
    if not plan['inserts']:
        return dict(outcome='unchanged', plan=plan)
    require(approval == plan['review_token'], 'review_required_or_stale')
    session.execute(insert(TeamGamePuntRevision), [
        dict(pair_id=UUID(row['pair_id']), team_id=UUID(row['team_id']), punt_attempts=row['punt_attempts'])
        for row in plan['inserts']
    ])
    return dict(outcome='backfilled', plan=plan)
