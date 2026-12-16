"""Guarded identity admission against the disposable synthetic PostgreSQL fixture."""
import ipaddress
import json
import sys
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.db.roles import scram_verifier
from app.models import Game, Team, TeamAlias
from app.models.team_stats import TeamGameStatRevision, TeamStatsAccepted, TeamStatsBatch, TeamStatsPair
from offline import player_identity_apply as writer_module
from offline import player_identity_development as development
from offline.player_admission import REGISTRY_URL, plan
from offline.player_candidates import digest
from offline.player_identities import fingerprint, read_snapshot
from offline.player_identity_apply import (
    DATABASE, OPERATION, WEEKLY_RIGHTS_FIELDS, WRITER, WRITE_VERSION, apply, approval_token, main, write_proposal,
)
from test_offline_player_stats import GAME, GSIS, game, player
from test_player_candidates import Setup
from test_player_stats_schema import HASH, artifact, insert

OTHER = '00-0030002'
WEEKLY_KEYS = ('00-0030003', '00-0030004')
SECOND_GAME = '2026_02_ARI_BUF'
ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = 'a' * 64
WRITER_PASSWORD = 'SYNTHETIC_WRITER_PASSWORD_123456789'
API_PASSWORD = 'SYNTHETIC_API_PASSWORD_123456789'
PRESERVED_TABLES = ('games', 'teams', 'team_aliases', 'team_stats_accepted', 'team_stats_pairs',
                    'team_stats_batches', 'team_game_stat_revisions', 'team_stats_selection_events',
                    'player_stats_batches', 'player_game_stat_revisions', 'player_game_stats_accepted',
                    'player_game_stat_selection_events')


@pytest.fixture(scope='module')
def engines(pg_engine):
    with pg_engine.begin() as connection:
        verifier = scram_verifier(WRITER_PASSWORD)
        connection.exec_driver_sql(f"CREATE ROLE {WRITER} LOGIN NOINHERIT PASSWORD '{verifier}'")
        connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
        if connection.exec_driver_sql("SELECT to_regclass('public.player_identity_export_v1')").scalar() is None:
            connection.exec_driver_sql((ROOT / 'offline/player_read_projections.sql').read_text())
        connection.exec_driver_sql(f"""
            GRANT USAGE ON SCHEMA public TO {WRITER};
            GRANT SELECT (id, code, name) ON public.teams TO {WRITER};
            GRANT SELECT (provider, source_team_code, team_id) ON public.team_aliases TO {WRITER};
            GRANT SELECT (id, provider, source_game_id, season, season_type, week, home_team_id,
                          away_team_id, scheduled_kickoff_utc, status, source_artifact_id,
                          source_record_sha256, external_ids) ON public.games TO {WRITER};
            GRANT SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1 TO {WRITER};
            GRANT SELECT (id, provider, artifact_path, sha256, provenance_notes)
                ON public.source_artifacts TO {WRITER};
            GRANT EXECUTE ON FUNCTION public.player_stats_check_artifact(uuid, text) TO {WRITER};
            GRANT INSERT (id, provider, artifact_path, sha256, byte_size, documented_source_url,
                          license_url, attribution) ON public.source_artifacts TO {WRITER};
            GRANT INSERT (id) ON public.players TO {WRITER};
            GRANT INSERT (namespace, external_id, player_id, source_artifact_id, source_line,
                          source_record_sha256, source_type, review_sha256, manifest_sha256,
                          approval_sha256) ON public.player_identifiers TO {WRITER};
        """)
        home, away = uuid4(), uuid4()
        for team_id, code in ((home, 'BUF'), (away, 'ARI')):
            insert(connection, Team, id=team_id, code=code, name=code)
            insert(connection, TeamAlias, provider='nflverse', source_team_code=code, team_id=team_id)
        source = artifact(connection, 'schedule')
        game_id, pair, batch = uuid4(), uuid4(), uuid4()
        insert(connection, Game, id=game_id, provider='nflverse', source_game_id=GAME,
               season=2026, season_type='REG', game_type='REG', week=1,
               home_team_id=home, away_team_id=away, source_home_team='BUF', source_away_team='ARI',
               source_artifact_id=source, source_record_sha256=HASH,
               reported_home_score=20, reported_away_score=14)
        insert(connection, Game, id=uuid4(), provider='nflverse', source_game_id=SECOND_GAME,
               season=2026, season_type='REG', game_type='REG', week=2,
               home_team_id=home, away_team_id=away, source_home_team='BUF', source_away_team='ARI',
               source_artifact_id=source, source_record_sha256=HASH,
               reported_home_score=20, reported_away_score=14)
        insert(connection, TeamStatsBatch, id=batch, kind='IMPORT', candidate_sha256=HASH,
               review_token=HASH, evidence={})
        insert(connection, TeamStatsPair, id=pair, game_id=game_id, home_team_id=home, away_team_id=away,
               batch_id=batch, source_artifact_id=source,
               definition_version='net_pass_negative_sacks_v1', content_sha256=HASH)
        for side, team, opponent in (('HOME', home, away), ('AWAY', away, home)):
            insert(connection, TeamGameStatRevision, pair_id=pair, side=side, team_id=team,
                   opponent_team_id=opponent, game_id=game_id, gross_passing_yards=10,
                   net_passing_yards=9, original_sack_yards=-1, rushing_yards=0,
                   source_record_sha256=HASH, source_line=2, raw_source_record={})
        insert(connection, TeamStatsAccepted, game_id=game_id, pair_id=pair, batch_id=batch, generation=1)
    writer = create_engine(pg_engine.url.set(username=WRITER, password=WRITER_PASSWORD), hide_parameters=True)
    api = create_engine(pg_engine.url.set(username='nfl_api', password=API_PASSWORD), hide_parameters=True)
    try:
        yield writer, api
    finally:
        writer.dispose()
        api.dispose()


