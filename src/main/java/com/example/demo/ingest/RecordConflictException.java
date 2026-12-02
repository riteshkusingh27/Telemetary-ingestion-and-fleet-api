// Seed S = 9152
package com.example.demo.ingest;

import java.util.List;

public class RecordConflictException extends RuntimeException {

    private final List<String> recordIds;

    public RecordConflictException(List<String> recordIds) {
        super("Records already stored with different data: " + recordIds);
        this.recordIds = List.copyOf(recordIds);
    }

    public List<String> recordIds() {
        return recordIds;
    }
}
