BEGIN;

-- Prevent writes between the duplicate check and index creation.
LOCK TABLE public.background_jobs IN SHARE ROW EXCLUSIVE MODE;

DO $$
DECLARE
    duplicate_groups bigint;
BEGIN
    SELECT count(*) INTO duplicate_groups
    FROM (
        SELECT job_type, target_type, target_id
        FROM public.background_jobs
        WHERE status = 'pending'
        GROUP BY job_type, target_type, target_id
        HAVING count(*) > 1
    ) AS duplicates;

    IF duplicate_groups > 0 THEN
        RAISE EXCEPTION 'Cannot add pending-job uniqueness: % duplicate target/type groups', duplicate_groups
            USING HINT = 'Inspect the duplicate pending jobs and resolve them explicitly before rerunning.';
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS background_jobs_pending_uniq
    ON public.background_jobs (job_type, target_type, target_id)
    WHERE status = 'pending';

COMMIT;
