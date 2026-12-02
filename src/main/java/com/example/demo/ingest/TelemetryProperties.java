// Seed S = 9152
package com.example.demo.ingest;

import java.time.Duration;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties(prefix = "telemetry")
public record TelemetryProperties(
        @DefaultValue("500") int maxBatchSize,
        @DefaultValue("24h") Duration maxFutureSkew) {
}
