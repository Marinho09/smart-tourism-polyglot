BEGIN;

CREATE TABLE IF NOT EXISTS public.destination_favorites (
    user_id uuid REFERENCES public.users (id) ON DELETE CASCADE,
    destination_id uuid REFERENCES public.destinations (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, destination_id)
);

CREATE INDEX IF NOT EXISTS destination_favorites_destination_idx
    ON public.destination_favorites (destination_id);

COMMIT;
