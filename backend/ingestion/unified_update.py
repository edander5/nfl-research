"""Run the existing guarded NFL update workflows in dependency order."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from ingestion.player_stats import routine
from ingestion.player_stats.routine_apply import Policy, outstanding_journals
from offline.player_admission import pinned_json
from offline.player_identity_development import PROJECT, PRODUCTION_PROJECT


ROOT = Path(__file__).resolve().parents[2]
CREDENTIALS = {
    False: ('NFL_PLAYER_ROUTINE_API_PASSWORD', 'NFL_IDENTITY_DEV_WRITER_URL', 'NFL_PLAYER_STATS_DEV_WRITER_URL'),
    True: ('NFL_PLAYER_ROUTINE_PROD_API_PASSWORD', 'NFL_IDENTITY_PROD_WRITER_URL', 'NFL_PLAYER_STATS_PROD_WRITER_URL'),
}


def private_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
        raise ValueError('private_operator_file_required')
    return path


def player_configuration(production):
    environment = 'production' if production else 'development'
    project = PRODUCTION_PROJECT if production else PROJECT
    config = Path.home() / '.config/nfl-research/player-update' / environment
    prefix = 'NFL_PLAYER_ROUTINE_PROD_POLICY' if production else 'NFL_PLAYER_ROUTINE_POLICY'
    path, pin = os.environ.get(prefix), os.environ.get(prefix + '_SHA256')
    if path is None and pin is None:
        path = config / 'policy.json'
        pin = private_file(config / 'policy.sha256').read_text().strip()
    if not path or not pin:
        raise ValueError('pinned_standing_policy_required')
    policy_path = private_file(Path(path).absolute())
    state = Path(pinned_json(policy_path.read_bytes(), pin, 'standing_policy')['state_dir'])
    if not state.is_absolute() or state != state.resolve():
        raise ValueError('canonical_player_state_directory_required')
    policy = Policy(policy_path, pin, state, project=project)
    policy.check()
    if outstanding_journals(state):
        raise ValueError('indeterminate_player_run_requires_recovery')

    credentials = {}
    credential_file = config / 'credentials.json'
    if credential_file.exists() or credential_file.is_symlink():
        credentials = json.loads(private_file(credential_file).read_bytes())
        if (not isinstance(credentials, dict) or set(credentials) - set(CREDENTIALS[production])
                or any(not isinstance(value, str) or not value for value in credentials.values())):
            raise ValueError('invalid_player_credentials_file')
    return policy, credentials


def outcome(code):
    if code == 0:
        return 'Complete'
    if code == 4:
        return 'Declined'
    if code == 130:
        return 'Interrupted'
    return f'Stopped (exit {code})'


def run_updater(script, args, env):
    code = subprocess.run([str(ROOT / 'scripts' / script), *args], env=env, check=False).returncode
    return 128 - code if code < 0 else code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--production', action='store_true', help='Update the private production deployment')
    args = parser.parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('An interactive terminal is required for import approvals.')
    environment = 'Production' if args.production else 'Development'
    deployment = ['--production'] if args.production else []
    schedule_target = '--production' if args.production else '--development'
    results = {'Schedule and team statistics': 'Not run', 'Player statistics': 'Not run'}
    stage = 'Setup'
    try:
        policy, credentials = player_configuration(args.production)
        print(f'NFL data update ({environment})', flush=True)
        stage = 'Schedule and team statistics'
        schedule_env = {key: value for key, value in os.environ.items()
                        if key not in (*CREDENTIALS[False], *CREDENTIALS[True])}
        result = run_updater('update-nfl-data.sh', [schedule_target, '--sequential'], schedule_env)
        results[stage] = outcome(result)
        if result:
            return result
        stage = 'Player statistics'
        player_args = [*deployment, '--backfill', '--review-and-apply', '--policy', str(policy.path),
                       '--policy-sha256', policy.sha256, '--state-dir', str(policy.state_dir)]
        player_credentials = {key: os.environ[key] for key in CREDENTIALS[args.production] if key in os.environ}
        result = run_updater('update-nfl-player-data.sh', player_args, schedule_env | credentials | player_credentials)
        results[stage] = outcome(result)
        return result
    except (KeyboardInterrupt, EOFError):
        if stage in results:
            results[stage] = outcome(130)
        print(f'\n{stage} interrupted. Review any pending journal before retrying.', file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError) as error:
        if stage in results:
            results[stage] = outcome(2)
        reason = str(error) if isinstance(error, ValueError) and routine.re_safe_reason(str(error)) else type(error).__name__
        print(f'{stage} stopped ({reason}). Check the private configuration or updater journal.', file=sys.stderr)
        return 2
    finally:
        print(f'\n{environment} update summary')
        for name, result in results.items():
            print(f'{name}: {result}')


if __name__ == '__main__':
    raise SystemExit(main())
