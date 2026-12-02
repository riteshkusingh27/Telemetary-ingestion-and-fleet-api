// Seed S = 9152
package com.example.demo;

import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Info;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
class OpenApiConfig {

    @Bean
    OpenAPI openApi() {
        return new OpenAPI().info(new Info()
                .title("Cart telemetry ingestion and fleet API")
                .version("1")
                .description("Seed S = 9152. Timestamps are ISO-8601 UTC. recordedAt is device time and drives "
                        + "history and latest reading; receivedAt is server time and drives last contact."));
    }
}
