-- Run transactionally as nfl_owner. Live installation requires separate approval.
CREATE TABLE public.player_search_labels (
    player_id uuid PRIMARY KEY REFERENCES public.players (id) ON DELETE CASCADE,
    display_name text NOT NULL CHECK (display_name ~ '[^[:space:]]'),
    position text
);

-- Only explicitly approved display labels belong in this table.
REVOKE ALL ON public.player_search_labels FROM PUBLIC, nfl_api, nfl_ingest;

CREATE VIEW public.player_search_v1 AS
SELECT p.id AS player_id, i.external_id AS gsis_id, l.display_name, l.position
FROM public.players p
LEFT JOIN public.player_identifiers i ON i.player_id = p.id AND i.namespace = 'gsis'
LEFT JOIN public.player_search_labels l ON l.player_id = p.id;

REVOKE ALL ON public.player_search_v1 FROM PUBLIC, nfl_api, nfl_ingest;
GRANT SELECT ON public.player_search_v1 TO nfl_api;
