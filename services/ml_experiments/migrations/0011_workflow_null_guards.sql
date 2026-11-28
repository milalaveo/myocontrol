-- SQL CHECK evaluates NULL as satisfied: require explicit values in terminal/leased states.
ALTER TABLE ml_experiments.experiment_runs ADD CONSTRAINT imported_provenance_explicit
 CHECK (kind<>'import_model' OR parameters->>'training_provenance' IS NOT DISTINCT FROM 'unknown');
ALTER TABLE ml_experiments.workstation_jobs ADD CONSTRAINT workstation_lease_values_explicit
 CHECK (status='queued' OR (heartbeat_at IS NOT NULL AND lease_expires_at IS NOT NULL));
ALTER TABLE ml_experiments.workstation_jobs ADD CONSTRAINT workstation_terminal_values_explicit
 CHECK (status IN ('queued','running') OR (completed_at IS NOT NULL
  AND ((status='succeeded' AND receipt IS NOT NULL)
    OR (status IN ('failed','interrupted') AND error IS NOT NULL))));
