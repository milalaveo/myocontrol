-- Receiving every sample does not prove a guided recording completed successfully.
-- Existing recordings retain unknown status; metadata remains immutable.
ALTER TABLE data_protocol.client_recording_metadata
    ADD COLUMN original_recording_status text
    CHECK (original_recording_status IN ('completed', 'stopped'));
