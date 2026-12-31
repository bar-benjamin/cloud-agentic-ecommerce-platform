-- migrate:up
CREATE TABLE reviews (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    product_id uuid NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    user_id    uuid NOT NULL,
    rating     integer NOT NULL CHECK (rating BETWEEN 1 AND 5),
    text       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX reviews_by_product ON reviews (product_id, id DESC);

-- Announces the products that existed before the assistant did, so it can index them too.
INSERT INTO outbox (id, type, body, correlation_id)
SELECT gen_random_uuid(),
       'product.changed',
       json_build_object(
           'product_id', id,
           'name', name,
           'description', description,
           'category', category,
           'price_cents', price_cents,
           'attributes', attributes,
           'updated_at', updated_at
       )::text,
       'migration'
FROM products;

-- migrate:down
DROP TABLE reviews;
