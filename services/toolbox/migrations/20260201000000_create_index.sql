-- migrate:up
-- The assistant's own copy of what it filters by. Prices in answers always come from the catalog.
CREATE TABLE products (
    id          uuid PRIMARY KEY,
    name        text NOT NULL,
    category    text NOT NULL,
    price_cents bigint NOT NULL,
    updated_at  timestamptz NOT NULL,
    deleted     boolean NOT NULL DEFAULT false
);

CREATE TABLE chunks (
    -- kind:source:number, so indexing the same text twice writes the same rows.
    id           text PRIMARY KEY,
    kind         text NOT NULL CHECK (kind IN ('product', 'review', 'policy')),
    source_id    text NOT NULL,
    product_id   uuid REFERENCES products (id) ON DELETE CASCADE,
    title        text NOT NULL,
    text         text NOT NULL,
    -- Which model made the embedding. Vectors of two models can't be compared.
    model        text NOT NULL,
    embedding    vector(512) NOT NULL,
    words        tsvector NOT NULL GENERATED ALWAYS AS (
        to_tsvector('english', title || ' ' || text)
    ) STORED
);

CREATE INDEX chunks_by_source ON chunks (kind, source_id);
CREATE INDEX chunks_by_product ON chunks (product_id);
CREATE INDEX chunks_by_meaning ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_by_words ON chunks USING gin (words);

CREATE TABLE inbox (
    message_id   uuid PRIMARY KEY,
    processed_at timestamptz NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE inbox;
DROP TABLE chunks;
DROP TABLE products;
