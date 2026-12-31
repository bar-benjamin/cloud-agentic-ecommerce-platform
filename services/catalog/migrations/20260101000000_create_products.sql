-- migrate:up
CREATE TABLE products (
    id          uuid PRIMARY KEY DEFAULT uuidv7(),
    name        text NOT NULL,
    description text NOT NULL,
    category    text NOT NULL,
    price_cents bigint NOT NULL CHECK (price_cents >= 0),
    currency    char(3) NOT NULL DEFAULT 'USD',
    -- Free form, because a jacket and a phone have nothing in common.
    attributes  jsonb NOT NULL,
    -- The safety net behind the condition in adjust_stock: stock can never go below zero.
    stock       integer NOT NULL CHECK (stock >= 0),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Equality column first, then the sort column: the index filters and sorts at once.
CREATE INDEX products_by_category ON products (category, id DESC);
CREATE INDEX products_by_price ON products (category, price_cents);

CREATE TABLE outbox (
    id             uuid PRIMARY KEY,
    type           text NOT NULL,
    body           text NOT NULL,
    correlation_id text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at   timestamptz
);

-- Only waiting rows are indexed, so the relay stays fast however long the history gets.
CREATE INDEX outbox_waiting ON outbox (created_at) WHERE published_at IS NULL;

CREATE TABLE inbox (
    message_id   uuid PRIMARY KEY,
    processed_at timestamptz NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE inbox;
DROP TABLE outbox;
DROP TABLE products;
