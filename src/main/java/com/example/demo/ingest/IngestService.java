// Seed S = 9152
package com.example.demo.ingest;

import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.sql.Types;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import org.springframework.jdbc.core.BatchPreparedStatementSetter;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class IngestService {

    static final int SUPPORTED_SCHEMA_VERSION = 1;

    private static final String UPSERT_CART = """
            INSERT INTO carts (cart_id, first_seen_at, last_received_at) VALUES (?, ?, ?)
            ON CONFLICT (cart_id) DO UPDATE
            SET last_received_at = GREATEST(carts.last_received_at, EXCLUDED.last_received_at)
            """;

    private static final String INSERT_RECORD = """
            INSERT INTO telemetry (cart_id, record_id, schema_version, recorded_at, received_at,
                cabin_temp1_c, cabin_temp2_c, door_open, compressor_state, fan_state,
                battery_voltage_v, battery_current_a, soc_pct, latitude, longitude, fault_bits)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (cart_id, record_id) DO NOTHING
            """;

    private static final String SELECT_EXISTING = """
            SELECT record_id, recorded_at, cabin_temp1_c, cabin_temp2_c, door_open, compressor_state, fan_state,
                battery_voltage_v, battery_current_a, soc_pct, latitude, longitude, fault_bits
            FROM telemetry WHERE cart_id = ? AND record_id = ANY (?)
            """;

    private final JdbcTemplate jdbc;
    private final Clock clock;
    private final TelemetryProperties properties;

    public IngestService(JdbcTemplate jdbc, Clock clock, TelemetryProperties properties) {
        this.jdbc = jdbc;
        this.clock = clock;
        this.properties = properties;
    }

    @Transactional
    public BatchResult ingest(TelemetryBatchRequest request) {
        validate(request);
        Instant receivedAt = clock.instant().truncatedTo(ChronoUnit.MICROS);
        String cartId = request.cartId();
        List<TelemetryRecord> records = request.records().stream().map(TelemetryRecord::normalized).toList();

        jdbc.update(UPSERT_CART, cartId, ts(receivedAt), ts(receivedAt));

        int[] counts = jdbc.batchUpdate(INSERT_RECORD, new BatchPreparedStatementSetter() {
            @Override
            public void setValues(PreparedStatement ps, int i) throws SQLException {
                bind(ps, cartId, request.schemaVersion(), receivedAt, records.get(i));
            }

            @Override
            public int getBatchSize() {
                return records.size();
            }
        });

        List<TelemetryRecord> skipped = new ArrayList<>();
        for (int i = 0; i < records.size(); i++) {
            if (counts[i] != 1) {
                skipped.add(records.get(i));
            }
        }
        if (!skipped.isEmpty()) {
            List<String> conflicts = findConflicts(cartId, skipped);
            if (!conflicts.isEmpty()) {
                throw new RecordConflictException(conflicts);
            }
        }
        return new BatchResult(cartId, records.size(), records.size() - skipped.size(), skipped.size(), receivedAt);
    }

    private void validate(TelemetryBatchRequest request) {
        if (request.schemaVersion() != SUPPORTED_SCHEMA_VERSION) {
            throw new BatchRejectedException("UNSUPPORTED_SCHEMA_VERSION",
                    "schemaVersion " + request.schemaVersion() + " is not supported; supported: "
                            + SUPPORTED_SCHEMA_VERSION);
        }
        if (request.records().size() > properties.maxBatchSize()) {
            throw new BatchRejectedException("BATCH_TOO_LARGE",
                    "batch has " + request.records().size() + " records; maximum is " + properties.maxBatchSize());
        }
        Instant limit = clock.instant().plus(properties.maxFutureSkew());
        List<String> future = request.records().stream()
                .filter(r -> r.recordedAt().isAfter(limit))
                .map(TelemetryRecord::recordId)
                .toList();
        if (!future.isEmpty()) {
            throw new BatchRejectedException("RECORDED_AT_IN_FUTURE",
                    "recordedAt is more than " + properties.maxFutureSkew() + " ahead of server time for records "
                            + future);
        }
    }

    private List<String> findConflicts(String cartId, List<TelemetryRecord> skipped) {
        Set<String> ids = new HashSet<>();
        skipped.forEach(r -> ids.add(r.recordId()));
        List<TelemetryRecord> stored = jdbc.query(con -> {
            PreparedStatement ps = con.prepareStatement(SELECT_EXISTING);
            ps.setString(1, cartId);
            ps.setArray(2, con.createArrayOf("text", ids.toArray()));
            return ps;
        }, (rs, n) -> new TelemetryRecord(
                rs.getString("record_id"),
                rs.getObject("recorded_at", java.time.OffsetDateTime.class).toInstant(),
                dbl(rs, "cabin_temp1_c"), dbl(rs, "cabin_temp2_c"),
                (Boolean) rs.getObject("door_open"),
                rs.getString("compressor_state"), rs.getString("fan_state"),
                dbl(rs, "battery_voltage_v"), dbl(rs, "battery_current_a"), dbl(rs, "soc_pct"),
                dbl(rs, "latitude"), dbl(rs, "longitude"),
                (Long) rs.getObject("fault_bits")));
        var byId = new java.util.HashMap<String, TelemetryRecord>();
        stored.forEach(r -> byId.put(r.recordId(), r));
        Set<String> conflicts = new java.util.LinkedHashSet<>();
        for (TelemetryRecord incoming : skipped) {
            if (!incoming.equals(byId.get(incoming.recordId()))) {
                conflicts.add(incoming.recordId());
            }
        }
        return List.copyOf(conflicts);
    }

    private static Double dbl(java.sql.ResultSet rs, String column) throws SQLException {
        return (Double) rs.getObject(column);
    }

    private static java.sql.Timestamp ts(Instant instant) {
        return java.sql.Timestamp.from(instant);
    }

    private static void bind(PreparedStatement ps, String cartId, int schemaVersion, Instant receivedAt,
            TelemetryRecord r) throws SQLException {
        ps.setString(1, cartId);
        ps.setString(2, r.recordId());
        ps.setShort(3, (short) schemaVersion);
        ps.setTimestamp(4, ts(r.recordedAt()));
        ps.setTimestamp(5, ts(receivedAt));
        setDouble(ps, 6, r.cabinTemp1C());
        setDouble(ps, 7, r.cabinTemp2C());
        if (r.doorOpen() == null) {
            ps.setNull(8, Types.BOOLEAN);
        } else {
            ps.setBoolean(8, r.doorOpen());
        }
        ps.setString(9, r.compressorState());
        ps.setString(10, r.fanState());
        setDouble(ps, 11, r.batteryVoltageV());
        setDouble(ps, 12, r.batteryCurrentA());
        setDouble(ps, 13, r.socPct());
        setDouble(ps, 14, r.latitude());
        setDouble(ps, 15, r.longitude());
        if (r.faultBits() == null) {
            ps.setNull(16, Types.BIGINT);
        } else {
            ps.setLong(16, r.faultBits());
        }
    }

    private static void setDouble(PreparedStatement ps, int index, Double value) throws SQLException {
        if (value == null) {
            ps.setNull(index, Types.DOUBLE);
        } else {
            ps.setDouble(index, value);
        }
    }
}
