// Seed S = 9152
package com.example.demo.ingest;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/telemetry")
@Tag(name = "Ingestion")
public class IngestController {

    private final IngestService service;

    public IngestController(IngestService service) {
        this.service = service;
    }

    @PostMapping("/batches")
    @Operation(summary = "Ingest a batch of telemetry records for one cart",
            description = "Idempotent per (cartId, recordId). The whole batch commits or none of it does.")
    @ApiResponse(responseCode = "200", description = "Batch committed; records already stored with identical data are counted as duplicates")
    @ApiResponse(responseCode = "400", description = "Validation failure, unsupported schemaVersion, oversized batch or malformed JSON")
    @ApiResponse(responseCode = "409", description = "A recordId already exists with different data; nothing from the batch was stored")
    public BatchResult ingest(@Valid @RequestBody TelemetryBatchRequest request) {
        return service.ingest(request);
    }
}
