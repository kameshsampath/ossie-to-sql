-- Preload the sample coffee_shop orders dataset into PostgreSQL.
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    city TEXT,
    channel TEXT NOT NULL,
    category TEXT NOT NULL,
    ordered_at TIMESTAMP NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    items INTEGER NOT NULL,
    discount_cents INTEGER NOT NULL
);

COPY orders (order_id, city, channel, category, ordered_at, amount, items, discount_cents)
FROM '/data/orders.csv'
WITH (FORMAT csv, HEADER true, NULL '');
