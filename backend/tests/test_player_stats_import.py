"""Exercise the guarded importer using only synthetic inputs and disposable PostgreSQL."""
import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
from io import StringIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.db.roles import provision, scram_verifier
from app.main import create_app
from app.models import (
    Game, Player, PlayerIdentifier, Team, TeamAlias, TeamGameStatRevision, TeamStatsAccepted,
    TeamStatsBatch, TeamStatsPair,
)
from ingestion.player_stats.__main__ import main
from ingestion.player_stats.approval import authorize
from ingestion.player_stats.planning import (
    DATABASE, DEV_PROVISION_SCOPE, DEV_SOURCE_SCOPE, DEV_WRITER, OPERATION, SOURCE_SCOPE, WRITER, build, target,
)
from ingestion.player_stats.storage import apply
from ingestion.validation import record_hash
from offline import player_identity_development as development
from offline.player_candidates import digest
from offline.player_identities import fingerprint, read_snapshot
from test_offline_player_stats import GSIS, game, player
from test_player_candidates import Setup, identity
from test_player_read_projections import ROOT
from test_player_stats_schema import HASH, artifact, insert, reject

FIRST_GAME = '2026_01_LV_KC'
SECOND_GAME = '2026_02_LV_KC'
UNRECORDED_GAME = '2026_03_LV_KC'
IMPORT_GSIS = '00-0099998'
WRITER_PASSWORD = 'SYNTHETIC_STATS_WRITER_PASSWORD_123456'
API_PASSWORD = 'SYNTHETIC_API_PASSWORD_123456789'
IMPORT_SQL = ROOT / 'ingestion/player_stats'
PUBLISH = 'public.player_stats_publish_import(uuid, uuid, uuid, uuid, integer)'
STATS_TABLES = ('source_artifacts', 'player_stats_batches', 'player_game_stat_revisions',
                'player_game_stats_accepted', 'player_game_stat_selection_events')


def synthetic_files(root, baseline):
    setup = Setup(root, identities=baseline)
    setup.f.manifest['environment'] = 'synthetic_fixture'
    setup.save_manifest()
    return setup


def review(setup, endpoint, **cohort):
    return build([setup.stats], setup.schedule, None if cohort.get('weekly_only') else setup.players, setup.manifest,
                 digest(setup.manifest.read_bytes()), setup.ids, digest(setup.ids.read_bytes()),
                 [2026], endpoint, **cohort)


def save(path, value):
    path.write_text(json.dumps(value, sort_keys=True))
    return digest(path.read_bytes())