def exported(api):
    with api.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        connection.exec_driver_sql('SET TRANSACTION READ ONLY')
        return read_snapshot(connection, [2026])


def bundle(root, api, *, duplicate=False, weekly=False, keys=None):
    if keys is None:
        keys = WEEKLY_KEYS if weekly else (GSIS, OTHER)
    rows = [player(player_id=key, player_display_name=f'Synthetic {index}',
                   position='WR', position_group='WR')
            for index, key in enumerate(keys, 2)]
    if weekly:
        rows += [{**row, 'game_id': SECOND_GAME, 'week': '2'} for row in rows]
        if duplicate:
            rows.append(rows[0])
    setup = Setup(root, rows=rows)
    if weekly:
        setup.f.csv(setup.schedule.name, [game(), game(game_id=SECOND_GAME, week='2')], 'schedule')
    setup.ids.write_text(json.dumps(exported(api)))
    selected = root / 'allowlist.json'
    selected.write_text(json.dumps(keys))
    rows = [dict(gsis_id=key, display_name=f'Synthetic {index}', original_source_line=str(index),
                 original_record_sha256=HASH) for index, key in enumerate([GSIS, OTHER], 2)]
    if duplicate and not weekly:
        rows.append({**rows[0], 'original_source_line': '4'})
    setup.f.csv(setup.players.name, rows, 'players_gsis_extract')
    setup.f.manifest['files'][setup.players.name].update(
        url=REGISTRY_URL, allowlist_sha256=digest(selected.read_bytes()),
        original_registry=dict(url=REGISTRY_URL, bytes=500, sha256=ORIGINAL),
        rights_review=dict(scope='private_extract_creation_and_retention', reference='synthetic fixture'))
    setup.save_manifest()
    manifest_pin, identities_pin = (digest(path.read_bytes()) for path in (setup.manifest, setup.ids))

    def rebuild():
        return plan([setup.stats], setup.schedule, None if weekly else setup.players, setup.manifest,
                    manifest_pin, setup.ids, identities_pin, selected, seasons=[2026],
                    registry_source_sha256=None if weekly else ORIGINAL, weekly_only=weekly)

    return setup, rebuild, rebuild()


