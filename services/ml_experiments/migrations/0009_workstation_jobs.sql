-- Coordination only. Model fitting executes on an authenticated workstation.
CREATE TABLE ml_experiments.workstation_jobs (
 id uuid PRIMARY KEY,
 operator_id uuid NOT NULL,
 submission_key text NOT NULL CHECK (length(submission_key) BETWEEN 1 AND 120),
 retry_of_id uuid REFERENCES ml_experiments.workstation_jobs(id),
 specification jsonb NOT NULL CHECK (jsonb_typeof(specification)='object'),
 payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
 status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','interrupted')),
 worker_client_id uuid,
 claim_id uuid,
 lease_sha256 text CHECK (lease_sha256 ~ '^[0-9a-f]{64}$'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 started_at timestamptz,
 heartbeat_at timestamptz,
 lease_expires_at timestamptz,
 completed_at timestamptz,
 error text,
 receipt jsonb,
 UNIQUE(operator_id,submission_key),
 UNIQUE(operator_id,claim_id),
 CHECK ((status='queued' AND worker_client_id IS NULL AND claim_id IS NULL AND lease_sha256 IS NULL
   AND started_at IS NULL AND heartbeat_at IS NULL AND lease_expires_at IS NULL AND completed_at IS NULL AND error IS NULL AND receipt IS NULL)
 OR (status<>'queued' AND worker_client_id IS NOT NULL AND claim_id IS NOT NULL AND lease_sha256 IS NOT NULL
   AND started_at IS NOT NULL AND heartbeat_at>=started_at AND lease_expires_at>heartbeat_at
   AND ((status='running' AND completed_at IS NULL AND error IS NULL AND receipt IS NULL)
    OR (status='succeeded' AND completed_at>=started_at AND error IS NULL AND jsonb_typeof(receipt)='object')
    OR (status IN ('failed','interrupted') AND completed_at>=started_at AND length(btrim(error)) BETWEEN 1 AND 1000 AND receipt IS NULL))))
);
CREATE INDEX workstation_jobs_queue ON ml_experiments.workstation_jobs(operator_id,created_at) WHERE status='queued';
CREATE FUNCTION ml_experiments.guard_workstation_job() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Workstation job history is immutable'; END IF;
 IF OLD.status IN ('succeeded','failed','interrupted') THEN RAISE EXCEPTION 'Terminal workstation jobs are immutable'; END IF;
 IF (NEW.id,NEW.operator_id,NEW.submission_key,NEW.retry_of_id,NEW.specification,NEW.payload_sha256,NEW.created_at)
   IS DISTINCT FROM (OLD.id,OLD.operator_id,OLD.submission_key,OLD.retry_of_id,OLD.specification,OLD.payload_sha256,OLD.created_at)
 THEN RAISE EXCEPTION 'Workstation job identity and inputs are immutable'; END IF;
 IF OLD.status='queued' AND NEW.status<>'running' THEN RAISE EXCEPTION 'A job must be claimed before completion'; END IF;
 IF OLD.status='running' AND ((NEW.worker_client_id,NEW.claim_id,NEW.lease_sha256,NEW.started_at)
   IS DISTINCT FROM (OLD.worker_client_id,OLD.claim_id,OLD.lease_sha256,OLD.started_at) OR NEW.status='queued')
 THEN RAISE EXCEPTION 'A running job cannot change its worker or return to the queue'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_workstation_job BEFORE UPDATE OR DELETE ON ml_experiments.workstation_jobs
FOR EACH ROW EXECUTE FUNCTION ml_experiments.guard_workstation_job();
