// Seed S = 9152
package com.example.demo.ingest;

public class BatchRejectedException extends RuntimeException {

    private final String code;

    public BatchRejectedException(String code, String message) {
        super(message);
        this.code = code;
    }

    public String code() {
        return code;
    }
}
