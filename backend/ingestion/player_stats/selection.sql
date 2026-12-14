-- Owner-run, after separate rollout approval. Keep the existing table triggers.
CREATE FUNCTION public.player_stats_publish_import(
    player uuid, game uuid, revision uuid, batch uuid, prior_generation integer
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF revision IS NULL OR prior_generation IS NULL OR prior_generation < 0
       OR NOT EXISTS (SELECT FROM public.player_stats_batches WHERE id = batch AND kind = 'IMPORT') THEN
        RAISE EXCEPTION 'Expected a player import selection' USING ERRCODE = '23514';
    END IF;
    PERFORM pg_advisory_xact_lock(202426, 1);
    IF prior_generation = 0 THEN
        INSERT INTO public.player_game_stats_accepted
            (player_id, game_id, revision_id, batch_id, generation)
        VALUES (player, game, revision, batch, 1);
    ELSE
        UPDATE public.player_game_stats_accepted
        SET revision_id = revision, batch_id = batch, generation = prior_generation + 1
        WHERE player_id = player AND game_id = game AND generation = prior_generation;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Player selection generation changed' USING ERRCODE = '23514';
        END IF;
    END IF;
END
$$;
REVOKE ALL ON FUNCTION public.player_stats_publish_import(uuid, uuid, uuid, uuid, integer)
    FROM PUBLIC, nfl_api, nfl_ingest;
