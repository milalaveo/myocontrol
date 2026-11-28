-- Preserve source model provenance when adapting to a separately frozen target dataset.
CREATE OR REPLACE FUNCTION ml_experiments.guard_experiment_run() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_run ml_experiments.experiment_runs%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Run history cannot be deleted'; END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'queued' THEN RAISE EXCEPTION 'Submit queued runs before claiming'; END IF;
        IF NEW.parent_model_id IS NOT NULL THEN
            SELECT r.* INTO parent_run FROM ml_experiments.model_versions m JOIN ml_experiments.experiment_runs r ON r.id = m.run_id
            WHERE m.id = NEW.parent_model_id AND m.state = 'published';
            IF NOT FOUND OR (parent_run.operator_id, parent_run.family, parent_run.condition, parent_run.feature_contract)
                IS DISTINCT FROM (NEW.operator_id, NEW.family, 'source_only'::text, NEW.feature_contract) THEN
                RAISE EXCEPTION 'Incompatible source parent';
            END IF;
        END IF;
        IF NEW.retry_of_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM ml_experiments.experiment_runs
            WHERE id = NEW.retry_of_id AND operator_id = NEW.operator_id AND status IN ('failed', 'interrupted')) THEN
            RAISE EXCEPTION 'Retry must reference a failed/interrupted run of the same operator';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status IN ('succeeded', 'failed', 'interrupted') THEN RAISE EXCEPTION 'Terminal runs are immutable'; END IF;
    IF (to_jsonb(NEW) - ARRAY['status','worker_client_id','lease_sha256','started_at','heartbeat_at','lease_expires_at','completed_at','error'])
        IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','worker_client_id','lease_sha256','started_at','heartbeat_at','lease_expires_at','completed_at','error']) THEN
        RAISE EXCEPTION 'Run inputs are immutable';
    END IF;
    IF OLD.status = 'queued' THEN
        IF NEW.status <> 'running' THEN RAISE EXCEPTION 'A queued run must be claimed'; END IF;
    ELSE
        IF (NEW.worker_client_id, NEW.lease_sha256, NEW.started_at) IS DISTINCT FROM (OLD.worker_client_id, OLD.lease_sha256, OLD.started_at) THEN
            RAISE EXCEPTION 'Lease identity is immutable; retries require a new run';
        END IF;
        IF NEW.status NOT IN ('running', 'succeeded', 'failed', 'interrupted') THEN RAISE EXCEPTION 'Invalid run transition'; END IF;
        IF NEW.status <> 'interrupted' AND OLD.lease_expires_at <= clock_timestamp() THEN RAISE EXCEPTION 'Worker lease expired'; END IF;
        IF NEW.heartbeat_at < OLD.heartbeat_at OR NEW.lease_expires_at < OLD.lease_expires_at THEN RAISE EXCEPTION 'Heartbeat cannot move backwards'; END IF;
    END IF;
    RETURN NEW;
END $$;
