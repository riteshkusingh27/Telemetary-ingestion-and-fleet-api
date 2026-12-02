// Seed S = 9152
package com.example.demo;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

class FleetIntegrationTest extends PostgresIntegrationTest {

    private final ObjectMapper json = new ObjectMapper();

    void ingest(String cartId, String... records) throws Exception {
        mvc.perform(post("/api/v1/telemetry/batches").contentType(MediaType.APPLICATION_JSON)
                .content(IngestIntegrationTest.batch(cartId, records))).andExpect(status().isOk());
    }

    String rec(String id, String at, String temp) {
        return IngestIntegrationTest.record(id, at, temp);
    }

    @Test
    void lateOlderReadingDoesNotReplaceNewerStatusButUpdatesLastContact() throws Exception {
        ingest("1", rec("new", "2026-12-02T10:00:00Z", "5.5"));
        Instant firstContact = Instant.parse(
                json.readTree(mvc.perform(get("/api/v1/carts/1/status")).andReturn().getResponse().getContentAsString())
                        .get("lastReceivedAt").asString());

        ingest("1", rec("old", "2026-12-02T09:00:00Z", "3.3"));

        MvcResult result = mvc.perform(get("/api/v1/carts/1/status"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.latestReading.recordId").value("new"))
                .andExpect(jsonPath("$.latestReading.cabinTemp1C").value(5.5))
                .andReturn();
        Instant secondContact = Instant.parse(json.readTree(result.getResponse().getContentAsString())
                .get("lastReceivedAt").asString());
        assertThat(secondContact).isAfter(firstContact);
    }

    @Test
    void deliveryWindowIsHalfOpenAndMissingTemperaturesAreNull() throws Exception {
        ingest("1",
                rec("before", "2026-12-01T01:59:50Z", "9.0"),
                rec("at-start", "2026-12-01T02:00:00Z", "4.1"),
                rec("missing", "2026-12-01T03:00:00Z", "null"),
                rec("last", "2026-12-01T03:59:50Z", "4.9"),
                rec("at-end", "2026-12-01T04:00:00Z", "9.9"));

        mvc.perform(get("/api/v1/deliveries/DLV-DEMO-001/temperatures"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cartId").value("1"))
                .andExpect(jsonPath("$.count").value(3))
                .andExpect(jsonPath("$.items[0].recordId").value("at-start"))
                .andExpect(jsonPath("$.items[1].recordId").value("missing"))
                .andExpect(jsonPath("$.items[1].cabinTemp1C").doesNotExist())
                .andExpect(jsonPath("$.items[2].recordId").value("last"))
                .andExpect(jsonPath("$.nextCursor").doesNotExist());
    }

    @Test
    void deliveryWithNoReadingsReturnsEmptyListNotAnError() throws Exception {
        mvc.perform(get("/api/v1/deliveries/DLV-DEMO-001/temperatures"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.count").value(0))
                .andExpect(jsonPath("$.items").isEmpty());
    }

    @Test
    void paginationIsStableAcrossPagesWithTiedTimestamps() throws Exception {
        List<String> ids = new ArrayList<>();
        List<String> records = new ArrayList<>();
        for (int i = 0; i < 25; i++) {
            String id = "r%02d".formatted(i);
            ids.add(id);
            String at = Instant.parse("2026-12-02T00:00:00Z").plusSeconds((i / 2) * 10L).toString();
            records.add(rec(id, at, "4.0"));
        }
        ingest("1", records.toArray(String[]::new));

        List<String> seen = new ArrayList<>();
        String cursor = null;
        int pages = 0;
        do {
            String url = "/api/v1/carts/1/telemetry?from=2026-12-02T00:00:00Z&to=2026-12-03T00:00:00Z&limit=10"
                    + (cursor == null ? "" : "&cursor=" + cursor);
            JsonNode page = json.readTree(mvc.perform(get(url)).andExpect(status().isOk()).andReturn().getResponse()
                    .getContentAsString());
            page.get("items").forEach(n -> seen.add(n.get("recordId").asString()));
            cursor = page.get("nextCursor").isNull() ? null : page.get("nextCursor").asString();
            pages++;
        } while (cursor != null);

        assertThat(pages).isEqualTo(3);
        assertThat(seen).containsExactlyElementsOf(ids);
    }

    @Test
    void errorsAreExplicit() throws Exception {
        mvc.perform(get("/api/v1/carts/nope/status")).andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("CART_NOT_FOUND"));
        mvc.perform(get("/api/v1/carts/nope/telemetry?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z"))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/deliveries/nope/temperatures")).andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("DELIVERY_NOT_FOUND"));
        ingest("1", rec("a", "2026-12-02T00:00:00Z", "4.0"));
        mvc.perform(get("/api/v1/carts/1/telemetry?from=2026-12-02T00:00:00Z&to=2026-12-01T00:00:00Z"))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/v1/carts/1/telemetry?from=2026-12-01T00:00:00Z")).andExpect(status().isBadRequest());
        mvc.perform(get("/api/v1/carts/1/telemetry?from=yesterday&to=today")).andExpect(status().isBadRequest());
        mvc.perform(get("/api/v1/carts/1/telemetry?from=2026-12-01T00:00:00Z&to=2026-12-03T00:00:00Z&limit=0"))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/v1/carts/1/telemetry?from=2026-12-01T00:00:00Z&to=2026-12-03T00:00:00Z&limit=1001"))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/v1/carts/1/telemetry?from=2026-12-01T00:00:00Z&to=2026-12-03T00:00:00Z&cursor=garbage"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void openApiDocumentListsAllEndpoints() throws Exception {
        String doc = mvc.perform(get("/v3/api-docs")).andExpect(status().isOk()).andReturn().getResponse()
                .getContentAsString();
        assertThat(doc).contains("/api/v1/telemetry/batches", "/api/v1/carts/{cartId}/status",
                "/api/v1/carts/{cartId}/telemetry", "/api/v1/deliveries/{deliveryId}/temperatures");
    }
}
