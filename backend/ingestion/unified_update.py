"""Run the existing guarded NFL update workflows in dependency order."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from ingestion.player_stats import routine
from ingestion.player_stats.routine_apply import Policy, outstanding_journals, routine_lock
from offline.player_admission import pinned_json
from offline.player_identity_apply import private_json
from offline.player_identity_development import PROJECT, PRODUCTION_PROJECT, approved_window


ROOT = Path(__file__).resolve().parents[2]
CREDENTIALS = {
    False: ('NFL_PLAYER_ROUTINE_API_PASSWORD', 'NFL_IDENTITY_DEV_WRITER_URL', 'NFL_PLAYER_STATS_DEV_WRITER_URL'),
    True: ('NFL_PLAYER_ROUTINE_PROD_API_PASSWORD', 'NFL_IDENTITY_PROD_WRITER_URL', 'NFL_PLAYER_STATS_PROD_WRITER_URL'),
}


def private_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
        raise ValueError('private_operator_file_required')
    return path


def config_directory(production):
    environment = 'production' if production else 'development'
    return Path.home() / '.config/nfl-research/player-update' / environment


def player_configuration(production):
    project = PRODUCTION_PROJECT if production else PROJECT
    config = config_directory(production)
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
    approved = policy.check()
    if outstanding_journals(state):
        raise ValueError('indeterminate_player_run_requires_recovery')

    credentials = {}
    credential_file = config / 'credentials.json'
    if credential_file.exists() or credential_file.is_symlink():
        credentials = json.loads(private_file(credential_file).read_bytes())
        if (not isinstance(credentials, dict) or set(credentials) - set(CREDENTIALS[production])
                or any(not isinstance(value, str) or not value for value in credentials.values())):
            raise ValueError('invalid_player_credentials_file')
    if production and approved.get('writer_password_expiry') == 'policy_expiry' and set(credentials) != set(CREDENTIALS[True]):
        raise ValueError('production_setup_credentials_required')
    return policy, credentials


def review_production_policy(target, state, previous):
    def ask(label, key):
        old = previous.get(key)
        value = input(f'{label} [{old}]: ' if old else f'{label}: ').strip() or old
        if not value:
            raise ValueError('production_policy_field_required')
        return value

    print('Review the production player policy. Historical bounds are optional and permit UNKNOWN only within their approved scope.')
    historical = json.dumps(previous.get('historical_weeks', {}), sort_keys=True)
    record = {
        'version': 1, 'approved': True, 'scope': 'routine_private_player_ingestion',
        'approver': ask('Approver', 'approver'),
        'reference': ask('Policy approval reference', 'reference'),
        'rights_basis': ask('Approved source-use and full-row retention basis', 'rights_basis'),
        'archive_scope': ask('Approved private archive and retention scope', 'archive_scope'),
        'backup_reference': ask('Verified backup or restore rehearsal reference', 'backup_reference'),
        'valid_from': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'expires_at': input('Approval expiry in UTC (YYYY-MM-DDTHH:MM:SSZ): ').strip(),
        'writer_password_expiry': 'policy_expiry',
        'target': target, 'state_dir': str(state), 'seasons': list(routine.SEASONS),
        'source_urls': {name: spec[1] for name, spec in routine.sources_for(routine.SEASONS).items()},
        'retain_full_weekly_rows': True, 'accepts_weekly_only_identity_risk': True,
        'accepts_restricted_writer_boundary': True,
        'historical_weeks': json.loads(input(f'Approved historical bounds JSON [{historical}]: ').strip() or historical),
    }
    approved_window(record)
    data = (json.dumps(record, indent=2, sort_keys=True) + '\n').encode()
    pin = routine.digest(data)
    print(data.decode(), end='')
    print(f'Policy SHA-256 {pin}')
    if input('Approve this exact policy, including the three acceptance flags? [y/N] ').strip().lower() not in ('y', 'yes'):
        raise ValueError('production_policy_declined')
    return data, pin


def setup_production():
    from ingestion.player_stats.production_setup import configure_writers

    config = config_directory(True)
    config.mkdir(parents=True, mode=0o700, exist_ok=True)
    if config.is_symlink() or config.stat().st_uid != os.geteuid() or config.stat().st_mode & 0o077:
        raise ValueError('private_production_configuration_directory_required')
    if 'NFL_PLAYER_ROUTINE_PROD_POLICY' in os.environ or 'NFL_PLAYER_ROUTINE_PROD_POLICY_SHA256' in os.environ:
        raise ValueError('unset_production_policy_overrides_for_setup')
    policy_path, pin_path = config / 'policy.json', config / 'policy.sha256'
    previous = {}
    if any(path.exists() or path.is_symlink() for path in (policy_path, pin_path)):
        previous = pinned_json(private_file(policy_path).read_bytes(), private_file(pin_path).read_text().strip(), 'standing_policy')
        if previous['target']['compose_project'] != PRODUCTION_PROJECT:
            raise ValueError('production_target_required')
    state = Path(previous.get('state_dir', Path.home() / '.local/state/nfl-research-private/player-updater-prod')).resolve()
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    if state.stat().st_uid != os.geteuid() or state.stat().st_mode & 0o077:
        raise ValueError('private_state_directory_required')
    with routine_lock(state):
        if outstanding_journals(state):
            raise ValueError('indeterminate_player_run_requires_recovery')
        _, target = routine.live_snapshot(routine.SEASONS, project=PRODUCTION_PROJECT)
        data, pin = review_production_policy(target, state, previous)
        with tempfile.TemporaryDirectory(dir=config) as directory:
            staging = Path(directory)
            (staging / 'policy.json').write_bytes(data)
            (staging / 'policy.json').chmod(0o600)
            (staging / 'policy.sha256').write_text(pin + '\n')
            (staging / 'policy.sha256').chmod(0o600)
            policy = Policy(staging / 'policy.json', pin, state, project=PRODUCTION_PROJECT).check(target)
            _, deadline = approved_window(policy)
            if input('Provision or rotate both restricted production logins until this policy expires? [y/N] ').strip().lower() not in ('y', 'yes'):
                raise ValueError('production_writer_setup_declined')

            def save(credentials):
                private_json(staging / 'credentials.json', credentials)
                for name in ('credentials.json', 'policy.json', 'policy.sha256'):
                    (staging / name).replace(config / name)

            configure_writers(target, deadline, save)
    print('Production player policy and writer logins verified and saved. Run ./scripts/update-nfl.sh --production to update data.')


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
    parser.add_argument('--setup', action='store_true', help='Approve and configure production player credentials without importing')
    args = parser.parse_args(argv)
    if args.setup and not args.production:
        parser.error('--setup requires --production')
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('An interactive terminal is required for import approvals.')
    environment = 'Production' if args.production else 'Development'
    deployment = ['--production'] if args.production else []
    schedule_target = '--production' if args.production else '--development'
    results = {'Schedule and team statistics': 'Not run', 'Player statistics': 'Not run'}
    stage = 'Setup'
    try:
        if args.setup:
            setup_production()
            return 0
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
        policy_bound = args.production and policy.check().get('writer_password_expiry') == 'policy_expiry'
        player_credentials = {} if policy_bound else {
            key: os.environ[key] for key in CREDENTIALS[args.production] if key in os.environ
        }
        result = run_updater('update-nfl-player-data.sh', player_args, schedule_env | credentials | player_credentials)
        results[stage] = outcome(result)
        return result
    except (KeyboardInterrupt, EOFError):
        if stage in results:
            results[stage] = outcome(130)
        print(f'\n{stage} interrupted. Review any pending journal before retrying.', file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, SQLAlchemyError) as error:
        if stage in results:
            results[stage] = outcome(2)
        reason = str(error) if isinstance(error, ValueError) and routine.re_safe_reason(str(error)) else type(error).__name__
        print(f'{stage} stopped ({reason}). Check the private configuration or updater journal.', file=sys.stderr)
        if args.production and not args.setup and reason in (
            'private_operator_file_required', 'development_approval_outside_window', 'production_setup_credentials_required'
        ):
            print('For initial setup or policy renewal, run ./scripts/update-nfl.sh --production --setup.', file=sys.stderr)
        return 2
    finally:
        if not args.setup:
            print(f'\n{environment} update summary')
            for name, result in results.items():
                print(f'{name}: {result}')


if __name__ == '__main__':
    raise SystemExit(main())
