import { useState } from 'react';
import type { Team } from '../api/types';
import { nflverseTeamNames, teamLogoAssets } from './teamLogoData';

type Club = Pick<Team, 'code' | 'name'>;
type TeamLogoProps = { team: Club } & (
  { x: number; y: number; label?: never } |
  { x?: never; y?: never; label?: 'name' | 'abbreviation' | 'none' | 'logo' | 'nickname' }
);

function nflverseCode(code: string) {
  return code === 'LA' ? 'LAR' : code;
}

export function teamName(team: Club) {
  return team.name === team.code
    ? nflverseTeamNames.get(nflverseCode(team.code)) ?? team.name
    : team.name;
}

export function TeamLogo({ team, x, y, label = 'name' }: TeamLogoProps) {
  const sourceCode = nflverseCode(team.code);
  const name = teamName(team);
  const canonicalName = nflverseTeamNames.get(sourceCode);
  const asset = canonicalName ? teamLogoAssets[`../logos/${sourceCode}.png`] : undefined;
  const [failedAsset, setFailedAsset] = useState<string>();
  const image = asset === failedAsset ? undefined : asset;

  if (x !== undefined && y !== undefined) {
    return image ? (
      <image aria-hidden="true" href={image} x={x - 10} y={y - 15} width={20} height={20}
        onError={() => setFailedAsset(image)}>
        <title>{name}</title>
      </image>
    ) : (
      <text aria-hidden="true" x={x} y={y} textAnchor="middle" style={{ fontSize: 10 }}>
        {name.split(' ').pop()}
        <title>{name}</title>
      </text>
    );
  }

  if (label === 'logo') {
    return image ? <img className="inline-block size-5 object-contain align-text-bottom" src={image}
      alt={name} title={name} width={20} height={20} decoding="async" onError={() => setFailedAsset(image)} /> :
      <span role="img" aria-label={name} title={name}>{team.code}</span>;
  }

  if (label === 'none' && !image) return null;
  // The pinned names of the current NFL clubs end in their single-word nicknames.
  const text = label === 'nickname' ? canonicalName?.split(' ').at(-1) ?? name :
    label === 'abbreviation' ? team.code : label === 'name' ? name : null;

  return (
    <span title={label === 'none' ? undefined : name} aria-hidden={label === 'none' ? true : undefined}>
      {image && (
        <img className="me-1.5 inline-block size-5 object-contain align-text-bottom" src={image}
          alt="" width={20} height={20} decoding="async" onError={() => setFailedAsset(image)} />
      )}
      {text}
    </span>
  );
}
