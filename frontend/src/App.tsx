import { Link, Route, Routes, useLocation } from 'react-router';
import { Sidebar } from './components/Sidebar';
import { Schedule } from './pages/Schedule';
import { Matchup } from './pages/Matchup';
import { Rankings } from './pages/Rankings';
import { TeamResearch } from './pages/TeamResearch';
import { PlayerResearch } from './pages/PlayerResearch';

export function App() {
  const { pathname } = useLocation();
  const playerPage = pathname === '/players' || pathname === '/players/';
  const researchPage = pathname.startsWith('/rankings') || pathname.startsWith('/teams/');
  const schedulePage = pathname === '/' || pathname.startsWith('/schedule/') || pathname.startsWith('/games/');
  return <div className="app-shell">
    <Sidebar researchPage={researchPage} schedulePage={schedulePage} />
    <div className="main-shell">
      <header className="topbar">
        <span>NFL <span className="breadcrumb">/ Research / {playerPage ? 'Player research' : researchPage ? 'Team research' : 'Schedule'}</span></span>
        <span className="workspace-tag">READ-ONLY RESEARCH</span>
      </header>
      <main id="main">
        <Routes>
          <Route path="/" element={<Schedule />} />
          <Route path="/schedule/:season/:stage/:selection" element={<Schedule />} />
          <Route path="/games/:gameId" element={<Matchup />} />
          <Route path="/rankings" element={<Rankings />} />
          <Route path="/teams/:teamId/research" element={<TeamResearch />} />
          <Route path="/players" element={<PlayerResearch />} />
          <Route path="*" element={<div className="state"><h1>Page not found</h1><Link className="button" to="/">Browse schedule</Link></div>} />
        </Routes>
      </main>
      <footer className="footer">NFL Research <span>Data via nflverse · See research views for provenance and attribution</span></footer>
    </div>
  </div>;
}
