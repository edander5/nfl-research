"""Run the existing guarded NFL update workflows in dependency order."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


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


def refresh_availability(production, env):
    compose = ['docker', 'compose', '--project-name', 'nfl-research-prod' if production else 'nfl-research-dev',
               '--env-file', '.env.production' if production else '.env', '-f', 'compose.yaml']
    if production:
        compose.extend(['-f', 'compose.production.yaml'])
        private_keys = {'POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'API_DB_PASSWORD', 'INGEST_DB_PASSWORD'}
        env = {key: value for key, value in env.items() if key not in private_keys}
    result = subprocess.run([
        *compose, '--profile', 'scheduler', 'run', '--build', '--rm', '--no-deps', '-T', 'scheduler',
        'python', '-m', 'ingestion.availability',
    ], cwd=ROOT, env=env, check=False).returncode
    return 128 - result if result < 0 else result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--production', action='store_true', help='Update the private production deployment')
    args = parser.parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('An interactive terminal is required for import approvals.')
    environment = 'Production' if args.production else 'Development'
    deployment = ['--production'] if args.production else []
    schedule_target = '--production' if args.production else '--development'
    results = {'Schedule and team statistics': 'Not run', 'Player statistics': 'Not run',
               'Depth charts and injuries': 'Not run'}
    from ingestion.player_stats.production_setup import CREDENTIALS
    from ingestion.player_stats.routine import state_directory
    from ingestion.player_stats.routine_apply import outstanding_journals

    stage = 'Schedule and team statistics'
    try:
        if outstanding_journals(state_directory(args.production)):
            results['Player statistics'] = 'Recovery required'
            print('Resolve the pending player journal before running the unified update.', file=sys.stderr)
            return 2
        print(f'NFL data update ({environment})', flush=True)
        schedule_env = {key: value for key, value in os.environ.items()
                        if key not in (*CREDENTIALS[False], *CREDENTIALS[True])}
        result = run_updater('update-nfl-data.sh', [schedule_target, '--sequential'], schedule_env)
        results[stage] = outcome(result)
        if result:
            return result
        stage = 'Player statistics'
        result = run_updater('update-nfl-player-data.sh', deployment, os.environ)
        results[stage] = outcome(result)
        if result:
            return result
        stage = 'Depth charts and injuries'
        result = refresh_availability(args.production, schedule_env)
        results[stage] = outcome(result)
        return result
    except (KeyboardInterrupt, EOFError):
        if stage in results:
            results[stage] = outcome(130)
        print(f'\n{stage} interrupted. Review any pending journal before retrying.', file=sys.stderr)
        return 130
    except (OSError, subprocess.SubprocessError) as error:
        results[stage] = outcome(2)
        print(f'{stage} stopped ({type(error).__name__}). Check the updater journal.', file=sys.stderr)
        return 2
    finally:
        print(f'\n{environment} update summary')
        for name, result in results.items():
            print(f'{name}: {result}')


if __name__ == '__main__':
    raise SystemExit(main())
