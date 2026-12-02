// Seed S = 9152
package com.example.demo;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;

class IngestIntegrationTest extends PostgresIntegrationTest {

    static String record(String id, String recordedAt, String temp1) {
        return """
                {"recordId":"%s","recordedAt":"%s","cabinTemp1C":%s,"cabinTemp2C":null,"doorOpen":false,
                 "compressorState":"ON","fanState":null,"batteryVoltageV":null,"batteryCurrentA":null,
                 "socPct":81.5,"latitude":null,"longitude":null,"faultBits":null}
                """.formatted(id, recordedAt, temp1);
    }

    static String batch(String cartId, String... records) {
        return """
                {"schemaVersion":1,"cartId":"%s","records":[%s]}
                """.formatted(cartId, String.join(",", records));
    }

    int count() {
        return jdbc.queryForObject("SELECT count(*) FROM telemetry", Integer.class);
    }

    @Test
    void validBatchIsStoredWithNullsForMissingSensors() throws Exception {
        String body = batch("1", record("r1", "2026-12-02T04:30:00Z", "4.2"),
                record("r2", "2026-12-02T04:30:10Z", "4.3"), record("r3", "2026-12-02T04:30:20Z", "null"));

        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.received").value(3))
                .andExpect(jsonPath("$.inserted").value(3))
                .andExpect(jsonPath("$.duplicates").value(0));

        assertThat(count()).isEqualTo(3);
        Map<String, Object> row = jdbc.queryForMap(
                "SELECT * FROM telemetry WHERE cart_id = '1' AND record_id = 'r1'");
        assertThat(row.get("cabin_temp1_c")).isEqualTo(4.2);
        assertThat(row.get("cabin_temp2_c")).isNull();
        assertThat(row.get("fan_state")).isNull();
        assertThat(row.get("latitude")).isNull();
        assertThat(row.get("door_open")).isEqualTo(false);
        assertThat(row.get("compressor_state")).isEqualTo("ON");
        assertThat(row.get("received_at")).isNotNull();
        assertThat(jdbc.queryForObject(
                "SELECT cabin_temp1_c IS NULL FROM telemetry WHERE record_id = 'r3'", Boolean.class)).isTrue();
    }

    @Test
    void identicalReplayAddsNoRows() throws Exception {
        String body = batch("1", record("r1", "2026-12-02T04:30:00Z", "4.2"),
                record("r2", "2026-12-02T04:30:10Z", "4.3"));
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk());
        assertThat(count()).isEqualTo(2);
        var before = jdbc.queryForList("SELECT id, received_at FROM telemetry ORDER BY id");

        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.inserted").value(0))
                .andExpect(jsonPath("$.duplicates").value(2));

        assertThat(count()).isEqualTo(2);
        assertThat(jdbc.queryForList("SELECT id, received_at FROM telemetry ORDER BY id")).isEqualTo(before);
    }

    @Test
    void mixedBatchWithConflictReturns409KeepsOriginalAndRollsBackNewRow() throws Exception {
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON)
                .content(batch("1", record("r1", "2026-12-02T04:30:00Z", "4.2")))).andExpect(status().isOk());
        var originalRow = jdbc.queryForMap("SELECT * FROM telemetry WHERE record_id = 'r1'");
        var originalCart = jdbc.queryForMap("SELECT * FROM carts WHERE cart_id = '1'");

        String mixed = batch("1", record("r-new", "2026-12-02T04:30:10Z", "4.4"),
                record("r1", "2026-12-02T04:30:00Z", "9.9"));
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(mixed))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("RECORD_CONFLICT"))
                .andExpect(jsonPath("$.conflictingRecordIds[0]").value("r1"));

        assertThat(count()).isEqualTo(1);
        assertThat(jdbc.queryForMap("SELECT * FROM telemetry WHERE record_id = 'r1'")).isEqualTo(originalRow);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM telemetry WHERE record_id = 'r-new'", Integer.class))
                .isZero();
        assertThat(jdbc.queryForMap("SELECT * FROM carts WHERE cart_id = '1'")).isEqualTo(originalCart);
    }

    @Test
    void sameRecordIdTwiceInOneBatchWithDifferentDataConflicts() throws Exception {
        String body = batch("1", record("r1", "2026-12-02T04:30:00Z", "4.2"),
                record("r1", "2026-12-02T04:30:00Z", "5.0"));
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isConflict());
        assertThat(count()).isZero();
    }

    @Test
    void sameRecordIdTwiceInOneBatchWithSameDataIsOneRow() throws Exception {
        String r = record("r1", "2026-12-02T04:30:00Z", "4.2");
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON)
                .content(batch("1", r, r)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.inserted").value(1))
                .andExpect(jsonPath("$.duplicates").value(1));
        assertThat(count()).isEqualTo(1);
    }

    @Test
    void sameRecordIdForDifferentCartsIsAllowed() throws Exception {
        String r = record("r1", "2026-12-02T04:30:00Z", "4.2");
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(batch("1", r)))
                .andExpect(status().isOk());
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(batch("2", r)))
                .andExpect(status().isOk());
        assertThat(count()).isEqualTo(2);
    }

    @Test
    void subMicrosecondTimestampRetryIsNotAConflict() throws Exception {
        String body = batch("1", record("r1", "2026-12-02T04:30:00.123456789Z", "4.2"));
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk());
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.duplicates").value(1));
    }

    @Test
    void suspiciousButParseableReadingsArePreserved() throws Exception {
        String body = batch("1", record("hot", "2026-12-02T04:30:00Z", "43.97"));
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk());
        assertThat(jdbc.queryForObject("SELECT cabin_temp1_c FROM telemetry WHERE record_id = 'hot'", Double.class))
                .isEqualTo(43.97);
    }

    @Test
    void invalidBatchesAreRejectedWithoutWriting() throws Exception {
        List<String> bodies = List.of(
                """
                {"schemaVersion":2,"cartId":"1","records":[%s]}""".formatted(record("r1", "2026-12-02T04:30:00Z", "4.2")),
                """
                {"schemaVersion":1,"cartId":"1","records":[]}""",
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordedAt":"2026-12-02T04:30:00Z"}]}""",
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordId":"x"}]}""",
                """
                {"schemaVersion":1,"cartId":"bad id!","records":[%s]}""".formatted(record("r1", "2026-12-02T04:30:00Z", "4.2")),
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordId":"x","recordedAt":"2026-12-02T04:30:00Z","compressorState":"MAYBE"}]}""",
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordId":"x","recordedAt":"2026-12-02T04:30:00Z","cabinTemp1C":1e9}]}""",
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordId":"x","recordedAt":"not-a-time"}]}""",
                """
                {"schemaVersion":1,"cartId":"1","records":[{"recordId":"x","recordedAt":"2099-01-01T00:00:00Z"}]}""",
                "{not json");
        for (String body : bodies) {
            mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON).content(body))
                    .andExpect(status().isBadRequest());
        }
        assertThat(count()).isZero();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM carts", Integer.class)).isZero();
    }

    @Test
    void oversizedBatchIsRejected() throws Exception {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 501; i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(record("r" + i, "2026-12-02T04:30:00Z", "4.2"));
        }
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON)
                .content("{\"schemaVersion\":1,\"cartId\":\"1\",\"records\":[" + sb + "]}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("BATCH_TOO_LARGE"));
        assertThat(count()).isZero();
    }
}
