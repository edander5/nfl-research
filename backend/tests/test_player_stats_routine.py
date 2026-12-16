"""Prepare-only updater tests with synthetic files and disposable PostgreSQL."""
from contextlib import contextmanager
import json
import os
import subprocess
import sys
from uuid import uuid4
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config

from app.core.config import Settings
from app.db.roles import scram_verifier
from app.main import create_app
from app.models import Game
from ingestion.player_stats import routine_apply, storage
from test_player_stats_schema import HASH, artifact, insert, reject

from ingestion.player_stats import routine
from ingestion.team_stats.source import AcquisitionError
from offline import player_identity_apply
from offline.player_identities import snapshot
from offline.player_stats import METRICS
from test_offline_player_stats import Files, GSIS, game, player
from test_player_stats_import import ROOT, import_database, importer, protected_rows

NEW = '00-0030002'
CONFLICT = '00-0030004'
def rookie(year):
    return f'00-0030{year % 100:02d}3'


API_PASSWORD = 'SYNTHETIC_API_PASSWORD_123456789'


def fixture(root, seasons):
    files = Files(root)
    ari, buf, artifact = (str(uuid4()) for _ in range(3))
    teams = [{'id': ari, 'code': 'ARI', 'name': 'Synthetic ARI'},
             {'id': buf, 'code': 'BUF', 'name': 'Synthetic BUF'}]
    aliases = [{'provider': 'nflverse', 'source_team_code': team['code'], 'team_id': team['id']}
               for team in teams]
    canonical, rows = [], []
    known = str(uuid4())
    accepted = []
    for year in seasons:
        week_rows = []
        for week in (1, 2, 3):
            key = f'{year}_{week:02d}_ARI_BUF'
            game_id = str(uuid4())
            canonical.append(dict(id=game_id, provider='nflverse', source_game_id=key, season=year,
                                  season_type='REG', week=week, home_team_id=buf, away_team_id=ari,
                                  source_artifact_id=artifact, source_record_sha256='a'*64,
                                  external_ids={}, scheduled_kickoff_utc=None,
                                  status='UNKNOWN' if week == 1 else 'FINAL'))
            rows.append(game(game_id=key, season=str(year), week=str(week)))
            args = dict(game_id=key, season=str(year), week=str(week), position='RB', position_group='RB')
            week_rows.append(player(**args, rushing_yards='-2'))
            if week < 3:
                week_rows.append(player(**args, player_id=NEW, team='BUF' if week == 2 else 'ARI',
                                        opponent_team='ARI' if week == 2 else 'BUF'))
            if week == 2:
                week_rows.extend(player(**args, player_id=key) for key in ('', rookie(year), CONFLICT))
            if week in (2, 3):
                values = {metric: 0 for metric in METRICS}
                if week == 3:
                    values['rushing_yards'] = -2
                accepted.append(dict(player_id=known, game_id=game_id, team_id=ari, generation=1,
                                     revision_id=str(uuid4()), source_artifact_id=artifact,
                                     source_sha256='b'*64, source_record_sha256='c'*64,
                                     content_sha256='d'*64, definition_version=routine.ACCEPTED_DEFINITION,
                                     context_valid=True, source_line=2, **values))
        files.csv(f'stats_player_week_{year}.csv', week_rows, 'stats_player')
    files.csv('games.csv', rows, 'schedule')
    completion_file(files, [f'{year}_01_ARI_BUF' for year in seasons])
    for name, (_, url, _, _) in routine.sources_for(seasons).items():
        files.manifest['files'][name]['url'] = url
    path = root/'pinned.json'
    path.write_text(json.dumps(files.manifest))
    mappings = [{'namespace':'gsis','external_id':key,'player_id':uid}
                for key, uid in [(GSIS, known), (CONFLICT, str(uuid4())), (CONFLICT, str(uuid4()))]]
    return path, snapshot(teams, aliases, canonical, seasons, player_mappings=mappings, accepted=accepted)


def completion_file(files, games):
    path = files.root / routine.FINISHED
    path.write_text('game_id\n' + ''.join(f'{game}\n' for game in games))
    files.receipt(path, 'completion_evidence')
    files.manifest['files'][routine.FINISHED].update(url=routine.FINISHED_URL, workflow_url=routine.FINISHED_WORKFLOW)


