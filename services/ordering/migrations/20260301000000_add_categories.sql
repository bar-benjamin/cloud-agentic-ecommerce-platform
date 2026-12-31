-- migrate:up
-- The sales report groups by category. It is copied into the order like the name and the price,
-- so a product that moves to another category later doesn't change old sales.
ALTER TABLE cart_items ADD COLUMN category text NOT NULL DEFAULT 'unknown';
ALTER TABLE order_lines ADD COLUMN category text NOT NULL DEFAULT 'unknown';

-- migrate:down
ALTER TABLE order_lines DROP COLUMN category;
ALTER TABLE cart_items DROP COLUMN category;
