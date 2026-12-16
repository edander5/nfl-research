"""Test orchestration with synthetic configuration and updater results."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from ingestion import unified_update as module
from ingestion.player_stats import production_setup
from ingestion.player_stats.routine import digest


@pytest.mark.parametrize('production', [False, True])
@pytest.mark.parametrize('schedule_code', [0, 2, 4, 130])
def test_unified_stages_share_target_and_stop_on_nonzero(monkeypatch, tmp_path, capsys, production, schedule_code):
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    deployment = ['--production'] if production else []
    policy = SimpleNamespace(path=tmp_path / 'policy.json', sha256='test-pin', state_dir=tmp_path,
                             check=lambda: {'writer_password_expiry': 'policy_expiry'} if production else {})
    key = module.CREDENTIALS[production][0]
    if production:
        monkeypatch.setenv(key, 'stale-export')
    else:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(module, 'player_configuration', lambda _: (policy, {key: 'private-fixture'}))
    calls = []

    def run(argv, env, **_):
        if argv[0].endswith('/update-nfl-data.sh'):
            assert argv[1:] == ['--production' if production else '--development', '--sequential']
            assert key not in env
            calls.append('schedule')
            return SimpleNamespace(returncode=schedule_code)
        assert argv[0].endswith('/update-nfl-player-data.sh')
        assert argv[1:] == [*deployment, '--backfill', '--review-and-apply', '--policy', str(policy.path),
                            '--policy-sha256', policy.sha256, '--state-dir', str(policy.state_dir)]
        assert env[key] == 'private-fixture'
        calls.append('player')
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr(module.subprocess, 'run', run)
    assert module.main(deployment) == (schedule_code or 4)
    assert calls == (['schedule'] if schedule_code else ['schedule', 'player'])
    output = capsys.readouterr().out
    assert f"Player statistics: {'Not run' if schedule_code else 'Declined'}" in output
    assert 'private-fixture' not in output


def test_production_config_uses_independent_pin_and_approved_state(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('NFL_PLAYER_ROUTINE_PROD_POLICY', raising=False)
    monkeypatch.delenv('NFL_PLAYER_ROUTINE_PROD_POLICY_SHA256', raising=False)
    config = tmp_path / '.config/nfl-research/player-update/production'
    config.mkdir(parents=True, mode=0o700)
    state = tmp_path / 'approved-state'
    policy = config / 'policy.json'
    policy.write_text(json.dumps({'state_dir': str(state)}))
    policy.chmod(0o600)
    pin_file = config / 'policy.sha256'
    pin_file.write_text(digest(policy.read_bytes()) + '\n')
    pin_file.chmod(0o600)
    validated = SimpleNamespace(check=lambda: {})

    def check_policy(path, pin, state_dir, *, project):
        assert (path, pin, state_dir, project) == (policy, digest(policy.read_bytes()), state, 'nfl-research-prod')
        return validated

    monkeypatch.setattr(module, 'Policy', check_policy)
    assert module.player_configuration(True) == (validated, {})
    pending = state / 'run-fixture1' / 'identity' / 'pending.json'
    pending.parent.mkdir(parents=True)
    pending.write_text('{}')
    with pytest.raises(ValueError, match='indeterminate_player_run_requires_recovery'):
        module.player_configuration(True)
    policy.write_text(json.dumps({'state_dir': str(tmp_path / 'unapproved-state')}))
    with pytest.raises(ValueError, match='standing_policy_hash_changed'):
        module.player_configuration(True)


@pytest.mark.parametrize('approve_credentials', [False, True])
def test_guided_setup_pins_approved_policy_and_never_runs_import(monkeypatch, tmp_path, approve_credentials):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('NFL_PLAYER_ROUTINE_PROD_POLICY', raising=False)
    monkeypatch.delenv('NFL_PLAYER_ROUTINE_PROD_POLICY_SHA256', raising=False)
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    target = {'compose_project': module.PRODUCTION_PROJECT, 'database': 'nfl_research_dev', 'host': '172.20.0.2',
              'port': 5432, 'revision': '0004_player_identity_sources', 'reader': 'nfl_api'}
    monkeypatch.setattr(module.routine, 'live_snapshot', lambda *_args, **_kw: ({}, target))
    deadline = (datetime.now(timezone.utc) + timedelta(days=10)).replace(microsecond=0)
    answers = iter(['owner', 'approval', 'private use', 'private archive', 'backup rehearsal',
                    deadline.strftime('%Y-%m-%dT%H:%M:%SZ'), '', 'yes', 'yes' if approve_credentials else ''])
    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    monkeypatch.setattr(module, 'run_updater', lambda *_: pytest.fail('setup imported data'))

    def configure(endpoint, expires, save):
        assert approve_credentials and endpoint == target and expires == deadline
        save(dict.fromkeys(module.CREDENTIALS[True], 'synthetic'))

    monkeypatch.setattr(production_setup, 'configure_writers', configure)
    assert module.main(['--production', '--setup']) == (0 if approve_credentials else 2)
    config = module.config_directory(True)
    if not approve_credentials:
        assert not list(config.iterdir())
        return
    policy, credentials = module.player_configuration(True)
    assert policy.check()['writer_password_expiry'] == 'policy_expiry'
    assert credentials == dict.fromkeys(module.CREDENTIALS[True], 'synthetic')
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in config.iterdir())


@pytest.mark.parametrize('verified', [False, True])
def test_passwords_are_extended_only_after_read_only_verification(monkeypatch, verified):
    project = module.PRODUCTION_PROJECT
    deadline = datetime.now(timezone.utc) + timedelta(days=10)
    target = {'compose_project': project, 'database': 'nfl_research_dev', 'host': '172.20.0.2', 'port': 5432}
    monkeypatch.setattr(production_setup.development, 'compose_container', lambda service, **_: {
        'Id': service, 'NetworkSettings': {'Networks': {f'{project}_database': {'IPAddress': target['host']}}},
    })
    monkeypatch.setattr(production_setup.subprocess, 'run', lambda *_, **__: SimpleNamespace(stdout='synthetic_api'))
    calls = []
    monkeypatch.setattr(production_setup, 'admin_sql', lambda _, sql: calls.append(sql))

    def verify(endpoint, credentials):
        assert endpoint == target and credentials['NFL_PLAYER_ROUTINE_PROD_API_PASSWORD'] == 'synthetic_api'
        assert len(calls) == 1 and 'SCRAM-SHA-256$' in calls[0] and deadline.isoformat() not in calls[0]
        if not verified:
            raise ValueError('synthetic_authentication_failed')

    monkeypatch.setattr(production_setup, 'verify_writers', verify)
    saved = []
    if verified:
        production_setup.configure_writers(target, deadline, saved.append)
        assert calls[1].count(deadline.isoformat()) == 2 and len(saved) == 1
    else:
        with pytest.raises(ValueError, match='synthetic_authentication_failed'):
            production_setup.configure_writers(target, deadline, saved.append)
        assert calls[1].count('NOLOGIN PASSWORD NULL') == 2 and not saved
