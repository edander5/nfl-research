import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router';
import { playerGames, playerMetrics, playerSeasons, searchPlayers } from '../api/playerGames';
import type { PlayerCategory, PlayerMetric, PlayerSearchHit } from '../api/playerGames';
import type { SeasonType } from '../api/types';
import { playerWindow, playerWindows, type PlayerWindow } from '../playerResearch/history';
import { PlayerHistory } from '../playerResearch/PlayerHistory';

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const groups: Record<string, PlayerCategory[]> = {
  QB: ['Passing', 'Rushing'], RB: ['Rushing', 'Receiving'], FB: ['Rushing', 'Receiving'],
  WR: ['Receiving'], TE: ['Receiving'],
};

function Picker({pick}: {pick: (player: PlayerSearchHit) => void}) {
  const [text,setText] = useState('');
  const [term,setTerm] = useState('');
  const [index,setIndex] = useState(0);
  useEffect(() => {
    const timer = setTimeout(() => setTerm(text.trim()), 180);
    return () => clearTimeout(timer);
  },[text]);
  const open = !!term && term === text.trim();
  const query = useQuery({queryKey:['live-player-search',term],queryFn:({signal})=>searchPlayers(term,signal),enabled:open,retry:false});
  const hits = open ? query.data?.data ?? [] : [];
  function choose(player: PlayerSearchHit) {
    pick(player);
    setText('');
    setTerm('');
  }
  return <div className="player-picker" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget)) setText('')}}>
    <label htmlFor="live-player-search">Player</label>
    <input id="live-player-search" type="search" role="combobox" placeholder="Search players…" autoComplete="off" maxLength={128}
      aria-expanded={open} aria-controls="player-options" aria-autocomplete="list"
      aria-activedescendant={hits[index] ? 'hit-'+index : undefined}
      value={text} onChange={e=>{setText(e.target.value);setIndex(0)}} onKeyDown={e=>{
        if(e.key==='Escape') setText('');
        if(!hits.length) return;
        if(e.key==='Enter' && hits[index]) choose(hits[index]);
        if(e.key==='ArrowDown'||e.key==='ArrowUp'){
          e.preventDefault();
          const next=(index+(e.key==='ArrowDown'?1:-1)+hits.length)%hits.length;
          setIndex(next);
          document.getElementById('hit-'+next)?.scrollIntoView?.({block:'nearest'});
        }
      }}/>
    {open && <div className="player-menu">
      <div role="listbox" id="player-options" aria-label="Players">{hits.map((hit,i)=>
        <button type="button" tabIndex={-1} role="option" aria-selected={index===i} key={hit.player_id} id={'hit-'+i}
          onMouseDown={e=>e.preventDefault()} onClick={()=>choose(hit)}>{hit.display_name} · {hit.position}</button>)}</div>
      {!hits.length && <div role="status">{query.isPending?'Searching…':query.isError?'Search failed. Try again.':'No players found'}</div>}
    </div>}
  </div>
}

export function PlayerResearch() {
  const [params,setParams]=useSearchParams();
  const id=params.get('player') ?? '';
  const [selected,setSelected]=useState<PlayerSearchHit>();
  const direct=selected?.player_id===id ? selected : undefined;
  const link=useQuery({queryKey:['live-player-search',id],queryFn:({signal})=>searchPlayers(id,signal),enabled:uuid.test(id)&&!direct,retry:false});
  const player=direct ?? link.data?.data.find(hit=>hit.player_id===id);
  const [season,setSeason]=useState<number>(playerSeasons[0]);
  const [stage,setStage]=useState<SeasonType>('REG');
  const [range,setRange]=useState<PlayerWindow>('SEASON');
  const [choice,setChoice]=useState('');
  const [draft,setDraft]=useState('');
  useEffect(()=>{setChoice('');setDraft('')},[id]);
  const categories=groups[player?.position ?? ''] ?? [];
  const columns=categories.flatMap(group=>Object.entries(playerMetrics[group])) as [PlayerMetric,string][];
  const [metric,label]=columns.find(([key])=>key===choice) ?? columns[0] ?? [];
  const query=useQuery({queryKey:['live-player-games',id,season,stage],queryFn:({signal})=>playerGames(id,season,stage,signal),enabled:!!player,retry:false});
  const {games}=playerWindow(query.data?.data ?? [],season,stage,range);
  const line=draft!=='' && Number.isFinite(Number(draft)) ? Number(draft) : null;
  return <>
    <h1>Player Research</h1>
    <div className="player-toolbar">
      <Picker pick={hit=>{
        setSelected(hit);setParams({player:hit.player_id});
      }}/>
      <label>Season<select value={season} onChange={e=>setSeason(Number(e.target.value))}>{playerSeasons.map(y=><option key={y}>{y}</option>)}</select></label>
      <label>Season type<select value={stage} onChange={e=>setStage(e.target.value as SeasonType)}>
        <option value="REG">Regular</option><option value="POST">Postseason</option>
      </select></label>
      <label>Games<select value={range} onChange={e=>setRange(e.target.value as PlayerWindow)}>{playerWindows.map(w=><option key={w} value={w}>{w==='SEASON'?'Season':w}</option>)}</select></label>
      <label>Statistic<select disabled={!player} value={metric ?? ''} onChange={e=>{setChoice(e.target.value);setDraft('')}}>
        {!player && <option value="">Select player</option>}
        {categories.map(c=><optgroup key={c} label={c}>{Object.entries(playerMetrics[c]).map(([k,v])=><option key={k} value={k}>{v}</option>)}</optgroup>)}
      </select></label>
      <label>Prop line<input type="number" step="any" placeholder="—" disabled={!player} value={draft} onChange={e=>setDraft(e.target.value)}/></label>
    </div>
    {!player ? <div role="status" className="state">{!id?'Search for a player':link.isFetching?'Loading…':link.isError?'Search failed. Try again.':'Player not found'}</div> :
      <section><h2 id="player-results-heading">{player.display_name} · {player.position}</h2>
        {query.isError && <div role="alert">Couldn’t load game logs. <button onClick={()=>void query.refetch()}>Retry</button></div>}
        {query.isPending ? <p role="status">Loading…</p> : games.length && metric ?
          <PlayerHistory games={games} metric={metric} label={label} columns={columns} line={line}/> :
          !query.isError && <p role="status">No games found</p>}
      </section>}
    <details className="policy"><summary>Data &amp; methodology</summary>
      <p>Rates use recorded values, including pushes. Missing values are excluded. Recent windows require dated games.</p>
      <a href="https://github.com/nflverse/nflverse-data/releases/tag/stats_player">nflverse weekly statistics</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
    </details>
  </>
}
