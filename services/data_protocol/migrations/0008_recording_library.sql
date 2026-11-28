-- Original recording length enables explicit completeness checks after chunked upload.
-- Legacy publications remain readable, with completeness marked unknown.
CREATE TABLE data_protocol.client_recording_metadata (
    operator_id uuid NOT NULL,
    original_signal_key text NOT NULL CHECK (length(original_signal_key) BETWEEN 1 AND 120),
    original_sample_count bigint NOT NULL CHECK (original_sample_count BETWEEN 1 AND 100000000),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (operator_id, original_signal_key)
);
CREATE FUNCTION data_protocol.guard_client_recording_metadata() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Original recording length is immutable';
END $$;
CREATE TRIGGER guard_client_recording_metadata BEFORE UPDATE OR DELETE ON data_protocol.client_recording_metadata
FOR EACH ROW EXECUTE FUNCTION data_protocol.guard_client_recording_metadata();
