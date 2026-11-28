-- Durable, owner-scoped receipts and bounded JSON research packages.
-- Generic registry tables and their lifecycle/integrity triggers remain authoritative.
CREATE TABLE ml_experiments.research_documents (
    operator_id uuid NOT NULL,
    object_kind text NOT NULL CHECK (object_kind IN ('dataset','run','model','result')),
    local_id uuid NOT NULL,
    remote_id uuid NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (operator_id, object_kind, local_id),
    UNIQUE (object_kind, remote_id)
);
CREATE TABLE ml_experiments.research_publications (
    operator_id uuid NOT NULL,
    publication_id uuid NOT NULL,
    client_id uuid NOT NULL,
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    receipt jsonb NOT NULL CHECK (jsonb_typeof(receipt) = 'object'),
    received_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (operator_id, publication_id)
);
CREATE FUNCTION ml_experiments.guard_research_publication() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Published research documents and receipts are immutable';
END $$;
CREATE TRIGGER guard_research_documents BEFORE UPDATE OR DELETE ON ml_experiments.research_documents
FOR EACH ROW EXECUTE FUNCTION ml_experiments.guard_research_publication();
CREATE TRIGGER guard_research_publications BEFORE UPDATE OR DELETE ON ml_experiments.research_publications
FOR EACH ROW EXECUTE FUNCTION ml_experiments.guard_research_publication();