def approval(root, report, omit=None, *, rights_fields=WEEKLY_RIGHTS_FIELDS, overrides=None):
    proposal_sha256 = fingerprint(write_proposal(report))
    result = {
        'version': WRITE_VERSION, 'database': DATABASE, 'operation': OPERATION,
        'review_sha256': report['review_sha256'], 'write_proposal_sha256': proposal_sha256,
        'policy': dict(approved=True, reference='synthetic policy', scope='registry_extract_identity_admission'),
        'source_rights': dict(approved=True, reference='synthetic rights',
                              scope='private_identity_admission_and_retention',
                              manifest_sha256=report['manifest_sha256']),
    }
    if report.get('identity_evidence_mode') == 'weekly_only':
        result['policy']['scope'] = 'weekly_only_identity_admission'
        result['source_rights'].update(scope='private_weekly_identity_admission_and_retention',
                                       fields=rights_fields)
    if omit:
        del result[omit]
    if overrides:
        result.update(overrides)
    path = root / 'approval.json'
    path.write_text(json.dumps(result))
    pin = digest(path.read_bytes())
    return path, pin, approval_token(pin, report['review_sha256'], proposal_sha256)


def contents(pg_engine, tables):
    with pg_engine.connect() as connection:
        return {table: connection.execute(text(
            f'SELECT to_jsonb(t) FROM public.{table} t ORDER BY to_jsonb(t)::text')).all() for table in tables}


@pytest.mark.parametrize('weekly', [False, True])
def test_guarded_admission_rejects_invalid_authority_and_inputs(engines, tmp_path, weekly):
    _, rebuild, report = bundle(tmp_path, engines[1], weekly=weekly)
    journal = tmp_path / 'journal'
    path, pin, _ = approval(tmp_path, report)
    for token in ('wrong', ''):
        with pytest.raises(ValueError, match='approval_token_mismatch'):
            apply(*engines, rebuild, report, path, pin, token, journal)
    for field in ('source_rights', 'policy'):
        with pytest.raises(ValueError, match=field + '_approval_required'):
            apply(*engines, rebuild, report, *approval(tmp_path, report, omit=field), journal)
    with pytest.raises(ValueError, match='write_proposal_mismatch'):
        apply(*engines, rebuild, report, *approval(tmp_path, report, omit='write_proposal_sha256'), journal)
    with pytest.raises(ValueError, match='write_proposal_mismatch'):
        apply(*engines, rebuild, report, *approval(
            tmp_path, report, overrides={'write_proposal_sha256': HASH}), journal)
    with pytest.raises(ValueError, match='approval_scope_mismatch'):
        apply(*engines, rebuild, report, *approval(tmp_path, report, overrides={'version': 1}), journal)
    if weekly:
        with pytest.raises(ValueError, match='weekly_field_rights_required'):
            apply(*engines, rebuild, report, *approval(tmp_path, report, rights_fields=['player_id']), journal)
    setup, rebuild, report = bundle(tmp_path, engines[1], duplicate=True, weekly=weekly)
    assert report['cohort'][0]['classification'] == 'conflicting_or_ambiguous'
    with pytest.raises(ValueError, match='all_new_unambiguous'):
        apply(*engines, rebuild, report, *approval(tmp_path, report), journal)
    setup.stats.write_bytes(setup.stats.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='review_changed'):
        apply(*engines, rebuild, report, *approval(tmp_path, report), journal)
    assert not journal.exists()


