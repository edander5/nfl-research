import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useLocation, useParams, useSearchParams } from 'react-router';
import { api, ApiError, kickoff, roundLabels, schedulePath } from '../api/client';
import type { Round } from '../api/types';
import { Empty, Failure, Loading, ScoreLabel, SourceLink } from '../components/shared';
import { Card, CardContent } from '../components/ui/card';
import { TeamLogo } from '../components/TeamLogo';
import { PreviewTeamLogs } from '../components/PreviewTeamLogs';
import { DepthCharts } from '../components/DepthCharts';
import { BettingMarkets } from '../components/BettingMarkets';
import { MatchupComparison } from '../components/MatchupComparison';
import { TeamPerformanceTrends } from '../components/TeamPerformanceTrends';
import { GameTotalResearch } from '../components/gameResearch/GameTotalResearch';

const sections = [
  ['overview', 'Overview'],
  ['betting-markets', 'Betting Markets'],
  ['team-game-logs', 'Team Game Logs'],
  ['comparison-ranks', 'Comparison Ranks'],
  ['performance-trends', 'Performance Trends'],
  ['market-research', 'Market Research'],
  ['depth-charts-injuries', 'Depth Charts & Injuries'],
  ['game-information', 'Game Information'],
] as const;

function jumpToSection(id: string) {
  const target = document.getElementById(id);
  target?.focus({ preventScroll: true });
  target?.scrollIntoView?.();
}

export function Matchup() {
  const { gameId = '' } = useParams();
  const { pathname, search, hash } = useLocation();
  const [params] = useSearchParams();
  const valid = /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i.test(gameId);
  const query = useQuery({ queryKey: ['game', gameId], queryFn: ({ signal }) => api.game(gameId, signal), enabled: valid });
  const game = query.data?.data;
  const loadedGameId = game?.id;
  useEffect(() => {
    const id = hash.slice(1);
    if (!loadedGameId || !sections.some(([section]) => section === id)) return;
    jumpToSection(id);
  }, [hash, loadedGameId]);

  if (!valid || query.error instanceof ApiError && query.error.status === 404) return <Empty title="Matchup not found"><p>Use a game link from the weekly schedule.</p><Link className="button" to="/">Browse schedule</Link></Empty>;
  if (query.isPending) return <Loading label="Loading matchup…" />;
  if (!game) return <><Link className="back-link" to="/">← Schedule</Link><Failure retry={() => void query.refetch()} /></>;

  const fallback = schedulePath(game.season, game.season_type, game.season_type === 'REG' ? String(game.week) : game.game_type);
  const requested = params.get('returnTo') ?? '';
  const back = /^\/schedule\/202[456]\/(REG\/(?:[1-9]|1[0-8])|POST\/(?:WC|DIV|CON|SB|all))$/.test(requested) ? requested : fallback;

  return <div className="game-preview">
    <Link className="back-link" to={back}>← Back to schedule</Link>
    <div className="page-heading"><div>
      <p className="eyebrow">{game.season} / {game.season_type === 'REG' ? `REGULAR SEASON · WEEK ${game.week}` : roundLabels[game.game_type as Round]}</p>
      <h1>Game preview<span>.</span></h1>
      <p className="subtitle">{kickoff(game.scheduled_kickoff_utc)}</p>
    </div></div>
    <nav className="preview-nav" aria-label="Game Preview sections">
      {sections.map(([id, label]) => <Link key={id} to={{ pathname, search, hash: `#${id}` }}
        aria-current={hash === `#${id}` ? 'location' : undefined}
        onClick={event => {
          if (hash !== `#${id}` || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          jumpToSection(id);
        }}>{label}</Link>)}
    </nav>
    {query.isError && <Failure stale retry={() => void query.refetch()} />}
    <div className="preview-overview">
      <section id="overview" tabIndex={-1} aria-label="Game overview" className="matchup-hero">
        <div className="matchup-teams">
          <div><p>Away</p><h2><TeamLogo team={game.away_team}/></h2><strong className="hero-score">{game.reported_away_score ?? '—'}</strong></div>
          <div className="versus">AT</div>
          <div><p>Home</p><h2><TeamLogo team={game.home_team}/></h2><strong className="hero-score">{game.reported_home_score ?? '—'}</strong></div>
        </div>
        <ScoreLabel game={game} />
      </section>
      <BettingMarkets key={`markets-${game.id}`} gameId={game.id} />
    </div>
    <PreviewTeamLogs key={`logs-${game.id}`} game={game} />
    <MatchupComparison key={game.id} game={game} />
    <TeamPerformanceTrends key={`trends-${game.id}`} game={game} />
    <GameTotalResearch key={`game-research-${game.id}`} game={game} />
    <DepthCharts key={`availability-${game.id}`} game={game} />
    <section id="game-information" tabIndex={-1} aria-labelledby="game-information-title">
      <Card><CardContent>
        <h2 className="detail-title" id="game-information-title">Game Information</h2>
        <dl>
          <dt>Kickoff</dt><dd>{kickoff(game.scheduled_kickoff_utc)}</dd>
          <dt>Venue</dt><dd>{game.neutral_site === null ? 'Unavailable' : game.neutral_site ? 'Neutral site' : 'Home site'}</dd>
          <dt>Overtime reported</dt><dd>{game.overtime === null ? 'Unavailable' : game.overtime ? 'Yes' : 'No'}</dd>
        </dl>
        {game.status === 'FINAL' && game.final_evidence && <SourceLink url={game.final_evidence.url}>Final score evidence</SourceLink>}
        <details className="policy"><summary>Data &amp; methodology</summary>
          <p>{game.provenance.attribution ?? game.provenance.provider}. Scores are source-reported unless marked final.</p>
          <div className="source-links"><SourceLink url={game.provenance.documented_source_url}>Schedule source</SourceLink><SourceLink url={game.provenance.license_url}>Data license</SourceLink></div>
        </details>
      </CardContent></Card>
    </section>
  </div>;
}
