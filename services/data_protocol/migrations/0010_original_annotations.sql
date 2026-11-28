-- Frozen original labels and terminal guided session membership travel independently of transport chunks.
-- Legacy NULL stays unknown; the existing immutable-row trigger prevents retroactive changes.
ALTER TABLE data_protocol.client_recording_metadata
    ADD COLUMN original_annotations jsonb
    CHECK (original_annotations IS NULL OR (jsonb_typeof(original_annotations) = 'object'
        AND octet_length(original_annotations::text) <= 262144));
