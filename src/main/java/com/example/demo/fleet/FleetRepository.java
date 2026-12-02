// Seed S = 9152
package com.example.demo.fleet;

import java.nio.charset.StandardCharsets;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Optional;

import com.example.demo.fleet.FleetViews.Delivery;
import com.example.demo.fleet.FleetViews.Reading;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;

@Repository
class FleetRepository {

    private static final String READING_COLUMNS = """
            id, record_id, recorded_at, received_at, cabin_temp1_c, cabin_temp2_c, door_open, compressor_state,
            fan_state, battery_voltage_v, battery_current_a, soc_pct, latitude, longitude, fault_bits
            """;

    record Row(long id, Reading reading) {
    }

    private static final RowMapper<Row> ROW = (rs, n) -> new Row(rs.getLong("id"), new Reading(
            rs.getString("record_id"),
            rs.getTimestamp("recorded_at").toInstant(),
            rs.getTimestamp("received_at").toInstant(),
            dbl(rs, "cabin_temp1_c"), dbl(rs, "cabin_temp2_c"),
            (Boolean) rs.getObject("door_open"),
            rs.getString("compressor_state"), rs.getString("fan_state"),
            dbl(rs, "battery_voltage_v"), dbl(rs, "battery_current_a"), dbl(rs, "soc_pct"),
            dbl(rs, "latitude"), dbl(rs, "longitude"),
            (Long) rs.getObject("fault_bits")));

    private final JdbcTemplate jdbc;

    FleetRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    Optional<Instant> lastReceivedAt(String cartId) {
        List<Timestamp> rows = jdbc.query("SELECT last_received_at FROM carts WHERE cart_id = ?",
                (rs, n) -> rs.getTimestamp(1), cartId);
        return rows.stream().findFirst().map(Timestamp::toInstant);
    }

    Optional<Reading> latestReading(String cartId) {
        return jdbc.query("SELECT " + READING_COLUMNS
                + " FROM telemetry WHERE cart_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1", ROW, cartId)
                .stream().findFirst().map(Row::reading);
    }

    Optional<Delivery> delivery(String deliveryId) {
        return jdbc.query("SELECT delivery_id, cart_id, started_at, ended_at FROM deliveries WHERE delivery_id = ?",
                (rs, n) -> new Delivery(rs.getString(1), rs.getString(2), rs.getTimestamp(3).toInstant(),
                        rs.getTimestamp(4) == null ? null : rs.getTimestamp(4).toInstant()), deliveryId)
                .stream().findFirst();
    }

    record Page(List<Row> rows, String nextCursor) {
    }

    Page window(String cartId, Instant from, Instant toExclusive, String cursor, int limit) {
        StringBuilder sql = new StringBuilder("SELECT " + READING_COLUMNS
                + " FROM telemetry WHERE cart_id = ? AND recorded_at >= ?");
        List<Object> args = new ArrayList<>(List.of(cartId, Timestamp.from(from)));
        if (toExclusive != null) {
            sql.append(" AND recorded_at < ?");
            args.add(Timestamp.from(toExclusive));
        }
        if (cursor != null) {
            Cursor c = Cursor.decode(cursor);
            sql.append(" AND (recorded_at, id) > (?, ?)");
            args.add(Timestamp.from(c.recordedAt()));
            args.add(c.id());
        }
        sql.append(" ORDER BY recorded_at, id LIMIT ?");
        args.add(limit + 1);
        List<Row> rows = jdbc.query(sql.toString(), ROW, args.toArray());
        if (rows.size() <= limit) {
            return new Page(rows, null);
        }
        List<Row> page = rows.subList(0, limit);
        Row last = page.get(limit - 1);
        return new Page(page, new Cursor(last.reading().recordedAt(), last.id()).encode());
    }

    record Cursor(Instant recordedAt, long id) {

        String encode() {
            return Base64.getUrlEncoder().withoutPadding()
                    .encodeToString((recordedAt + "|" + id).getBytes(StandardCharsets.UTF_8));
        }

        static Cursor decode(String token) {
            try {
                String text = new String(Base64.getUrlDecoder().decode(token), StandardCharsets.UTF_8);
                int bar = text.indexOf('|');
                return new Cursor(Instant.parse(text.substring(0, bar)), Long.parseLong(text.substring(bar + 1)));
            } catch (IllegalArgumentException | DateTimeParseException | StringIndexOutOfBoundsException e) {
                throw new IllegalArgumentException("cursor is not valid");
            }
        }
    }

    private static Double dbl(ResultSet rs, String column) throws SQLException {
        return (Double) rs.getObject(column);
    }
}
