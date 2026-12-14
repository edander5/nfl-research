const teams: Record<string,string> = {
  ARI:'Arizona Cardinals', ATL:'Atlanta Falcons', BAL:'Baltimore Ravens', BUF:'Buffalo Bills',
  CAR:'Carolina Panthers', CHI:'Chicago Bears', CIN:'Cincinnati Bengals', CLE:'Cleveland Browns',
  DAL:'Dallas Cowboys', DEN:'Denver Broncos', DET:'Detroit Lions', GB:'Green Bay Packers',
  HOU:'Houston Texans', IND:'Indianapolis Colts', JAX:'Jacksonville Jaguars', KC:'Kansas City Chiefs',
  LA:'Los Angeles Rams', LAR:'Los Angeles Rams', LAC:'Los Angeles Chargers', LV:'Las Vegas Raiders',
  MIA:'Miami Dolphins', MIN:'Minnesota Vikings', NE:'New England Patriots', NO:'New Orleans Saints',
  NYG:'New York Giants', NYJ:'New York Jets', PHI:'Philadelphia Eagles', PIT:'Pittsburgh Steelers',
  SEA:'Seattle Seahawks', SF:'San Francisco 49ers', TB:'Tampa Bay Buccaneers', TEN:'Tennessee Titans',
  WAS:'Washington Commanders',
};
type Club = {name:string; code:string};
const assets = import.meta.glob<string>('../logos/*.png',{eager:true,import:'default'});
export function teamName(team:Club) {
  return team.name === team.code ? teams[team.code] ?? team.name : team.name;
}
export function TeamMark({team,x,y}:{team:Club;x?:number;y?:number}) {
  const name = teamName(team);
  const short = name.split(' ').pop();
  const image = assets['../logos/'+team.code+'.png'];
  if(x!==undefined && y!==undefined) return image ?
    <image href={image} x={x-10} y={y-15} width={20} height={20}><title>{name}</title></image> :
    <text x={x} y={y} textAnchor="middle" style={{fontSize:10}}>{short}<title>{name}</title></text>;
  return image ? <img className="inline-block size-7 object-contain" src={image} alt={name} title={name}/> :
    <span title={name}>{name}</span>;
}
