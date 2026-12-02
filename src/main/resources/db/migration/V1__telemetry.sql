-- Seed S = 9152
CREATE TABLE carts (
    cart_id          text PRIMARY KEY,
    first_seen_at    timestamptz NOT NULL,
    last_received_at timestamptz NOT NULL
);

CREATE TABLE telemetry (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cart_id           text             NOT NULL REFERENCES carts (cart_id),
    record_id         text             NOT NULL,
    schema_version    smallint         NOT NULL,
    recorded_at       timestamptz      NOT NULL,
    received_at       timestamptz      NOT NULL,
    cabin_temp1_c     double precision,
    cabin_temp2_c     double precision,
    door_open         boolean,
    compressor_state  text,
    fan_state         text,
    battery_voltage_v double precision,
    battery_current_a double precision,
    soc_pct           double precision,
    latitude          double precision,
    longitude         double precision,
    fault_bits        bigint,
    CONSTRAINT uq_telemetry_cart_record UNIQUE (cart_id, record_id),
    CONSTRAINT ck_compressor_state CHECK (compressor_state IN ('ON', 'OFF')),
    CONSTRAINT ck_fan_state CHECK (fan_state IN ('ON', 'OFF'))
);

CREATE INDEX ix_telemetry_cart_recorded ON telemetry (cart_id, recorded_at, id);
