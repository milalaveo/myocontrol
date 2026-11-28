ALTER TABLE ml_experiments.workstation_jobs ADD COLUMN phase text
 CHECK (phase IN ('downloading','fitting','publishing'));