@pytest.mark.parametrize('seasons', [(2024,), (2025,), (2026,), routine.SEASONS])
def test_cli_pinned_dry_runs(seasons, tmp_path, monkeypatch, capsys):
    path, baseline = fixture(tmp_path, seasons)
    state = tmp_path/'state'
    monkeypatch.setattr(routine, 'live_snapshot', lambda seasons: (baseline, {'database':'nfl_research_dev'}))
    monkeypatch.setattr(routine, 'fetch', lambda *args, **kwargs: pytest.fail('replay must not download'))
    scope = [] if len(seasons)>1 else ['--season', str(seasons[0])]
    args = [*scope, '--dry-run', '--state-dir', str(state), '--manifest', str(path),
            '--manifest-sha256', routine.digest(path.read_bytes())]
    assert routine.main(args) == routine.main(args) == 0
    output = capsys.readouterr().out
    assert 'Quarantined rows:' in output
    paths = list(state.glob('run-*/review.json'))
    assert len(paths) == 2 and paths[0].read_bytes() == paths[1].read_bytes()
    report = json.loads(paths[0].read_bytes())
    assert report['seasons'] == list(seasons)
    assert [(r['gsis_id']) for r in report['new_identity_candidates']] == [NEW]
    assert report['counts']['correction_candidate'] == 0
    assert report['counts']['unchanged_accepted_record'] == len(seasons)
    assert report['counts']['quarantined'] == 3*len(seasons)
    assert report['counts']['deferred'] == len(seasons)
    deferred = [row for row in report['records']['deferred'] if row['gsis_id'] in {rookie(year) for year in seasons}]
    assert len(deferred) == len(seasons)
    assert all(row['reasons'] == ['insufficient_distinct_canonical_games'] for row in deferred)
    new = [row['candidate'] for row in report['records']['new_candidate']]
    assert len({row['team_id'] for row in new if row['proposed_player_id']}) == 2
    assert any(row['game_status'] == 'UNKNOWN' for row in new)

    with (tmp_path/f'stats_player_week_{seasons[0]}.csv').open('ab') as out:
        out.write(b'changed')
    assert routine.main(args) == 2


@pytest.mark.parametrize('flag', ['--backfill', '--apply', '--policy', '--review-and-apply'])
def test_retired_arguments(flag):
    with pytest.raises(SystemExit, match='2'):
        routine.main([flag])


def test_production_dry_run_uses_production_compose_and_state(tmp_path, monkeypatch):
    project = 'nfl-research-prod'
    manifest, baseline = fixture(tmp_path, (2026,))
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('POSTGRES_DB', 'exported_development_database')
    monkeypatch.setenv('NFL_PLAYER_ROUTINE_POLICY', '/unused-development-policy')
    calls = []

    def docker(argv, **kwargs):
        calls.append(argv)
        if argv[1] == 'compose':
            assert argv[2:-1] == ['--project-name', project, '--env-file', '.env.production',
                                  '-f', 'compose.yaml', '-f', 'compose.production.yaml', 'ps', '-q']
            assert 'POSTGRES_DB' not in kwargs['env']
            return SimpleNamespace(stdout=argv[-1])
        if argv[1] == 'inspect':
            service = argv[-1]
            return SimpleNamespace(stdout=json.dumps([{
                'Id': service,
                'Config': {'Labels': {'com.docker.compose.project': project,
                                      'com.docker.compose.service': service, 'com.docker.compose.oneoff': 'False'}},
                'State': {'Running': True, 'Health': {'Status': 'healthy'}},
                'NetworkSettings': {'Networks': {f'{project}_database': {'IPAddress': '172.20.0.2'}}},
                'Mounts': [{'Destination': '/var/lib/postgresql/data', 'Type': 'volume',
                            'Name': 'nfl-research-prod-postgres', 'RW': True}],
            }]))
        assert argv[:5] == ['docker', 'exec', 'api', 'python', '-c']
        assert 'SET TRANSACTION READ ONLY' in argv[5]
        assert argv[6:] == ['172.20.0.2', '2026']
        return SimpleNamespace(stdout=json.dumps([baseline, '0005_team_punts']))

    monkeypatch.setattr(routine.subprocess, 'run', docker)
    assert routine.main(['--production', '--season', '2026', '--dry-run', '--manifest', str(manifest),
                         '--manifest-sha256', routine.digest(manifest.read_bytes())]) == 0
    report_path, = tmp_path.glob('.local/state/nfl-research-private/player-updater-prod/run-*/review.json')
    assert json.loads(report_path.read_text())['target']['compose_project'] == project
    assert sum(command[1] == 'exec' for command in calls) == 2