def approval_files(root, plan, name, *, approval_edits=None, source_edits=None, provisioning_edits=None):
    binding = {key: plan[key] for key in (
        'target', 'review_sha256', 'cohort_sha256', 'manifest_sha256', 'identity_export_sha256',
        'canonical_snapshot_sha256', 'accepted_baseline_sha256')}
    if 'allowlist_sha256' in plan:
        binding['allowlist_sha256'] = plan['allowlist_sha256']
    now = datetime.now(timezone.utc)
    def stamp(minutes):
        return (now + timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')

    is_dev = plan['target']['database'] == development.DATABASE
    archive = {item['file']: item['sha256'] for item in plan['archives']}
    journal = root / f'{name}-journal'
    if is_dev:
        binding.update(archive_sha256=archive, journal=str(journal))
    common = dict(version=1, approved=True, approver='Synthetic owner', reference='Synthetic test',
                  binding=binding, valid_from=stamp(-5), expires_at=stamp(5))
    source = root / f'{name}-source.json'
    source_pin = save(source, common | {
        'scope': DEV_SOURCE_SCOPE if is_dev else SOURCE_SCOPE, 'rights_basis': 'Entirely synthetic fixture', 'retain_full_weekly_rows': True,
        'archive_sha256': archive,
    } | (source_edits or {}))
    extra = {}
    if is_dev:
        provisioning = root / f'{name}-provisioning.json'
        extra['provisioning_sha256'] = save(provisioning, common | {
            'scope': DEV_PROVISION_SCOPE, 'accepts_direct_import_inserts': True,
        } | (provisioning_edits or {}))
    approval = root / f'{name}-approval.json'
    pin = save(approval, common | {'scope': OPERATION, 'one_time': True, 'journal': str(journal),
                                   'source_use_sha256': source_pin} | extra | (approval_edits or {}))
    return approval, pin, source, journal


@pytest.mark.parametrize('problem', ('missing_canonical_player', 'ambiguous_canonical_player', 'incomplete_metrics'))
def test_plan_blocks_quarantined_rows(tmp_path, problem):
    baseline = identity()
    mappings = [{'namespace': 'gsis', 'external_id': GSIS, 'player_id': str(uuid4())}
                for _ in range({'missing_canonical_player': 0, 'ambiguous_canonical_player': 2,
                                'incomplete_metrics': 1}[problem])]
    baseline.update(version=2, player_identity_state='projected', player_mappings=mappings,
                    accepted_player_baseline_state='projected', accepted_player_baseline=[])
    baseline['snapshot_sha256'] = fingerprint({k: v for k, v in baseline.items() if k != 'snapshot_sha256'})
    setup = synthetic_files(tmp_path, baseline)
    if problem == 'incomplete_metrics':
        setup.f.csv('stats.csv', [player(targets='')], 'stats_player')
        setup.save_manifest()
    result, _ = review(setup, target('127.0.0.1', 5432))
    assert 'quarantined_cohort' in result['blockers']
    assert result['counts']['quarantined'] == 1
    reasons = result['quarantine'][0]['reasons']
    assert (problem in reasons if problem != 'incomplete_metrics' else 'missing_statistic' in reasons)
    with pytest.raises(ValueError, match='unblocked_disposable_review_required'):
        authorize(result, *approval_files(tmp_path, result, 'blocked'))


@pytest.fixture(params=[DATABASE, development.DATABASE])
def import_database(request, pg_engine):
    if request.param == DATABASE:
        yield pg_engine
        return
    if os.environ.get('RUN_DISPOSABLE_PLAYER_STATS_DEV_TESTS') != '1':
        pytest.skip('Requires a fresh disposable PostgreSQL cluster with no development database')
    with pg_engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
        # CREATE fails if the name exists. Never connect to a pre-existing development database.
        connection.exec_driver_sql('CREATE DATABASE nfl_research_dev TEMPLATE template0')
    engine = create_engine(pg_engine.url.set(database=development.DATABASE), hide_parameters=True)
    try:
        with engine.begin() as connection:
            provision(connection, API_PASSWORD, 'SYNTHETIC_INGEST_PASSWORD_123456789')
            connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
            cfg = Config(str(ROOT / 'alembic.ini'))
            cfg.attributes['connection'] = connection
            command.upgrade(cfg, 'head')
            connection.exec_driver_sql('RESET ROLE')
            provision(connection, API_PASSWORD, 'SYNTHETIC_INGEST_PASSWORD_123456789')
        yield engine
    finally:
        engine.dispose()
        with pg_engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
            connection.exec_driver_sql('DROP DATABASE nfl_research_dev')
            connection.exec_driver_sql('DROP ROLE IF EXISTS nfl_identity_prod_writer, nfl_player_stats_prod_writer, '
                                       'nfl_identity_dev_writer, nfl_player_stats_dev_writer')


@pytest.fixture
def importer(request, import_database):
    pg_engine = import_database
    project = getattr(request, 'param', development.PROJECT)
    with pg_engine.connect() as connection:
        endpoint = target(*connection.execute(text('SELECT host(inet_server_addr()), inet_server_port()')).one(),
                          pg_engine.url.database, project=project)
    writer_role = endpoint['writer']
    with pg_engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE ROLE {writer_role} LOGIN NOINHERIT CONNECTION LIMIT 1 PASSWORD '{scram_verifier(WRITER_PASSWORD)}'")
        connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
        if connection.exec_driver_sql("SELECT to_regclass('public.player_identity_export_v1')").scalar() is None:
            connection.exec_driver_sql((ROOT / 'offline/player_read_projections.sql').read_text())
        for path in (ROOT / 'offline/player_game_log_projection.sql', IMPORT_SQL / 'selection.sql',
                     IMPORT_SQL / 'writer-grants.sql'):
            connection.exec_driver_sql(path.read_text().replace(':"writer"', writer_role))
        teams = {code: uuid4() for code in ('KC', 'LV')}
        for code, team_id in teams.items():
            insert(connection, Team, id=team_id, code=code, name=f'Synthetic {code}')
            insert(connection, TeamAlias, provider='nflverse', source_team_code=code, team_id=team_id)
        schedule_id = artifact(connection, 'schedule')
        game_ids = {}
        for week, key in enumerate((FIRST_GAME, SECOND_GAME, UNRECORDED_GAME), 1):
            game_ids[key] = uuid4()
            insert(connection, Game, id=game_ids[key], provider='nflverse', source_game_id=key, season=2026,
                   season_type='REG', game_type='REG', week=week, home_team_id=teams['KC'],
                   away_team_id=teams['LV'], source_home_team='KC', source_away_team='LV',
                   source_artifact_id=schedule_id, source_record_sha256=HASH)
        game_id, batch_id, pair_id = game_ids[FIRST_GAME], uuid4(), uuid4()
        insert(connection, TeamStatsBatch, id=batch_id, kind='IMPORT', candidate_sha256=HASH,
               review_token=HASH, evidence={})
        insert(connection, TeamStatsPair, id=pair_id, game_id=game_id, batch_id=batch_id,
               home_team_id=teams['KC'], away_team_id=teams['LV'], source_artifact_id=artifact(connection, 'team_stats'),
               definition_version='net_pass_negative_sacks_v1', content_sha256=HASH)
        for side, team, opponent in [('HOME', 'KC', 'LV'), ('AWAY', 'LV', 'KC')]:
            insert(connection, TeamGameStatRevision, pair_id=pair_id, game_id=game_id, team_id=teams[team],
                   opponent_team_id=teams[opponent], side=side, gross_passing_yards=10, original_sack_yards=-2, net_passing_yards=8,
                   rushing_yards=0, source_line=2,
                   source_record_sha256=HASH, raw_source_record={})
        insert(connection, TeamStatsAccepted, game_id=game_id, pair_id=pair_id, batch_id=batch_id, generation=1)
        player_id = uuid4()
        insert(connection, Player, id=player_id)
        insert(connection, PlayerIdentifier, namespace='gsis', external_id=IMPORT_GSIS, player_id=player_id,
               source_artifact_id=artifact(connection, 'registry'), source_line=2, source_record_sha256=HASH)
    writer = create_engine(pg_engine.url.set(username=writer_role, password=WRITER_PASSWORD), hide_parameters=True)
    api = create_engine(pg_engine.url.set(username='nfl_api', password=API_PASSWORD), hide_parameters=True)
    try:
        yield writer, api, endpoint, player_id, teams
    finally:
        writer.dispose()
        api.dispose()


def baseline(api):
    with api.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            return read_snapshot(connection, [2026])


def counts(engine):
    with engine.connect() as connection:
        return tuple(connection.exec_driver_sql(f'SELECT count(*) FROM public.{table}').scalar_one()
                     for table in STATS_TABLES)


def protected_rows(engine):
    with engine.connect() as connection:
        return {table: connection.exec_driver_sql(
            f"SELECT to_jsonb(t)::text FROM public.{table} t ORDER BY 1").scalars().all()
                for table in ('games', 'teams', 'team_aliases', 'team_stats_batches', 'team_stats_pairs',
                              'team_game_stat_revisions', 'team_stats_accepted', 'team_stats_selection_events')}


def test_guarded_import_and_api(import_database, importer, tmp_path, monkeypatch, capsys):
    pg_engine = import_database
    writer, api, endpoint, player_id, teams = importer
    database, writer_role = endpoint['database'], endpoint['writer']
    is_dev = database == development.DATABASE
    protected = protected_rows(pg_engine)
    if is_dev:
        def resolve(service):
            return {
                'Id': os.environ.get('PLAYER_STATS_TEST_RELAY_CONTAINER', 'unused'),
                'NetworkSettings': {'Networks': {f'{development.PROJECT}_database': {'IPAddress': endpoint['host']}}},
            }
        monkeypatch.setattr(development, 'compose_container', resolve)
        monkeypatch.setattr('offline.player_identity_runner.compose_container', resolve)

    def provisioning(authority):
        return authority[0].with_name(authority[0].name.replace('-approval', '-provisioning')) if is_dev else None

    def authorize_plan(report, *authority):
        return authorize(report, *authority, provisioning(authority), database=database)

    setup = synthetic_files(tmp_path, baseline(api))
    setup.f.csv('players.csv', [{'gsis_id': IMPORT_GSIS, 'pfr_id': 'TestPl00'}], 'players')
    setup.f.csv('schedule.csv', [game(game_id=key, week=str(week), home_team='KC', away_team='LV')
                                for week, key in enumerate((FIRST_GAME, SECOND_GAME, UNRECORDED_GAME), 1)], 'schedule')

    allowlist = tmp_path / 'allowlist.json'
    cohort = {}
    if is_dev:
        allowlist_pin = save(allowlist, [IMPORT_GSIS])
        cohort = dict(allowlist_path=allowlist, allowlist_sha256=allowlist_pin, weekly_only=True)
        del setup.f.manifest['files']['players.csv']

    def recapture(value):
        records = [player(player_id=IMPORT_GSIS, game_id=FIRST_GAME, team='LV',
                                         opponent_team='KC', rushing_yards=value),
                                  player(player_id=IMPORT_GSIS, game_id=SECOND_GAME, week='2',
                                         team='KC', opponent_team='LV')]
        if is_dev:
            records.append(player(player_id=GSIS, game_id=FIRST_GAME, team='LV',
                                  opponent_team='KC', rushing_yards='invalid'))
        setup.f.csv('stats.csv', records, 'stats_player')
        setup.save_manifest()

    def plan():
        return review(setup, endpoint, **cohort)

    def execute(report, authority, *, login=writer, token=None):
        approval, pin, source, journal = authority
        if token is None:
            token = authorize_plan(report, *authority)
        replay = partial(build, [setup.stats], setup.schedule, None if is_dev else setup.players, setup.manifest,
                         report['manifest_sha256'], setup.ids, report['identity_export_sha256'],
                         report['seasons'], report['target'], **cohort)
        return apply(login, api, replay, report, approval, pin, source, token, journal,
                     database=database, provisioning_path=provisioning(authority))

    recapture('-3')
    first, _ = plan()
    assert first == plan()[0] and not first['blockers']
    extra_counts = {'excluded_non_cohort': 1} if is_dev else {}
    assert first['counts'] == {'new_candidate': 2, 'quarantined': 0} | extra_counts
    if is_dev:
        assert first['excluded_non_cohort_records'][0]['validation_findings'] == ['invalid_statistic']
        _, raw = plan()
        for entry in first['cohort']:
            provenance = entry['candidate']['provenance']
            assert provenance['source_player_id'] == IMPORT_GSIS
            assert provenance['source_sha256'] == digest(setup.stats.read_bytes())
            assert provenance['source_record_sha256'] == record_hash(raw[provenance['source_file'], provenance['source_line']])
            assert provenance['allowlist_sha256'] == allowlist_pin
            assert provenance['manifest_sha256'] == first['manifest_sha256']
        assert sorted(line for _, line in raw) == [2, 3]
    initial = counts(pg_engine)
    authority = approval_files(tmp_path, first, 'initial')
    with pytest.raises(ValueError, match='approval_token_mismatch'):
        execute(first, authority, token=HASH)
    with pytest.raises(ValueError, match='disposable_database_role_required'):
        execute(first, authority, login=api)
    with pytest.raises(ValueError, match='source_use_approval_required'):
        authorize_plan(first, *approval_files(tmp_path, first, 'rights', source_edits={'archive_sha256': {}}))
    with pytest.raises(ValueError, match='one_time_journal_required'):
        authorize_plan(first, *approval_files(tmp_path, first, 'one-time', approval_edits={'one_time': False}))
    with pytest.raises(ValueError, match='development_approval_outside_window'):
        authorize_plan(first, *approval_files(tmp_path, first, 'expired',
                                         approval_edits={'expires_at': '2000-01-01T00:00:00Z'}))
    with pytest.raises(ValueError, match='approval_hash_changed'):
        authorize_plan(first, authority[0], HASH, authority[2], authority[3])
    wrong_host = '10.254.254.254' if is_dev else '127.0.0.2'
    bad_endpoint = first | {'target': target(wrong_host, endpoint['port'], database)}
    bad_endpoint['review_sha256'] = fingerprint({k: v for k, v in bad_endpoint.items() if k != 'review_sha256'})
    with pytest.raises(ValueError, match='development_compose_identity_mismatch' if is_dev else 'development_server_endpoint_mismatch'):
        execute(bad_endpoint, approval_files(tmp_path, bad_endpoint, 'wrong-endpoint'))

    if is_dev:
        with pytest.raises(ValueError, match='development_provisioning_record_required'):
            authorize(first, *authority, database=database)
        with pytest.raises(ValueError, match='unblocked_disposable_review_required'):
            authorize(first, *authority)
        with pytest.raises(ValueError, match='approval_scope_mismatch'):
            authorize_plan(first, *approval_files(tmp_path, first, 'identity-scope',
                                                  provisioning_edits={'scope': development.SCOPES['provisioning']}))
        with pytest.raises(ValueError, match='approval_scope_mismatch'):
            authorize_plan(first, *approval_files(tmp_path, first, 'bad-baseline',
                                                  provisioning_edits={'binding': {'accepted_baseline_sha256': HASH}}))
        with pg_engine.begin() as connection:
            schema_revision = connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one()
            connection.exec_driver_sql("UPDATE public.alembic_version SET version_num = '0003_player_stats'")
        try:
            with pytest.raises(ValueError, match='schema_revision_mismatch'):
                execute(first, authority)
        finally:
            with pg_engine.begin() as connection:
                connection.execute(text("UPDATE public.alembic_version SET version_num = :revision"),
                                   {"revision": schema_revision})
        with pg_engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT UPDATE (week) ON public.games TO {writer_role}')
        try:
            with pytest.raises(ValueError, match='unexpected_development_dml_grants'):
                execute(first, authority)
        finally:
            with pg_engine.begin() as connection:
                connection.exec_driver_sql(f'REVOKE UPDATE (week) ON public.games FROM {writer_role}')
        with pg_engine.begin() as connection:
            extra_id = uuid4()
            insert(connection, Player, id=extra_id)
            insert(connection, PlayerIdentifier, namespace='gsis', external_id='00-0099997', player_id=extra_id,
                   source_artifact_id=artifact(connection, 'registry'), source_line=2, source_record_sha256=HASH)
        with pytest.raises(ValueError, match='stale_api_baseline'):
            execute(first, authority)
        setup.ids.write_text(json.dumps(baseline(api)))
        first, _ = plan()
        authority = approval_files(tmp_path, first, 'fresh-identity')
        initial = counts(pg_engine)

    if is_dev:
        with pytest.raises(ValueError, match='approval_scope_mismatch'):
            authorize_plan(first, *approval_files(tmp_path, first, 'wrong-allowlist',
                                                  approval_edits={'binding': {'allowlist_sha256': HASH}}))
        save(allowlist, [GSIS])
        with pytest.raises(ValueError, match='allowlist_hash_changed'):
            execute(first, authority)
        assert not authority[3].exists() and counts(pg_engine) == initial
        assert save(allowlist, [IMPORT_GSIS]) == allowlist_pin

    recapture('-2')
    with pytest.raises(ValueError, match='manifest_hash_changed'):
        execute(first, authority)
    assert counts(pg_engine) == initial and not authority[3].exists()
    recapture('-3')

    with writer.begin() as connection:
        for sql in ('UPDATE public.games SET week = week', 'UPDATE public.player_game_stats_accepted SET generation = 2',
                    'DELETE FROM public.player_game_stat_revisions',
                    'INSERT INTO public.players (id) VALUES (gen_random_uuid())',
                    'DELETE FROM public.player_game_stat_selection_events'):
            reject(connection, '42501', lambda: connection.exec_driver_sql(sql))
        reject(connection, '23514', lambda: connection.exec_driver_sql(
            'SELECT public.player_stats_publish_import(gen_random_uuid(), gen_random_uuid(), NULL, gen_random_uuid(), 1)'))
    with api.begin() as connection:
        reject(connection, '42501', lambda: connection.exec_driver_sql(
            'SELECT public.player_stats_publish_import(gen_random_uuid(), gen_random_uuid(), NULL, gen_random_uuid(), 0)'))

    with pg_engine.begin() as connection:
        connection.exec_driver_sql(f'REVOKE EXECUTE ON FUNCTION {PUBLISH} FROM {writer_role}')
    with pytest.raises(DBAPIError) as error:
        execute(first, authority)
    assert error.value.orig.sqlstate == '42501' and counts(pg_engine) == initial
    assert (authority[3] / 'pending.json').is_file() and not (authority[3] / 'verified.json').exists()
    with pytest.raises(ValueError, match='journal_exists'):
        execute(first, authority)
    with pg_engine.begin() as connection:
        connection.exec_driver_sql(f'GRANT EXECUTE ON FUNCTION {PUBLISH} TO {writer_role}')

    # Exercise the same CLI commands used by the operator.
    input_args = ['--stats', str(setup.stats), '--schedule', str(setup.schedule),
                  '--manifest', str(setup.manifest), '--identities', str(setup.ids)]
    input_args += (['--weekly-only', '--allowlist', str(allowlist), '--allowlist-sha256', allowlist_pin]
                   if is_dev else ['--players', str(setup.players)])
    plan_file = tmp_path / 'review.json'
    target_args = ['--target', database] if is_dev else []
    assert main(['prepare', *target_args, *input_args, '--host', endpoint['host'], '--port', str(endpoint['port']),
                 '--manifest-sha256', first['manifest_sha256'], '--identity-sha256', first['identity_export_sha256'],
                 '--season', '2026', '--output', str(plan_file)]) == 0
    assert json.loads(plan_file.read_bytes()) == first
    capsys.readouterr()
    approval, pin, source, journal = approval_files(tmp_path, first, 'retry')
    approval_args = ['--review', str(plan_file), '--approval', str(approval), '--approval-sha256', pin,
                     '--source-use', str(source), '--journal', str(journal), *target_args]
    if is_dev:
        approval_args.extend(['--provisioning', str(provisioning((approval,)))])
        with pytest.raises(SystemExit, match='2'):
            main(['apply', *approval_args, *input_args])
    assert main(['token', *approval_args]) == 0
    monkeypatch.setattr('sys.stdin', StringIO(capsys.readouterr().out))
    url = writer.url.set(host=endpoint['host'], port=endpoint['port'])
    prefix = 'NFL_PLAYER_STATS_DEV' if is_dev else 'NFL_PLAYER_STATS_TEST'
    if not is_dev:
        from ingestion.player_stats import __main__ as cli
        monkeypatch.setattr(cli, 'create_engine', lambda url, **kwargs: create_engine(
            url, **(kwargs | {'connect_args': kwargs['connect_args'] | {'host': pg_engine.url.host, 'port': pg_engine.url.port}})))
    monkeypatch.setenv(f'{prefix}_WRITER_URL', url.render_as_string(hide_password=False))
    monkeypatch.setenv(f'{prefix}_API_PASSWORD', API_PASSWORD)
    writer.dispose()  # Release the single writer slot for the CLI engine.
    transport_args = ['--compose-transport'] if is_dev else []
    if is_dev and 'PLAYER_STATS_TEST_RELAY_CONTAINER' not in os.environ:
        @contextmanager
        def direct_disposable_transport(selected):
            development.verify_compose(selected)
            yield {'connect_timeout': 5, 'host': pg_engine.url.host, 'port': pg_engine.url.port}
        monkeypatch.setattr('ingestion.player_stats.__main__.compose_transport', direct_disposable_transport)
    assert main(['apply', *approval_args, *input_args, *transport_args]) == 0
    result = json.loads((journal / 'verified.json').read_bytes())
    assert result['outcome'] == 'applied'
    if is_dev:
        assert result['allowlist_sha256'] == allowlist_pin
        with pg_engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT evidence->>'allowlist_sha256' FROM public.player_stats_batches").scalar_one() == allowlist_pin
    assert counts(pg_engine) == tuple(a + b for a, b in zip(initial, (1, 1, 2, 2, 2), strict=True))
    assert all(event['kind'] == 'INSERT' and event['generation'] == 1 for event in result['events'])
    with pytest.raises(ValueError, match='stale_api_baseline'):
        execute(first, approval_files(tmp_path, first, 'stale'))
    with pytest.raises(ValueError, match='journal_exists'):
        execute(first, (approval, pin, source, journal))

    setup.ids.write_text(json.dumps(baseline(api)))
    recapture('-5')
    corrected, _ = plan()
    assert corrected['counts'] == {'correction_candidate': 1, 'unchanged_accepted_record': 1, 'quarantined': 0} | extra_counts
    report = execute(corrected, approval_files(tmp_path, corrected, 'correction'))
    event, = report['events']
    assert event['generation'] == 2 and event['kind'] == 'REPLACE' and event['actor'] == writer_role
    assert event['before_revision_id'] in {row['after_revision_id'] for row in result['events']}
    with pg_engine.connect() as connection:
        rows = connection.exec_driver_sql('''
            SELECT id::text, previous_revision_id::text, rushing_yards, attempts
            FROM public.player_game_stat_revisions WHERE team_id = %s ORDER BY rushing_yards
        ''', (teams['LV'],)).all()
    assert rows == [(event['after_revision_id'], event['before_revision_id'], -5, 0),
                    (event['before_revision_id'], None, -3, 0)]

    setup.ids.write_text(json.dumps(baseline(api)))
    unchanged, _ = plan()
    before = counts(pg_engine)
    report = execute(unchanged, approval_files(tmp_path, unchanged, 'unchanged'))
    assert report['outcome'] == 'unchanged' and report['batch_id'] is None and counts(pg_engine) == before

    settings = Settings().model_copy(update={'db_name': database, 'db_user': 'nfl_api', 'db_password': SecretStr(API_PASSWORD)})
    with TestClient(create_app(settings)) as client:
        response = client.get(f'/api/players/{player_id}/games?season=2026&season_type=REG')
        assert response.status_code == 200, response.text
        games = {game['source_game_id']: game for game in response.json()['data']}
        assert UNRECORDED_GAME not in games
        assert games[FIRST_GAME]['rushing_yards'] == -5 and games[FIRST_GAME]['attempts'] == 0
        assert games[FIRST_GAME]['selection_generation'] == 2 and games[FIRST_GAME]['status'] == 'UNKNOWN'
        assert games[FIRST_GAME]['team']['id'] == str(teams['LV'])
        assert games[SECOND_GAME]['team']['id'] == str(teams['KC'])
        assert games[SECOND_GAME]['selection_generation'] == 1
        assert 'raw_source_record' not in response.text and event['before_revision_id'] not in response.text

    assert protected_rows(pg_engine) == protected


@pytest.mark.parametrize('changes', ({}, {'rushing_yards': '18'}), ids=['duplicate', 'conflicting'])
def test_development_review_blocks_repeated_player_game(tmp_path, changes):
    snapshot = identity()
    snapshot.update(version=2, player_identity_state='projected',
                    player_mappings=[{'namespace': 'gsis', 'external_id': GSIS, 'player_id': str(uuid4())}],
                    accepted_player_baseline_state='projected', accepted_player_baseline=[])
    snapshot['snapshot_sha256'] = fingerprint({k: v for k, v in snapshot.items() if k != 'snapshot_sha256'})
    setup = synthetic_files(tmp_path, snapshot)
    setup.f.csv('stats.csv', [player(), player(**changes)], 'stats_player')
    setup.save_manifest()
    plan, _ = review(setup, target('10.0.0.2', 5432, development.DATABASE))
    assert plan['blockers']
    assert not plan['cohort']


@pytest.mark.parametrize('host,port,database', [
    ('127.0.0.1', 5432, development.DATABASE), ('10.0.0.2', 5433, development.DATABASE),
    ('8.8.8.8', 5432, development.DATABASE), ('10.0.0.2', 5432, 'nfl_research_prod'),
])
def test_import_target_rejects_unapproved_endpoint(host, port, database):
    with pytest.raises(ValueError):
        target(host, port, database)


@pytest.mark.parametrize('label,value', [
    ('com.docker.compose.project', 'other-project'), ('com.docker.compose.service', 'other-db'),
    ('com.docker.compose.oneoff', 'True'),
])
def test_compose_target_requires_exact_service(monkeypatch, label, value):
    from types import SimpleNamespace

    address = '10.0.0.2'
    endpoint = target(address, 5432, development.DATABASE)
    labels = {'com.docker.compose.project': development.PROJECT,
              'com.docker.compose.service': 'db', 'com.docker.compose.oneoff': 'False'}
    container = {
        'Config': {'Labels': labels},
        'State': {'Running': True, 'Health': {'Status': 'healthy'}},
        'NetworkSettings': {'Networks': {f'{development.PROJECT}_database': {'IPAddress': address}}},
    }

    def docker(argv, **kwargs):
        return SimpleNamespace(stdout='container\n' if argv[1] == 'ps' else json.dumps([container]))

    monkeypatch.setattr(development.subprocess, 'run', docker)
    development.verify_compose(endpoint)
    labels[label] = value
    with pytest.raises(ValueError, match='development_compose_identity_mismatch'):
        development.verify_compose(endpoint)


@pytest.fixture
def scoped_review(tmp_path):
    def prepare(rows, *, keys=None, mappings=None, damage=None):
        snapshot = identity()
        mapping = {'namespace': 'gsis', 'external_id': GSIS, 'player_id': str(uuid4())}
        snapshot.update(version=2, player_identity_state='projected',
                        player_mappings=[mapping] if mappings is None else mappings(mapping),
                        accepted_player_baseline_state='projected', accepted_player_baseline=[])
        snapshot['snapshot_sha256'] = fingerprint({k: v for k, v in snapshot.items() if k != 'snapshot_sha256'})
        setup = synthetic_files(tmp_path, snapshot)
        setup.f.csv('stats.csv', rows, 'stats_player')
        if damage:
            damage(setup)
        setup.save_manifest()
        allowlist = tmp_path / 'reviewed.json'
        pin = save(allowlist, [GSIS] if keys is None else keys)
        return review(setup, target('127.0.0.1', 5432), weekly_only=True,
                      allowlist_path=allowlist, allowlist_sha256=pin)[0]

    return prepare


def test_scoped_exact_key_and_source_wide_integrity(scoped_review):
    rows = [player(targets=''), player(player_id='00-0099997'), player(player_id='')]
    plan = scoped_review(rows)
    assert len(plan['quarantine']) == 1 and len(plan['excluded_non_cohort_records']) == 2
    assert {record['source_player_id'] for record in plan['excluded_non_cohort_records']} == {'00-0099997', ''}
    assert not plan['cohort']

    def mismatched_receipt(setup):
        setup.f.manifest['files']['stats.csv']['sha256'] = HASH

    plan = scoped_review([player()], damage=mismatched_receipt)
    assert 'offline_validation_integrity_blocked' in plan['blockers']
    assert {item['code'] for item in plan['input_rejections']} == {'unreadable_or_unverified_source'}

    def malformed(setup):
        setup.stats.write_bytes(setup.stats.read_bytes() + b'"unterminated\n')
        receipt = setup.f.manifest['files']['stats.csv']
        receipt.update(sha256=digest(setup.stats.read_bytes()), bytes=setup.stats.stat().st_size)

    assert 'offline_validation_integrity_blocked' in scoped_review([player()], damage=malformed)['blockers']


@pytest.mark.parametrize('context', ({'team': 'KC'}, {'targets': ''}), ids=['context', 'metric'])
def test_scoped_selected_context_and_metrics_quarantine(scoped_review, context):
    plan = scoped_review([player(**context), player(player_id='00-0099997')])
    assert 'quarantined_cohort' in plan['blockers']
    assert len(plan['quarantine']) == len(plan['excluded_non_cohort_records']) == 1


@pytest.mark.parametrize('mappings, reason', [
    (lambda mapping: [], 'missing_canonical_player'),
    (lambda mapping: [mapping, mapping], 'duplicate_canonical_gsis_mapping'),
    (lambda mapping: [mapping, mapping | {'external_id': '00-0099997'}], 'duplicate_canonical_gsis_mapping'),
    (lambda mapping: [mapping, mapping | {'player_id': str(uuid4())}], 'ambiguous_canonical_player'),
])
def test_scoped_requires_one_exact_mapping(scoped_review, mappings, reason):
    plan = scoped_review([player()], mappings=mappings)
    assert plan['cohort_identity_findings'] == {GSIS: reason}
    assert reason in plan['quarantine'][0]['reasons']
    assert plan['missing_canonical_identities'] == ([GSIS] if reason == 'missing_canonical_player' else [])


def test_scoped_rejects_duplicate_keys_and_missing_observations(scoped_review):
    with pytest.raises(ValueError, match='nonempty_unique_exact_gsis_allowlist_required'):
        scoped_review([player()], keys=[GSIS, GSIS])
    plan = scoped_review([player(player_id='00-0099997')])
    assert plan['allowlisted_gsis_without_source_rows'] == [GSIS]
    assert 'allowlisted_gsis_without_source_rows' in plan['blockers']


@pytest.mark.parametrize('scope_inside', [False, True])
def test_scoped_weekly_duplicates_are_local(scoped_review, scope_inside):
    rows = [player(), player(player_id=GSIS if scope_inside else '00-0099997'),
            player(player_id='00-0099997')]
    plan = scoped_review(rows)
    assert bool(plan['blockers']) == scope_inside
    findings = plan['quarantine'] if scope_inside else plan['excluded_non_cohort_records']
    assert any('duplicate_player_game' in (row.get('reasons') or row.get('validation_findings', []))
               for row in findings)
