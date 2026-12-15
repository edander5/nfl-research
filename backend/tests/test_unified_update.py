"""Test orchestration with synthetic configuration and updater results."""
import json
from types import SimpleNamespace

import pytest

from ingestion import unified_update as module
from ingestion.player_stats.routine import digest


@pytest.mark.parametrize('production', [False, True])
@pytest.mark.parametrize('schedule_code', [0, 2, 4, 130])
def test_unified_stages_share_target_and_stop_on_nonzero(monkeypatch, tmp_path, capsys, production, schedule_code):
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    deployment = ['--production'] if production else []
    policy = SimpleNamespace(path=tmp_path / 'policy.json', sha256='test-pin', state_dir=tmp_path)
    key = module.CREDENTIALS[production][0]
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
    validated = SimpleNamespace(check=lambda: None)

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