def test_production_credentials_are_target_bound(tmp_path, monkeypatch):
    project = 'nfl-research-prod'
    target = {'compose_project': project, 'database': 'nfl_research_dev', 'host': '172.20.0.2',
              'port': 5432, 'revision': routine.development.SCHEMA, 'reader': 'nfl_api'}
    monkeypatch.setenv('HOME', str(tmp_path))

    @contextmanager
    def transport(endpoint):
        assert endpoint['compose_project'] == project
        yield {}

    monkeypatch.setattr(routine_apply, 'compose_transport', transport)
    monkeypatch.setenv('NFL_PLAYER_ROUTINE_PROD_API_PASSWORD', 'synthetic_reader')
    for phase, prefix, role in (('identity', 'NFL_IDENTITY', 'nfl_identity_prod_writer'),
                                ('statistics', 'NFL_PLAYER_STATS', 'nfl_player_stats_prod_writer')):
        url = f'postgresql+psycopg://{role}:synthetic_writer@172.20.0.2:5432/nfl_research_dev'
        monkeypatch.setenv(f'{prefix}_DEV_WRITER_URL', url)
        monkeypatch.delenv(f'{prefix}_PROD_WRITER_URL', raising=False)
        with pytest.raises(ValueError, match='player_writer_credentials_required'):
            with routine_apply.open_phase(target, phase):
                pytest.fail('must not use a development credential')
        monkeypatch.setenv(f'{prefix}_PROD_WRITER_URL', url)
        with routine_apply.open_phase(target, phase) as (writer, api, endpoint):
            assert writer.url.username == endpoint['writer'] == role
            assert api.url.password == 'synthetic_reader'


def test_official_capture_checks_publisher_changes(tmp_path):
    fixture(tmp_path, (2026,))
    metadata = {}
    for name, (tag, url, _, _) in routine.sources_for((2026,)).items():
        data = (tmp_path/name).read_bytes()
        metadata[url] = (data, dict(name=name, browser_download_url=url, id=1, size=len(data),
                                    updated_at='2026-11-26T01:00:00Z', digest='sha256:'+routine.digest(data)))
    def fetch(url, **kwargs):
        if url.startswith(routine.METADATA):
            return json.dumps({'assets':[row for _, row in metadata.values()
                                         if f"/{url.rsplit('/',1)[-1]}/" in row['browser_download_url']]}).encode()
        return metadata[url][0]
    files, payloads = routine.acquire_sources((2026,), fetch)
    assert files['games.csv']['publisher_metadata']['digest'] == 'sha256:'+routine.digest(payloads['games.csv'])
    first = files['games.csv']
    changed = first | {'sha256':'b'*64}
    blockers = routine.freshness_blockers({'games.csv':changed}, [files])
    assert blockers == ['conflicting_publisher_revision:games.csv']
    newer = first | {'publisher_metadata':first['publisher_metadata'] | {'updated_at':'2026-11-27T01:00:00Z'}}
    assert routine.freshness_blockers({'games.csv':changed}, [{'games.csv':newer}]) == [
        'older_or_unverified_capture:games.csv']
    replay = first | {'publisher_metadata':first['publisher_metadata'] | {'updated_at':'2026-11-28T01:00:00Z'}}
    assert routine.freshness_blockers({'games.csv':replay}, [files, {'games.csv':newer | {'sha256':'b'*64}}]) == [
        'superseded_capture_replay:games.csv']
    calls = 0

    def changing_fetch(url, **kwargs):
        nonlocal calls
        data = fetch(url, **kwargs)
        if url.endswith('/schedules'):
            calls += 1
            if calls == 2:
                return data.replace(b'01:00:00Z', b'02:00:00Z')
        return data

    with pytest.raises(AcquisitionError, match='release_changed_during_capture'):
        routine.acquire_sources((2026,), changing_fetch)

    def bad_fetch(url, **kwargs):
        data = fetch(url, **kwargs)
        return b'x'+data[1:] if url == routine.SCHEDULE_URL else data
    with pytest.raises(AcquisitionError, match='publisher_digest_mismatch'):
        routine.acquire_sources((2026,), bad_fetch)

    def missing_finished_list(url, **kwargs):
        if url == routine.FINISHED_URL:
            raise AcquisitionError('http_404')
        return fetch(url, **kwargs)

    with pytest.raises(AcquisitionError, match='http_404'):
        routine.acquire_sources((2026,), missing_finished_list)