@pytest.mark.parametrize('weekly', [False, True])
def test_atomic_apply_verifies_and_rejects_retries(pg_engine, engines, tmp_path, monkeypatch, capsys, weekly):
    setup, rebuild, report = bundle(tmp_path, engines[1], weekly=weekly)
    authorization = approval(tmp_path, report)
    journal = tmp_path / 'journal'
    before = contents(pg_engine, PRESERVED_TABLES)
    untouched = contents(pg_engine, ('players', 'player_identifiers', 'source_artifacts'))
    assert before['team_stats_accepted']
    second_key = report['proposed_gsis_ids'][1]
    with pg_engine.begin() as connection:
        connection.exec_driver_sql(f"""
            ALTER TABLE public.player_identifiers ADD CONSTRAINT synthetic_fail_second
            CHECK (external_id <> '{second_key}') NOT VALID
        """)
    try:
        with pytest.raises(IntegrityError) as failure:
            apply(*engines, rebuild, report, *authorization, journal)
        assert failure.value.orig.diag.constraint_name == 'synthetic_fail_second'
        assert contents(pg_engine, tuple(untouched)) == untouched
        assert (journal / 'pending.json').is_file() and not (journal / 'verified.json').exists()
    finally:
        with pg_engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE public.player_identifiers DROP CONSTRAINT synthetic_fail_second')

    with pytest.raises(ValueError, match='journal_exists'):
        apply(*engines, rebuild, report, *authorization, journal)
    retry = tmp_path / 'reconciled-retry'
    review_path = tmp_path / 'plan.json'
    review_path.write_text(json.dumps(report))
    path, pin, token = authorization
    params = ['--review', str(review_path), '--approval', str(path), '--approval-sha256', pin]
    assert main(['token', *params]) == 0
    assert capsys.readouterr().out.strip() == token
    monkeypatch.setenv('NFL_IDENTITY_TEST_WRITER_URL', engines[0].url.render_as_string(hide_password=False))
    monkeypatch.setenv('NFL_IDENTITY_TEST_API_PASSWORD', API_PASSWORD)
    monkeypatch.setattr('sys.stdin', StringIO(token + '\n'))
    mode = ['--weekly-only'] if weekly else ['--players', str(setup.players), '--registry-source-sha256', ORIGINAL]
    assert main(['apply', *params, *mode, '--stats', str(setup.stats), '--schedule', str(setup.schedule),
                 '--manifest', str(setup.manifest),
                 '--identities', str(setup.ids), '--allowlist', str(tmp_path / 'allowlist.json'),
                 '--journal', str(retry)]) == 0
    receipt = json.loads((retry / 'verified.json').read_bytes())
    mappings = receipt['mappings']
    assert len(mappings) == 2 and all(UUID(row['player_id']).version == 4 for row in mappings)
    assert [row['external_id'] for row in mappings] == report['proposed_gsis_ids']
    assert all(row['namespace'] == 'gsis' for row in mappings)
    assert len({row['player_id'] for row in mappings}) == len(mappings)
    player_ids = {row['player_id'] for row in mappings}
    players = [row for row, in contents(pg_engine, ('players',))['players'] if row['id'] in player_ids]
    assert len(players) == len(mappings) and all(row['display_name'] is None for row in players)
    assert receipt['write_proposal_sha256'] == fingerprint(write_proposal(report))
    for directory, filename in ((journal, 'pending.json'), (retry, 'pending.json'), (retry, 'verified.json')):
        path = directory / filename
        assert directory.stat().st_mode & 0o777 == 0o700
        assert path.stat().st_mode & 0o777 == 0o600
        journal_bytes = path.read_bytes()
        assert all(marker not in journal_bytes for marker in
                   (b'Synthetic 2', b'Synthetic 3', b'T.Player', b'"WR"', b'"name"', b'"display_name"',
                    b'"position"', b'"position_group"', b'"identity_metadata"'))
        assert all(set(row) == {'artifact', 'line', 'row_hash'}
                   for row in json.loads(journal_bytes)['source_rows'].values())
    after = exported(engines[1])
    assert [row for row in after['player_mappings'] if row in mappings] == sorted(
        mappings, key=lambda row: row['player_id'])
    assert after['accepted_player_baseline'] == json.loads(setup.ids.read_bytes())['accepted_player_baseline']
    assert receipt['verified_snapshot_sha256'] == after['snapshot_sha256']
    assert contents(pg_engine, PRESERVED_TABLES) == before
    keys = {row['external_id'] for row in mappings}
    identifier_rows = [row for row, in contents(pg_engine, ('player_identifiers',))['player_identifiers']
                       if row['external_id'] in keys]
    for row in identifier_rows:
        evidence = receipt['source_rows'][row['external_id']]
        entry = next(entry for entry in report['cohort'] if entry['gsis_id'] == row['external_id'])
        anchor = entry['weekly_evidence'][0] if weekly else entry['registry_evidence'][0]
        prefix = '' if weekly else 'original_'
        assert row['source_record_sha256'] == anchor[
            'source_record_sha256' if weekly else 'original_record_sha256']
        assert row['source_line'] == anchor[prefix + 'source_line']
        assert row['source_record_sha256'] == evidence['row_hash']
        assert row['source_line'] == evidence['line']
        assert row['source_artifact_id'] == evidence['artifact']
        assert row['source_type'] == ('weekly' if weekly else 'registry')
        assert row['review_sha256'] == report['review_sha256']
        assert row['manifest_sha256'] == report['manifest_sha256']
        assert row['approval_sha256'] == pin
    with pytest.raises(ValueError, match='stale_canonical_baseline'):
        apply(*engines, rebuild, report, *authorization, tmp_path / 'stale')
    _, fresh, admitted = bundle(tmp_path, engines[1], weekly=weekly)
    assert admitted['counts'] == {'already_admitted': 2}
    with pytest.raises(ValueError, match='all_new_unambiguous'):
        apply(*engines, fresh, admitted, *approval(tmp_path, admitted), tmp_path / 'already-admitted')
    assert exported(engines[1]) == after

    with pytest.raises(IntegrityError) as duplicate:
        with engines[0].begin() as connection:
            connection.execute(text("""
                INSERT INTO public.player_identifiers
                    (namespace, external_id, player_id, source_artifact_id, source_line, source_record_sha256,
                     source_type, review_sha256, manifest_sha256, approval_sha256)
                VALUES ('gsis', :key, :player, :artifact, 2, :row_hash, :type, :review, :manifest, :approval)
            """), {'key': mappings[0]['external_id'], 'player': mappings[1]['player_id'],
                   'artifact': receipt['artifacts'][0]['id'], 'row_hash': HASH,
                   'type': receipt['source_type'], 'review': report['review_sha256'],
                   'manifest': report['manifest_sha256'], 'approval': pin})
    assert duplicate.value.orig.sqlstate == '23505'

    with pg_engine.connect() as connection:
        assert connection.execute(text("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'players'
              AND has_column_privilege(:role, 'public.players', column_name, 'INSERT')
        """), {'role': WRITER}).scalars().all() == ['id']
        for role, table in (('nfl_api', 'players'), ('nfl_ingest', 'player_identifiers'),
                            (WRITER, 'games'), (WRITER, 'team_stats_accepted'),
                            (WRITER, 'player_game_stat_revisions')):
            assert not connection.scalar(text("""
                SELECT has_any_column_privilege(:role, :table, 'INSERT,UPDATE')
                    OR has_table_privilege(:role, :table, 'DELETE,TRUNCATE')
            """), {'role': role, 'table': f'public.{table}'})


def test_development_target_rejects_unknown_and_production():
    for target in ('unknown', 'nfl_research_prod'):
        with pytest.raises(SystemExit) as error:
            main(['token', '--target', target])
        assert error.value.code == 2


def test_development_target_guard(pg_engine, engines, tmp_path, monkeypatch, capsys):
    # Drive the development branch against the existing disposable database and restricted role.
    # The production code's real database, role, review and proposal pins stay fixed.
    monkeypatch.setattr(writer_module, 'DATABASE', 'unit_test_target_unused')
    monkeypatch.setattr(development, 'DATABASE', DATABASE)
    monkeypatch.setattr(development, 'WRITER', WRITER)
    with engines[0].connect() as connection:
        host, port = connection.exec_driver_sql('SELECT host(inet_server_addr()), inet_server_port()').one()
    if host is None or ipaddress.ip_address(host).is_loopback:
        pytest.skip('Development guard coverage requires the disposable container private IPv4 endpoint')
    setup, rebuild, report = bundle(tmp_path, engines[1], weekly=True, keys=('00-0030010', '00-0030011'))
    proposal = fingerprint(write_proposal(report, database=DATABASE, writer=WRITER))
    monkeypatch.setattr(development, 'COHORT_SHA256', report['review_sha256'])
    monkeypatch.setattr(development, 'PROPOSAL_SHA256', proposal)
    target = dict(database=DATABASE, environment='development', compose_project='nfl-research-dev',
                  role=WRITER, host=host, port=port)
    container = {
        'Config': {'Labels': {'com.docker.compose.project': 'nfl-research-dev',
                              'com.docker.compose.service': 'db', 'com.docker.compose.oneoff': 'False'}},
        'State': {'Running': True, 'Health': {'Status': 'healthy'}},
        'NetworkSettings': {'Networks': {'nfl-research-dev_database': {'IPAddress': host}}},
    }

    run_subprocess = development.subprocess.run

    def docker(args, **kwargs):
        if args[1] == 'ps':
            service = 'api' if 'label=com.docker.compose.service=api' in args else 'db'
            return SimpleNamespace(stdout=f'synthetic-{service}\n')
        if args[1] == 'inspect':
            if args[-1] == 'synthetic-db':
                return SimpleNamespace(stdout=json.dumps([container]))
            assert args[-1] == 'synthetic-api'
            api_container = json.loads(json.dumps(container))
            api_container['Id'] = 'synthetic-api'
            api_container['Config']['Labels']['com.docker.compose.service'] = 'api'
            return SimpleNamespace(stdout=json.dumps([api_container]))
        assert args[:4] == ['docker', 'exec', '-i', 'synthetic-api']
        relay = args[6].replace('sys.argv[1], 5432', 'sys.argv[1], int(sys.argv[2])')
        return run_subprocess(
            [sys.executable, '-c', relay, pg_engine.url.host, str(pg_engine.url.port or 5432)], **kwargs
        )

    monkeypatch.setattr(development.subprocess, 'run', docker)
    binding = {key: report[key] for key in ('review_sha256', 'manifest_sha256', 'allowlist_sha256',
                                            'identity_export_sha256', 'canonical_snapshot_sha256')}
    binding.update(write_proposal_sha256=proposal, target=target)
    now = datetime.now(timezone.utc)
    def stamp(offset):
        return (now + timedelta(minutes=offset)).strftime('%Y-%m-%dT%H:%M:%SZ')

    def approval_bundle(journal, *, change=None):
        pins = {}
        details = {
            'policy': {'accepts_single_source_risk': True, 'cohort_size': 2},
            'source_rights': {'review_fields': WEEKLY_RIGHTS_FIELDS, 'durable_identity_fields': ['player_id'],
                              'source_sha256': {source['file']: source['sha256'] for source in report['sources']},
                              'rights_basis': 'Synthetic fixture', 'archive_scope': 'Synthetic files'},
            'provisioning': {'schema_revision': development.SCHEMA, 'accepts_direct_inserts': True},
            'admission': {'cohort_size': 2, 'journal': str(journal)},
        }
        for name, scope in development.SCOPES.items():
            record = dict(version=1, scope=scope, approved=True, binding=binding, approver='Fixture owner',
                          reference='Synthetic decision', valid_from=stamp(-5), expires_at=stamp(5))
            record.update(details[name])
            if name == 'admission':
                record['prior_records'] = dict(pins)
            if change and change[0] == name:
                record.update(change[1])
            raw = json.dumps(record).encode()
            (tmp_path / f'{name}.json').write_bytes(raw)
            pins[name] = digest(raw)
        envelope = dict(version=2, database=DATABASE, operation=OPERATION, target=target,
                        review_sha256=report['review_sha256'], write_proposal_sha256=proposal, records=pins)
        path = tmp_path / 'approval.json'
        path.write_text(json.dumps(envelope))
        pin = digest(path.read_bytes())
        return path, pin, approval_token(pin, report['review_sha256'], proposal, database=DATABASE)

    def run(journal, authority, writer=engines[0], api=engines[1]):
        return apply(writer, api, rebuild, report, *authority, journal, database=DATABASE)

    journal = tmp_path / 'development-journal'
    before = contents(pg_engine, PRESERVED_TABLES)
    for change, reason in [
        (('policy', {'approved': False}), 'development_policy_approval_invalid'),
        (('source_rights', {'review_fields': ['player_id']}), 'development_source_rights_invalid'),
        (('source_rights', {'binding': {**binding, 'manifest_sha256': HASH}}),
         'development_source_rights_approval_invalid'),
        (('provisioning', {'expires_at': stamp(-1)}), 'development_approval_outside_window'),
        (('admission', {'prior_records': {}}), 'development_admission_invalid'),
    ]:
        with pytest.raises(ValueError, match=reason):
            run(journal, approval_bundle(journal, change=change))
    authority = approval_bundle(journal)
    (tmp_path / 'provisioning.json').unlink()
    with pytest.raises(FileNotFoundError):
        run(journal, authority)
    authority = approval_bundle(journal)
    container['Config']['Labels']['com.docker.compose.project'] = 'nfl-research-prod'
    with pytest.raises(ValueError, match='development_compose_identity_mismatch'):
        run(journal, authority)
    container['Config']['Labels']['com.docker.compose.project'] = 'nfl-research-dev'
    wrong_api = create_engine(engines[1].url.set(database='postgres'), hide_parameters=True)
    try:
        with pytest.raises(ValueError, match='development_api_identity_mismatch'):
            run(journal, authority, api=wrong_api)
    finally:
        wrong_api.dispose()
    assert not journal.exists()

    with pg_engine.begin() as connection:
        connection.exec_driver_sql(f'REVOKE INSERT (id) ON public.players FROM {WRITER}')
    untouched = contents(pg_engine, ('players', 'player_identifiers', 'source_artifacts'))
    try:
        with pytest.raises(ProgrammingError) as denied:
            run(journal, authority)
        assert denied.value.orig.sqlstate == '42501'
        assert contents(pg_engine, tuple(untouched)) == untouched
        assert (journal / 'pending.json').is_file() and not (journal / 'verified.json').exists()
    finally:
        with pg_engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT INSERT (id) ON public.players TO {WRITER}')
    with pytest.raises(ValueError, match='journal_exists'):
        run(journal, authority)

    retry = tmp_path / 'approved-retry'
    authorization = approval_bundle(retry)
    review_path = tmp_path / 'development-plan.json'
    review_path.write_text(json.dumps(report))
    path, pin, token = authorization
    params = ['--target', DATABASE, '--review', str(review_path), '--approval', str(path),
              '--approval-sha256', pin, '--journal', str(retry)]
    assert main(['token', *params]) == 0
    assert capsys.readouterr().out.strip() == token
    with pytest.raises(SystemExit) as implicit:
        main(['token', *params[2:]])
    assert implicit.value.code == 2
    inputs = ['--weekly-only', '--stats', str(setup.stats), '--schedule', str(setup.schedule),
              '--manifest', str(setup.manifest), '--identities', str(setup.ids),
              '--allowlist', str(tmp_path / 'allowlist.json')]
    monkeypatch.setenv('NFL_IDENTITY_DEV_WRITER_URL',
                       engines[0].url.set(database='postgres').render_as_string(hide_password=False))
    with pytest.raises(SystemExit) as mismatched_url:
        main(['apply', *params, *inputs])
    assert mismatched_url.value.code == 2 and not retry.exists()
    monkeypatch.setenv('NFL_IDENTITY_DEV_WRITER_URL',
                       engines[0].url.set(host=host, port=port).render_as_string(hide_password=False))
    monkeypatch.setenv('NFL_IDENTITY_DEV_API_PASSWORD', API_PASSWORD)
    monkeypatch.setattr('sys.stdin', StringIO(token + '\n'))
    assert main(['apply', *params, *inputs, '--compose-transport']) == 0
    receipt = json.loads((retry / 'verified.json').read_bytes())
    assert receipt['target'] == target and set(receipt['approval_records']) == set(development.SCOPES)
    assert [row['external_id'] for row in receipt['mappings']] == report['proposed_gsis_ids']
    assert contents(pg_engine, PRESERVED_TABLES) == before
    stale = tmp_path / 'stale'
    with pytest.raises(ValueError, match='stale_canonical_baseline'):
        run(stale, approval_bundle(stale))
    assert not stale.exists()
