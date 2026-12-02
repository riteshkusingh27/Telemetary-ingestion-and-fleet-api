// Seed S = 9152
package com.example.demo.fleet;

import java.time.Instant;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;

public final class FleetViews {

    private FleetViews() {
    }

    public record Reading(
            String recordId,
            Instant recordedAt,
            Instant receivedAt,
            Double cabinTemp1C,
            Double cabinTemp2C,
            Boolean doorOpen,
            String compressorState,
            String fanState,
            Double batteryVoltageV,
            Double batteryCurrentA,
            Double socPct,
            Double latitude,
            Double longitude,
            Long faultBits) {
    }

    @Schema(description = "latestReading is the reading with the newest recordedAt (device time). "
            + "lastReceivedAt is the last time the server committed a batch for the cart (server time).")
    public record CartStatus(String cartId, Instant lastReceivedAt, Reading latestReading) {
    }

    @Schema(description = "Readings with from <= recordedAt < to, ordered by recordedAt then internal id. "
            + "An empty items list with nextCursor null means no readings were stored for the window.")
    public record TelemetryPage(String cartId, Instant from, Instant to, int count, String nextCursor,
            List<Reading> items) {
    }

    @Schema(description = "Temperature of one reading. A null value means the sensor value was missing.")
    public record Temperature(String recordId, Instant recordedAt, Double cabinTemp1C, Double cabinTemp2C) {
    }

    @Schema(description = "Temperatures with startedAt <= recordedAt < endedAt. When endedAt is null the delivery is "
            + "ongoing and the window is open ended. An empty items list with nextCursor null means no readings "
            + "were stored for the window.")
    public record DeliveryTemperatures(String deliveryId, String cartId, Instant startedAt, Instant endedAt,
            int count, String nextCursor, List<Temperature> items) {
    }

    record Delivery(String deliveryId, String cartId, Instant startedAt, Instant endedAt) {
    }
}
