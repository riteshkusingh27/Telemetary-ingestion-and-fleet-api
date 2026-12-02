// Seed S = 9152
package com.example.demo.ingest;

import java.time.Instant;
import java.time.temporal.ChronoUnit;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;

public record TelemetryRecord(
        @NotBlank @Size(max = 128) @Pattern(regexp = "[A-Za-z0-9._:-]+")
        @Schema(example = "a-stable-unique-id") String recordId,
        @NotNull @Schema(example = "2026-12-02T04:30:00Z") Instant recordedAt,
        @DecimalMin("-100") @DecimalMax("200") @Schema(example = "4.2", nullable = true) Double cabinTemp1C,
        @DecimalMin("-100") @DecimalMax("200") @Schema(example = "4.4", nullable = true) Double cabinTemp2C,
        @Schema(nullable = true) Boolean doorOpen,
        @Pattern(regexp = "ON|OFF") @Schema(allowableValues = {"ON", "OFF"}, nullable = true) String compressorState,
        @Pattern(regexp = "ON|OFF") @Schema(allowableValues = {"ON", "OFF"}, nullable = true) String fanState,
        @DecimalMin("0") @DecimalMax("1000") @Schema(nullable = true) Double batteryVoltageV,
        @DecimalMin("-1000") @DecimalMax("1000") @Schema(nullable = true) Double batteryCurrentA,
        @DecimalMin("0") @DecimalMax("100") @Schema(nullable = true) Double socPct,
        @DecimalMin("-90") @DecimalMax("90") @Schema(nullable = true) Double latitude,
        @DecimalMin("-180") @DecimalMax("180") @Schema(nullable = true) Double longitude,
        @PositiveOrZero @Schema(nullable = true) Long faultBits) {

    public TelemetryRecord normalized() {
        return new TelemetryRecord(recordId, recordedAt == null ? null : recordedAt.truncatedTo(ChronoUnit.MICROS),
                cabinTemp1C, cabinTemp2C, doorOpen, compressorState, fanState, batteryVoltageV, batteryCurrentA,
                socPct, latitude, longitude, faultBits);
    }
}