def test_stale_baseline_stops_report(tmp_path, monkeypatch):
    source, baseline = fixture(tmp_path, (2026,))
    target = {'database':'nfl_research_dev'}
    snapshots = iter([(baseline, target), (baseline | {'snapshot_sha256':'0'*64}, target)])
    monkeypatch.setattr(routine, 'live_snapshot', lambda _: next(snapshots))
    state = tmp_path/'state'
    assert routine.main(['--season','2026','--dry-run','--state-dir',str(state),
                         '--manifest',str(source),'--manifest-sha256',routine.digest(source.read_bytes())]) == 2
    assert not list(state.glob('run-*/review.json'))
    assert list(state.glob('run-*/acquisition.json'))


@pytest.mark.parametrize('import_database', ['nfl_research_dev'], indirect=True)
@pytest.mark.parametrize('importer', ['nfl-research-prod', 'nfl-research-dev'], indirect=True)
def test_disposable_postgresql_routine_apply_and_recovery(import_database, importer, tmp_path, monkeypatch):
    stats_writer, api, endpoint, _, teams = importer
    assert api.url.database == 'nfl_research_dev'
    assert import_database.url.database == 'nfl_research_dev'
    snapshot_data = protected_rows(import_database)
    project = endpoint['compose_project']
    production = ['--production'] if project.endswith('-prod') else []
    role_env = 'PROD' if production else 'DEV'
    api_suffix = '_PROD' if production else ''

    def compose_container(service, *, project=project):
        assert service in ('db', 'api')
        return {'NetworkSettings': {'Networks': {f'{project}_database': {'IPAddress': endpoint['host']}}},
                'Id': 'fixture'}

    monkeypatch.setattr(routine.development, 'compose_container', compose_container)
    run = subprocess.run
    def execute(argv, **kwargs):
        assert argv[:4] == ['docker','exec','fixture','python']
        return run([sys.executable, *argv[4:]], cwd=ROOT, env=os.environ | {
            'APP_DB_NAME':api.url.database, 'APP_DB_USER':'nfl_api', 'APP_DB_PASSWORD':API_PASSWORD,
        }, **kwargs)
    monkeypatch.setattr(routine, 'subprocess', SimpleNamespace(run=execute, SubprocessError=subprocess.SubprocessError))

    files = Files(tmp_path)
    files.csv('games.csv', [
        game(game_id=f'2026_{week:02d}_LV_KC', week=str(week), home_team='KC', away_team='LV')
        for week in (1, 2)
    ], 'schedule')
    files.csv('stats_player_week_2026.csv', [
        player(player_id='00-0099998', game_id='2026_01_LV_KC', team='LV', opponent_team='KC'),
    ], 'stats_player')
    completion_file(files, ['2026_02_LV_KC'])
    for name, (_, url, _, _) in routine.sources_for((2026,)).items():
        files.manifest['files'][name]['url'] = url
    manifest = tmp_path/'fixture-manifest.json'
    manifest.write_text(json.dumps(files.manifest))
    state = tmp_path/'state'
    def counts():
        with import_database.connect() as connection:
            return connection.exec_driver_sql("""
                SELECT (SELECT count(*) FROM public.players),
                       (SELECT count(*) FROM public.player_identifiers),
                       (SELECT count(*) FROM public.player_game_stats_accepted),
                       (SELECT count(*) FROM public.source_artifacts)
            """).one()
    before = counts()
    assert routine.main([*production, '--season','2026','--dry-run','--state-dir',str(state),
                         '--manifest',str(manifest),'--manifest-sha256',routine.digest(manifest.read_bytes())]) == 0
    report = json.loads(next(state.glob('run-*/review.json')).read_bytes())
    assert report['records']['deferred'][0]['reasons'] == ['completion_evidence_missing']
    assert protected_rows(import_database) == snapshot_data and counts() == before


    role = routine.development.PRODUCTION_WRITER if production else routine.development.WRITER
    password = 'SYNTHETIC_ROUTINE_IDENTITY_WRITER_PASSWORD'
    with import_database.begin() as connection:
        from ingestion.player_stats.production_setup import provision_sql
        connection.exec_driver_sql(provision_sql(role, endpoint['writer'], [role]))
        connection.exec_driver_sql(f"ALTER ROLE {role} LOGIN PASSWORD '{scram_verifier(password)}'")
        connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
        connection.exec_driver_sql((ROOT / 'offline/player_search_projection.sql').read_text())
        new_schedule = artifact(connection, 'schedule')
        for year in (2024, 2025):
            insert(connection, Game, id=uuid4(), provider='nflverse', source_game_id=f'{year}_01_LV_KC',
                   season=year, week=1, season_type='REG', game_type='REG', home_team_id=teams['KC'],
                   away_team_id=teams['LV'], source_home_team='KC', source_away_team='LV',
                   source_artifact_id=new_schedule, source_record_sha256=HASH)
        connection.exec_driver_sql("""
            UPDATE public.games SET status='FINAL', final_evidence_url='https://example.invalid/synthetic',
                final_verified_at=now(), reported_home_score=20, reported_away_score=14
            WHERE source_game_id='2026_02_LV_KC'
        """)
    with import_database.begin() as connection:
        connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
        cfg = Config(str(ROOT / 'alembic.ini'))
        cfg.attributes['connection'] = connection
        command.downgrade(cfg, '0005_team_punts')
        before_identifiers = connection.exec_driver_sql(
            'SELECT * FROM public.player_identifiers ORDER BY external_id'
        ).all()
        command.upgrade(cfg, 'head')
        assert connection.exec_driver_sql(
            'SELECT * FROM public.player_identifiers ORDER BY external_id'
        ).all() == before_identifiers
    snapshot_data = protected_rows(import_database)
    identity = create_engine(api.url.set(username=role, password=password), hide_parameters=True)
    monkeypatch.setattr(storage, 'verify_compose', lambda target: None)

    @contextmanager
    def transport(endpoint):
        assert endpoint['compose_project'] == project
        yield {'host': api.url.host, 'port': api.url.port}

    monkeypatch.setattr(routine_apply, 'compose_transport', transport)
    monkeypatch.setenv(f'NFL_PLAYER_ROUTINE{api_suffix}_API_PASSWORD', API_PASSWORD)
    for key, engine in ((f'NFL_IDENTITY_{role_env}_WRITER_URL', identity), (f'NFL_PLAYER_STATS_{role_env}_WRITER_URL', stats_writer)):
        relay_url = engine.url.set(host=endpoint['host'], port=endpoint['port'])
        monkeypatch.setenv(key, relay_url.render_as_string(hide_password=False))
    open_phase = routine_apply.open_phase

    completion_file(files, ['2024_01_LV_KC', '2025_01_LV_KC'])
    files.csv('games.csv', [
        game(game_id=f'{year}_{week:02d}_LV_KC', season=str(year), week=str(week), home_team='KC', away_team='LV')
        for year in routine.SEASONS for week in ((1, 2) if year == 2026 else (1,))
    ], 'schedule')

    def capture(stamp, changed='-2'):
        for year in routine.SEASONS:
            rows = [player(player_id=NEW, game_id=f'{year}_01_LV_KC', season=str(year),
                           team='KC' if year == 2025 else 'LV', opponent_team='LV' if year == 2025 else 'KC',
                           rushing_yards=changed, position='RB', position_group='RB')]
            if year == 2026:
                rows.extend(player(player_id=key, game_id='2026_02_LV_KC', week='2', team='LV',
                                   opponent_team='KC', position='RB', position_group='RB')
                            for key in (NEW, ''))
            files.csv(f'stats_player_week_{year}.csv', rows, 'stats_player')
        for name, (_, url, _, _) in routine.sources_for(routine.SEASONS).items():
            receipt = files.manifest['files'][name]
            receipt['url'] = url
            receipt['publisher_metadata'] = {'updated_at':stamp, 'browser_download_url':url, 'size':receipt['bytes'],
                                             'digest':'sha256:'+receipt['sha256']}
        manifest.write_text(json.dumps(files.manifest))
        return routine.digest(manifest.read_bytes())

    original_manifest = capture('2026-11-24T01:00:00Z')
    authority = ['--state-dir', str(state)]

    def review_and_apply():
        return routine.main([*production, *authority])

    def acquire(seasons, _fetch):
        files, payloads, _ = routine.replay_sources(seasons, manifest, original_manifest)
        return files, payloads

    monkeypatch.setattr(routine, 'acquire_sources', acquire)
    monkeypatch.setattr(routine.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(routine.sys.stdout, 'isatty', lambda: True)

    def apply(manifest_pin, *scope):
        return routine.main([*production, *scope, *authority,
                             '--manifest',str(manifest),'--manifest-sha256',manifest_pin])

    @contextmanager
    def fail_statistics(target, phase, **kwargs):
        if phase == 'statistics':
            raise ValueError('synthetic_interruption_after_identity')
        with open_phase(target, phase, **kwargs) as context:
            yield context

    try:
        with identity.begin() as connection:
            reject(connection, '42501', lambda: connection.exec_driver_sql(
                "UPDATE public.players SET display_name='unexpected'"))
        identity.dispose()
        with stats_writer.begin() as connection:
            reject(connection, '42501', lambda: connection.exec_driver_sql(
                "INSERT INTO public.players (id) VALUES (gen_random_uuid())"))
        stats_writer.dispose()

        monkeypatch.setattr('builtins.input', lambda _: '')
        assert review_and_apply() == 4
        assert counts()[:3] == (1, 1, 0)

        def change_reviewed_manifest(_):
            run = max(state.glob('run-*/review.json'), key=lambda path: path.stat().st_mtime_ns).parent
            with (run / 'manifest.json').open('ab') as stream:
                stream.write(b' ')
            return 'yes'

        monkeypatch.setattr('builtins.input', change_reviewed_manifest)
        assert review_and_apply() == 2
        assert counts()[:3] == (1, 1, 0)

        write_identity_receipt = player_identity_apply.private_json

        def interrupt_before_identity_commit(path, value):
            if path.name == 'commit-intent.json':
                raise ValueError('synthetic_precommit_interruption')
            write_identity_receipt(path, value)

        monkeypatch.setattr('builtins.input', lambda _: 'yes')
        monkeypatch.setattr(player_identity_apply, 'private_json', interrupt_before_identity_commit)
        assert review_and_apply() == 2
        rolled_back, = routine_apply.outstanding_journals(state)
        assert rolled_back.name == 'identity'
        assert counts()[:3] == (1, 1, 0)
        assert routine.main([*production, '--recover', rolled_back.parent.name, *authority]) == 0
        assert (rolled_back / 'rolled-back.json').exists()
        monkeypatch.setattr(player_identity_apply, 'private_json', write_identity_receipt)

        verify_identity = player_identity_apply.verify
        def lose_identity_acknowledgement(*args, **kwargs):
            raise ValueError('synthetic_lost_identity_acknowledgement')
        monkeypatch.setattr(player_identity_apply, 'verify', lose_identity_acknowledgement)
        monkeypatch.setattr(routine_apply, 'open_phase', open_phase)
        monkeypatch.setattr('builtins.input', lambda _: 'yes')
        assert review_and_apply() == 2
        identity_phase, = routine_apply.outstanding_journals(state)
        assert identity_phase.name == 'identity' and (identity_phase/'commit-intent.json').is_file()
        assert counts()[:3] == (2, 2, 0)
        monkeypatch.setattr(player_identity_apply, 'verify', verify_identity)
        assert routine.main([*production, '--recover',identity_phase.parent.name,*authority]) == 0

        monkeypatch.setattr(routine_apply, 'open_phase', fail_statistics)
        assert apply(original_manifest) == 2
        assert counts()[:3] == (2, 2, 0)
        assert len(list(state.glob('run-*/identity/verified.json'))) == 1
        monkeypatch.setattr(routine_apply, 'open_phase', open_phase)

        write_stats_receipt = storage.private_json

        def interrupt_before_statistics_commit(path, value):
            if path.name == 'commit-intent.json':
                raise ValueError('synthetic_precommit_interruption')
            write_stats_receipt(path, value)

        monkeypatch.setattr(storage, 'private_json', interrupt_before_statistics_commit)
        assert apply(original_manifest) == 2
        rolled_back, = routine_apply.outstanding_journals(state)
        assert rolled_back.name == 'statistics' and counts()[:3] == (2, 2, 0)
        assert routine.main([*production, '--recover', rolled_back.parent.name, *authority]) == 0
        assert (rolled_back / 'rolled-back.json').exists()
        monkeypatch.setattr(storage, 'private_json', write_stats_receipt)

        verify = storage.verify_snapshot
        def lose_acknowledgement(engine, plan, expected=None):
            if expected is not None:
                raise ValueError('synthetic_lost_acknowledgement')
            return verify(engine, plan)
        monkeypatch.setattr(storage, 'verify_snapshot', lose_acknowledgement)
        assert apply(original_manifest) == 2
        assert counts()[:3] == (2, 2, 3)
        phase, = routine_apply.outstanding_journals(state)
        assert apply(original_manifest) == 2
        monkeypatch.setattr(storage, 'verify_snapshot', verify)
        assert routine.main([*production, '--recover',phase.parent.name,*authority]) == 0
        assert (phase/'verified.json').exists()
        (phase / 'verified.json').rename(phase / 'new-version-verified.json')
        for receipt in (phase.parent / 'authority.json', phase / 'pending.json', phase / 'commit-intent.json'):
            legacy = json.loads(receipt.read_bytes())
            legacy.pop('routine_version')
            legacy['target']['revision'] = routine.development.SCHEMA
            legacy['policy_sha256'] = HASH
            receipt.write_text(json.dumps(legacy))
        assert routine.main([*production, '--recover', phase.parent.name, *authority]) == 0
        assert json.loads((phase / 'verified.json').read_bytes())['policy_sha256'] == HASH

        monkeypatch.setattr('builtins.input', lambda _: pytest.fail('idempotent replay must not prompt'))
        assert apply(original_manifest) == 0
        assert counts()[:3] == (2, 2, 3)
        assert apply(original_manifest, '--season','2026') == 0
        assert counts()[:3] == (2, 2, 3)

        newer = capture('2026-11-25T01:00:00Z', changed='-4')
        assert apply(original_manifest) == 2
        monkeypatch.setattr('builtins.input', lambda _: 'yes')
        assert apply(newer) == 0
        assert counts()[:3] == (2, 2, 3)
        with import_database.connect() as connection:
            assert connection.exec_driver_sql(f"""
                SELECT approval_sha256 IS NULL AND length(review_sha256) = 64 AND length(manifest_sha256) = 64
                FROM public.player_identifiers WHERE external_id = '{NEW}'
            """).scalar_one()
            assert connection.exec_driver_sql("""
                SELECT kind, count(*) FROM public.player_game_stat_selection_events GROUP BY kind ORDER BY kind
            """).all() == [('INSERT',3), ('REPLACE',2)]
        old_plan = json.loads((phase.parent/'statistics-plan.json').read_bytes())
        with pytest.raises(ValueError, match='stale_api_baseline'):
            storage.apply_statistics_review(
                stats_writer, api, lambda: pytest.fail('stale plan must fail before replay'),
                old_plan, lambda: None, None, state/'stale-attempt',
            )
        assert not (state/'stale-attempt').exists()
        assert protected_rows(import_database) == snapshot_data

        settings = Settings().model_copy(update=dict(db_name=api.url.database, db_user='nfl_api',
                                                    db_password=SecretStr(API_PASSWORD)))
        with TestClient(create_app(settings)) as client:
            response = client.get('/api/players', params={'search':NEW})
            assert response.status_code == 200, response.text
            player_id = response.json()['data'][0]['player_id']
            response = client.get(f'/api/players/{player_id}/games')
            assert response.status_code == 200, response.text
            logged = response.json()['data']
            assert len(logged) == 3
            assert {(row['season'], row['rushing_yards'], row['team']['id'], row['status'])
                    for row in logged} == {
                (2024,-4,str(teams['LV']),'UNKNOWN'),
                (2025,-4,str(teams['KC']),'UNKNOWN'),
                (2026,0,str(teams['LV']),'FINAL'),
            }
    finally:
        identity.dispose()


@pytest.mark.parametrize('body', [
    '', 'game_id\n', 'wrong_header\n2026_01_ARI_BUF\n', 'game_id\n2026_01_ARI_BUF,extra\n',
    'game_id\n2026_01_ARI_BUF\n2026_01_ARI_BUF\n',
])
def test_malformed_finished_game_list(body):
    with pytest.raises(ValueError, match='malformed_finished_game_list'):
        routine.finished_games(body.encode())


def test_completion_checks_postseason_and_schedule_conflicts(tmp_path, monkeypatch):
    files = Files(tmp_path)
    manifest, baseline = fixture(tmp_path, (2026,))
    canonical = baseline['games']
    for row, week in zip(canonical, (19, 20, 21)):
        row.update(source_game_id=f'2026_{week}_ARI_BUF', week=week, season_type='POST', status='UNKNOWN')
    baseline = snapshot(baseline['teams'], baseline['aliases'], canonical, [2026],
                        player_mappings=baseline['player_mappings'], accepted=[])
    files.csv('games.csv', [
        game(game_id='2026_19_ARI_BUF', week='19', game_type='WC'),
        game(game_id='2026_20_ARI_BUF', week='20', game_type='DIV', home_score='', away_score=''),
        game(game_id='2026_21_ARI_BUF', week='21', game_type='CON', home_team='ARI', away_team='BUF'),
    ], 'schedule')
    files.csv('stats_player_week_2026.csv', [
        player(game_id=f'2026_{week}_ARI_BUF', week=str(week), season_type='POST',
               player_id=key, position='RB', position_group='RB')
        for week in (19, 20, 21) for key in (GSIS, NEW)
    ], 'stats_player')
    completion_file(files, [row['source_game_id'] for row in canonical])
    for name, (_, url, _, _) in routine.sources_for((2026,)).items():
        files.manifest['files'][name]['url'] = url
    manifest.write_text(json.dumps(files.manifest))
    monkeypatch.setattr(routine, 'live_snapshot', lambda _: (baseline, {'database': 'nfl_research_dev'}))
    state = tmp_path / 'state'
    args = ['--season', '2026', '--state-dir', str(state), '--manifest', str(manifest),
            '--manifest-sha256', routine.digest(manifest.read_bytes())]
    assert routine.main([*args, '--dry-run']) == 0
    review = json.loads(next(state.glob('run-*/review.json')).read_bytes())
    assert review['new_identity_candidates'] == []
    candidate, = review['records']['new_candidate']
    assert candidate['candidate']['season_type'] == 'POST'
    assert candidate['candidate']['game_status'] == 'UNKNOWN'
    assert review['counts']['deferred'] == 5
    assert {row['reasons'][0] for row in review['records']['deferred']} == {
        'insufficient_distinct_canonical_games', 'completion_schedule_scores_missing', 'completion_schedule_mismatch',
    }
    finished_path = tmp_path / routine.FINISHED
    with finished_path.open('a') as handle:
        handle.write('2026_22_ARI_BUF\n')
    assert routine.main([*args, '--dry-run']) == 2
    finished_path.unlink()
    assert routine.main([*args, '--dry-run']) == 2


@pytest.mark.parametrize('import_database', ['nfl_research_dev'], indirect=True)
def test_provisioning_both_missing_development_writers(import_database, monkeypatch):
    from ingestion.player_stats import production_setup
    from ingestion.player_stats.planning import target as stats_target

    with import_database.begin() as connection:
        host, port = connection.exec_driver_sql('SELECT host(inet_server_addr()), inet_server_port()').one()
        target = stats_target(host, port, routine.development.DATABASE)
        target['revision'] = routine.development.ROUTINE_SCHEMA
        connection.exec_driver_sql('SET LOCAL ROLE nfl_owner')
        if connection.exec_driver_sql("SELECT to_regclass('public.player_identity_export_v1')").scalar() is None:
            connection.exec_driver_sql((ROOT / 'offline/player_read_projections.sql').read_text())
        connection.exec_driver_sql('RESET ROLE')

        identity = routine.development.WRITER
        statistics = target['writer']
        connection.exec_driver_sql(production_setup.provision_sql(identity, statistics, [identity, statistics]))
        credentials = {'NFL_PLAYER_ROUTINE_API_PASSWORD': API_PASSWORD}
        for role, key in zip((identity, statistics), production_setup.CREDENTIALS[False][1:]):
            password = f'synthetic_writer_password_{role}'
            connection.exec_driver_sql(f"ALTER ROLE {role} LOGIN PASSWORD '{scram_verifier(password)}'")
            credentials[key] = import_database.url.set(
                username=role, password=password, host=host, port=port,
            ).render_as_string(hide_password=False)

    @contextmanager
    def transport(_):
        yield {'host': import_database.url.host, 'port': import_database.url.port}

    monkeypatch.setattr(routine_apply, 'compose_transport', transport)
    production_setup.verify_writers(target, credentials)
