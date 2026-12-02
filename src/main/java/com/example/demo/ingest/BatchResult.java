// Seed S = 9152
package com.example.demo.ingest;

import java.time.Instant;

public record BatchResult(String cartId, int received, int inserted, int duplicates, Instant receivedAt) {
}
