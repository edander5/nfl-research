"""Test orchestration with synthetic configuration and updater results."""
from types import SimpleNamespace

import pytest

from ingestion import unified_update as module
from ingestion.player_stats import production_setup


@pytest.mark.parametrize('production', [False, True])
@pytest.mark.parametrize('schedule_code', [0, 2, 4, 130])
def test_unified_stages_share_target_and_stop_on_nonzero(monkeypatch, tmp_path, capsys, production, schedule_code):
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    deployment = ['--production'] if production else []
    key = production_setup.CREDENTIALS[production][0]
    monkeypatch.setenv(key, 'private-fixture')
    state_key = 'NFL_PLAYER_ROUTINE_PROD_STATE_DIR' if production else 'NFL_PLAYER_ROUTINE_STATE_DIR'
    monkeypatch.setenv(state_key, str(tmp_path))
    calls = []

    def run(argv, env, **_):
        if argv[0].endswith('/update-nfl-data.sh'):
            assert argv[1:] == ['--production' if production else '--development', '--sequential']
            assert key not in env
            calls.append('schedule')
            return SimpleNamespace(returncode=schedule_code)
        assert argv[0].endswith('/update-nfl-player-data.sh')
        assert argv[1:] == deployment
        assert env[state_key] == str(tmp_path)
        assert env[key] == 'private-fixture'
        calls.append('player')
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr(module.subprocess, 'run', run)
    assert module.main(deployment) == (schedule_code or 4)
    assert calls == (['schedule'] if schedule_code else ['schedule', 'player'])
    output = capsys.readouterr().out
    assert f"Player statistics: {'Not run' if schedule_code else 'Declined'}" in output
    assert 'private-fixture' not in output


@pytest.mark.parametrize('production', [False, True])
def test_pending_player_journal_stops_before_schedule(monkeypatch, tmp_path, production):
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    state_key = 'NFL_PLAYER_ROUTINE_PROD_STATE_DIR' if production else 'NFL_PLAYER_ROUTINE_STATE_DIR'
    monkeypatch.setenv(state_key, str(tmp_path))
    phase = tmp_path / 'run-fixture1' / 'statistics'
    phase.mkdir(parents=True)
    (phase / 'pending.json').write_text('{}')
    monkeypatch.setattr(module, 'run_updater', lambda *_: pytest.fail('unexpected updater call'))
    assert module.main(['--production'] if production else []) == 2


@pytest.mark.parametrize('production', [False, True])
def test_unified_refreshes_availability_after_successful_updates(monkeypatch, tmp_path, capsys, production):
    monkeypatch.setattr(module.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(module.sys.stdout, 'isatty', lambda: True)
    state_key = 'NFL_PLAYER_ROUTINE_PROD_STATE_DIR' if production else 'NFL_PLAYER_ROUTINE_STATE_DIR'
    monkeypatch.setenv(state_key, str(tmp_path))
    calls = []

    def run(argv, env, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=2 if argv[0] == 'docker' else 0)

    monkeypatch.setattr(module.subprocess, 'run', run)
    assert module.main(['--production'] if production else []) == 2
    assert [call[0].rsplit('/', 1)[-1] for call in calls] == [
        'update-nfl-data.sh', 'update-nfl-player-data.sh', 'docker',
    ]
    assert calls[-1][-3:] == ['python', '-m', 'ingestion.availability']
    assert ('compose.production.yaml' in calls[-1]) is production
    assert 'Depth charts and injuries: Stopped (exit 2)' in capsys.readouterr().out
