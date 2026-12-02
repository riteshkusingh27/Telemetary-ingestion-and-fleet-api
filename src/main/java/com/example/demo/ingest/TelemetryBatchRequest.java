// Seed S = 9152
package com.example.demo.ingest;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record TelemetryBatchRequest(
        @NotNull @Schema(example = "1") Integer schemaVersion,
        @NotBlank @Size(max = 64) @Pattern(regexp = "[A-Za-z0-9._-]+") @Schema(example = "cart-0042") String cartId,
        @NotEmpty List<@NotNull @Valid TelemetryRecord> records) {
}
