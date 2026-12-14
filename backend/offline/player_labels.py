"""Prepare private search labels from previously verified weekly rows."""
from offline.player_stats import GSIS_ID


def prepare_labels(mappings, rows, existing):
    """Return only missing labels. Never resolve identity by display name."""
    identities = {}
    for key, player in mappings:
        if not GSIS_ID.fullmatch(key or '') or key in identities:
            raise ValueError('ambiguous GSIS mapping')
        identities[key] = player
    if len(set(identities.values())) != len(identities):
        raise ValueError('multiple GSIS keys for one player')

    labels = {}
    for row in rows:
        player = identities.get(row['player_id'])
        if player is None:
            continue
        name = (row['player_display_name'] or '').strip()
        if not name or len(name) > 128 or not name.isprintable():
            raise ValueError('invalid display name')
        if labels.setdefault(player, name) != name:
            raise ValueError('conflicting source names')
    if len(labels) != len(identities):
        raise ValueError('missing display names')
    if any(labels.get(player) != name for player, name in existing.items()):
        raise ValueError('existing label conflict')
    return {player: labels[player] for player in sorted(labels) if player not in existing}
