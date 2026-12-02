// Seed S = 9152
package com.example.demo.fleet;

import java.time.Instant;

import com.example.demo.fleet.FleetViews.CartStatus;
import com.example.demo.fleet.FleetViews.Delivery;
import com.example.demo.fleet.FleetViews.DeliveryTemperatures;
import com.example.demo.fleet.FleetViews.Temperature;
import com.example.demo.fleet.FleetViews.TelemetryPage;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.ExampleObject;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.tags.Tag;

import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
@Tag(name = "Fleet")
public class FleetController {

    static final int DEFAULT_LIMIT = 100;
    static final int MAX_LIMIT = 1000;

    private static final String NOT_FOUND_EXAMPLE = """
            {"status":404,"title":"Not found","detail":"Cart 'cart-9999' has never sent telemetry","code":"CART_NOT_FOUND"}""";
    private static final String BAD_REQUEST_EXAMPLE = """
            {"status":400,"title":"Invalid request","detail":"from must be before to","code":"INVALID_REQUEST"}""";

    private final FleetRepository repository;

    FleetController(FleetRepository repository) {
        this.repository = repository;
    }

    @GetMapping("/carts/{cartId}/status")
    @Operation(summary = "Latest reading and last server contact for a cart",
            description = "latestReading is chosen by device recordedAt, so a late-arriving older reading never "
                    + "replaces a newer one. lastReceivedAt is server time of the most recent committed batch.")
    @ApiResponse(responseCode = "404", description = "Cart has never sent telemetry",
            content = @Content(examples = @ExampleObject(value = NOT_FOUND_EXAMPLE)))
    public CartStatus status(@PathVariable String cartId) {
        Instant lastReceived = repository.lastReceivedAt(cartId).orElseThrow(() -> cartNotFound(cartId));
        return new CartStatus(cartId, lastReceived, repository.latestReading(cartId).orElse(null));
    }

    @GetMapping("/carts/{cartId}/telemetry")
    @Operation(summary = "Telemetry for a cart in a time range",
            description = "Half-open range from <= recordedAt < to, ordered by recordedAt then internal id. "
                    + "Pass nextCursor back as cursor to read the next page.")
    @ApiResponse(responseCode = "400", description = "Missing or invalid from/to/limit/cursor",
            content = @Content(examples = @ExampleObject(value = BAD_REQUEST_EXAMPLE)))
    @ApiResponse(responseCode = "404", description = "Cart has never sent telemetry",
            content = @Content(examples = @ExampleObject(value = NOT_FOUND_EXAMPLE)))
    public TelemetryPage telemetry(
            @PathVariable String cartId,
            @Parameter(description = "Inclusive start, ISO-8601 UTC", example = "2026-12-01T02:00:00Z")
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) Instant from,
            @Parameter(description = "Exclusive end, ISO-8601 UTC", example = "2026-12-01T02:10:00Z")
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) Instant to,
            @Parameter(description = "Page size, 1 to 1000") @RequestParam(defaultValue = "100") int limit,
            @RequestParam(required = false) String cursor) {
        if (!from.isBefore(to)) {
            throw new IllegalArgumentException("from must be before to");
        }
        checkLimit(limit);
        repository.lastReceivedAt(cartId).orElseThrow(() -> cartNotFound(cartId));
        var page = repository.window(cartId, from, to, cursor, limit);
        var items = page.rows().stream().map(FleetRepository.Row::reading).toList();
        return new TelemetryPage(cartId, from, to, items.size(), page.nextCursor(), items);
    }

    @GetMapping("/deliveries/{deliveryId}/temperatures")
    @Operation(summary = "Temperature history for a delivery window",
            description = "Looks up the delivery's cart and window, then returns startedAt <= recordedAt < endedAt. "
                    + "Missing sensor values are null. A delivery with no stored readings returns an empty list.")
    @ApiResponse(responseCode = "404", description = "Unknown delivery",
            content = @Content(examples = @ExampleObject(
                    value = "{\"status\":404,\"title\":\"Not found\",\"detail\":\"Delivery 'X' does not exist\",\"code\":\"DELIVERY_NOT_FOUND\"}")))
    public DeliveryTemperatures temperatures(
            @PathVariable String deliveryId,
            @Parameter(description = "Page size, 1 to 1000") @RequestParam(defaultValue = "100") int limit,
            @RequestParam(required = false) String cursor) {
        checkLimit(limit);
        Delivery delivery = repository.delivery(deliveryId).orElseThrow(() -> new NotFoundException(
                "DELIVERY_NOT_FOUND", "Delivery '" + deliveryId + "' does not exist"));
        var page = repository.window(delivery.cartId(), delivery.startedAt(), delivery.endedAt(), cursor, limit);
        var items = page.rows().stream().map(r -> new Temperature(r.reading().recordId(), r.reading().recordedAt(),
                r.reading().cabinTemp1C(), r.reading().cabinTemp2C())).toList();
        return new DeliveryTemperatures(delivery.deliveryId(), delivery.cartId(), delivery.startedAt(),
                delivery.endedAt(), items.size(), page.nextCursor(), items);
    }

    private static void checkLimit(int limit) {
        if (limit < 1 || limit > MAX_LIMIT) {
            throw new IllegalArgumentException("limit must be between 1 and " + MAX_LIMIT);
        }
    }

    private static NotFoundException cartNotFound(String cartId) {
        return new NotFoundException("CART_NOT_FOUND", "Cart '" + cartId + "' has never sent telemetry");
    }
}
