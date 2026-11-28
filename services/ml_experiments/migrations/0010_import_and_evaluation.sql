-- Honest imported model provenance and explicit evaluation on a new frozen test set.
ALTER TABLE ml_experiments.experiment_runs DROP CONSTRAINT experiment_runs_kind_check;
ALTER TABLE ml_experiments.experiment_runs ADD CONSTRAINT experiment_runs_kind_check
 CHECK (kind IN ('source_train','personalise','target_train','evaluate','import_model'));
ALTER TABLE ml_experiments.experiment_runs DROP CONSTRAINT experiment_runs_check1;
ALTER TABLE ml_experiments.experiment_runs ADD CONSTRAINT experiment_runs_check1 CHECK (
 (kind='source_train' AND condition='source_only' AND execution_location='local_workstation') OR
 (kind='import_model' AND condition='source_only' AND parameters->>'training_provenance'='unknown') OR
 (kind='personalise' AND condition='personalised') OR (kind='target_train' AND condition='target_only') OR kind='evaluate');
CREATE OR REPLACE FUNCTION ml_experiments.validate_run_output() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r ml_experiments.experiment_runs%ROWTYPE; e ml_experiments.evaluations%ROWTYPE;
    mr ml_experiments.experiment_runs%ROWTYPE; n bigint; total numeric; diagonal numeric;
    rest_total numeric; rest_false numeric; calculated_f1 numeric;
BEGIN
    SELECT * INTO STRICT r FROM ml_experiments.experiment_runs WHERE id = NEW.id;
    IF r.status <> 'succeeded' THEN RETURN NULL; END IF;
    IF r.kind <> 'evaluate' THEN
        IF NOT EXISTS (SELECT 1 FROM ml_experiments.model_versions WHERE run_id = r.id AND state = 'published') THEN
            RAISE EXCEPTION 'Successful fitting run requires a published model';
        END IF;
        RETURN NULL;
    END IF;
    SELECT * INTO e FROM ml_experiments.evaluations WHERE run_id = r.id AND model_id = r.evaluated_model_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Successful evaluation requires matching metrics'; END IF;
    SELECT x.* INTO mr FROM ml_experiments.model_versions m JOIN ml_experiments.experiment_runs x ON x.id = m.run_id
    WHERE m.id = e.model_id AND m.state = 'published';
    IF NOT FOUND OR (mr.operator_id, mr.family, mr.condition, mr.feature_contract)
        IS DISTINCT FROM (r.operator_id, r.family, r.condition, r.feature_contract) THEN
        RAISE EXCEPTION 'Evaluation model owner, family, condition or features are incompatible';
    END IF;
    IF r.parameters->'evaluation_only' IS DISTINCT FROM 'true'::jsonb THEN
        IF (mr.manifest_id,mr.manifest_sha256,mr.calibration_subset_id)
            IS DISTINCT FROM (r.manifest_id,r.manifest_sha256,r.calibration_subset_id) THEN
            RAISE EXCEPTION 'Evaluation model and frozen conditions are incompatible';
        END IF;
        IF mr.target_participant_id IS NOT NULL AND mr.target_participant_id <> r.target_participant_id THEN
            RAISE EXCEPTION 'Model target mismatch';
        END IF;
    END IF;
    SELECT count(*) INTO n FROM ml_experiments.model_classes WHERE model_id = e.model_id;
    IF (SELECT count(*) FROM ml_experiments.confusion_counts WHERE evaluation_id = e.id) <> n*n THEN
        RAISE EXCEPTION 'Confusion matrix must contain every class pair including zeros';
    END IF;
    SELECT sum(count), sum(count) FILTER (WHERE actual_class = predicted_class),
        coalesce(sum(count) FILTER (WHERE actual_class = 'rest'),0),
        coalesce(sum(count) FILTER (WHERE actual_class = 'rest' AND predicted_class <> 'rest'),0)
    INTO total, diagonal, rest_total, rest_false FROM ml_experiments.confusion_counts WHERE evaluation_id = e.id;
    IF total <= 0 THEN RAISE EXCEPTION 'Evaluation requires test windows'; END IF;
    SELECT avg(CASE WHEN actual_n + predicted_n = 0 THEN 0 ELSE 2*true_n/(actual_n+predicted_n) END)
    INTO calculated_f1 FROM (
        SELECT c.code,
            coalesce(sum(x.count) FILTER (WHERE x.actual_class = c.code),0)::numeric actual_n,
            coalesce(sum(x.count) FILTER (WHERE x.predicted_class = c.code),0)::numeric predicted_n,
            coalesce(sum(x.count) FILTER (WHERE x.actual_class = c.code AND x.predicted_class = c.code),0)::numeric true_n
        FROM ml_experiments.model_classes c CROSS JOIN ml_experiments.confusion_counts x
        WHERE c.model_id = e.model_id AND x.evaluation_id = e.id GROUP BY c.code
    ) counts;
    IF abs(e.accuracy - coalesce(diagonal,0)/total) > 1e-9 OR abs(e.macro_f1-calculated_f1) > 1e-9 THEN
        RAISE EXCEPTION 'Metrics disagree with confusion counts';
    END IF;
    IF (rest_total = 0 AND e.rest_false_activation_rate IS NOT NULL) OR
       (rest_total > 0 AND (e.rest_false_activation_rate IS NULL OR abs(e.rest_false_activation_rate-rest_false/rest_total) > 1e-9)) THEN
        RAISE EXCEPTION 'Rest false-activation metric is inconsistent';
    END IF;
    RETURN NULL;
END $$;
