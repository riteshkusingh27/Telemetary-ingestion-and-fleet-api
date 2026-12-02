-- Seed S = 9152
CREATE TABLE deliveries (
    delivery_id text PRIMARY KEY,
    cart_id     text        NOT NULL,
    started_at  timestamptz NOT NULL,
    ended_at    timestamptz,
    CONSTRAINT ck_delivery_window CHECK (ended_at IS NULL OR ended_at > started_at)
);

CREATE INDEX ix_deliveries_cart ON deliveries (cart_id, started_at);

INSERT INTO deliveries (delivery_id, cart_id, started_at, ended_at)
VALUES ('DLV-DEMO-001', '1', '2026-12-01T02:00:00Z', '2026-12-01T04:00:00Z');
