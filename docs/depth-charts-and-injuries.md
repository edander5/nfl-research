# Depth Charts & Injuries

Game Preview shows offense, defense, and special teams for one team at a time.
Offensive formations start with QB, RB, and WR. When the source omits rank one
for a populated slot, the first listed player fills the Starter cell and their
details give the original rank and projected status. Separate receiver slots
retain their own players. Potential replacement markers come from the source
rank-based availability projection.

Q, D, and O come from the NFL injury report for the matchup week. IR comes from
the weekly roster's specific `R01` or `R48` code and takes precedence in the
badge when both feeds report a status. A blank badge means the app has no
applicable reported designation. Practice and roster details can still appear
on demand. The section requires a known future kickoff.

## Refresh

The normal `./scripts/update-nfl.sh` workflow refreshes the three availability
feeds together after its existing schedule, team, and player stages succeed.
The availability stage needs no additional approval prompt. It selects the
current NFL season using Eastern time, treating January and February as the
previous season. For a standalone development refresh against an initialized
database at Alembic head, use the same job:

```sh
docker compose --profile scheduler run --build --rm --no-deps -T scheduler python -m ingestion.availability
```

The additive migration is `0007_player_availability`. The job uses the existing
restricted ingest role. Each download must match GitHub's asset size and SHA-256.
Basic schema and team checks run before all three datasets become visible in one
transaction. Identical files leave an up-to-date projection alone. The first
refresh of an older roster projection retains specific reserve codes, even when
the source files are identical. Failed or conflicting
updates retain the previous snapshot. The section shows the last accepted import
time, the depth observation time, and separate asset times and sources.

## Sources

- ESPN depth charts via nflverse. The file contains timestamped snapshots and
  source-native formations, position slots, ranks, and player identifiers.
  [Release](https://github.com/nflverse/nflverse-data/releases/tag/depth_charts)
- NFL Shield weekly rosters via nflverse. Roster statuses add context to the same
  week and do not certify game-day activation.
  [Release](https://github.com/nflverse/nflverse-data/releases/tag/weekly_rosters)
- NFL injury reports via nflverse. Practice and game designations are sparse
  while the week's reports come in. Asset update time represents the file.
  [Release](https://github.com/nflverse/nflverse-data/releases/tag/injuries)

The releases use nflverse's published CC BY 4.0 policy. Game Preview displays
upstream attribution and links to the source and license. The records are
filtered to matchup context and joined on exact GSIS IDs. Missing GSIS IDs can
still display their provider-listed depth chart slot with unknown report
status. Review upstream rights separately for future public redistribution.
[nflverse licensing](https://github.com/nflverse#licensing)

On December 17, 2026, the Week 15 injury asset gave Irvin Charles and Rashid
Shaheed a practice status with no game designation. ESPN Fantasy showed
Charles as Questionable. The roster asset identified Drew Lock as `RES/R01`,
matching Seattle's announcement that he went on injured reserve. Generic
`RES` can also cover other reserve categories.
[NFL Week 15 injury report](https://www.nfl.com/injuries/) ·
[ESPN Fantasy player news](https://fantasy.espn.com/football/playernews?leagueId=1529506531) ·
[Seattle’s announcement](https://www.seahawks.com/news/seahawks-place-qb-drew-lock-on-injured-reserve) ·
[nflverse reserve code evidence](https://github.com/nflverse/nflreadr/issues/232)

## Development verification on December 17, 2026

The accepted depth observation at 17:01 UTC had 2,429 position entries across
32 teams. The Week 15 roster covered all 32 teams and the injury release had
278 rows across 30 teams at import. The frontend proxy returned both teams and
all three units for all 16 upcoming games in that week. An immediate rerun
reported that the sources were already current.
