#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SCD41_I2C_ADDR 0x62

typedef struct {
    uint16_t co2_ppm;          /* CO2 concentration in ppm (valid when co2_valid == true) */
    float temperature_c;       /* Ambient temperature in degrees Celsius */
    float humidity_pct;        /* Relative humidity in %RH (0..100) */
    bool co2_valid;            /* true for full 0x219D single-shot; false for fast 0x2196 RHT-only */
    bool valid;                /* true if measurement succeeded with valid CRC8 */
} scd41_reading_t;

typedef struct {
    bool present;
    uint64_t serial_number;    /* 48-bit factory serial number */
} scd41_info_t;

/**
 * Initialize I2C master bus on PIN_I2C_SDA / PIN_I2C_SCL and probe SCD41 (0x62).
 * Wakes the sensor if asleep, stops any residual periodic measurement, and reads
 * the 48-bit factory serial number (CRC-8 verified).
 */
esp_err_t scd41_init(scd41_info_t *out_info);

/**
 * Release I2C master bus resources (safe before deep sleep).
 */
void scd41_deinit(void);

/**
 * Wake SCD41 from power-down mode (0x36F6, 30 ms). Safe to call even if already awake.
 */
esp_err_t scd41_wake_up(void);

/**
 * Enter ultra-low-power sleep mode (0x36E0, ~0.5 uA standby current).
 */
esp_err_t scd41_power_down(void);

/**
 * Perform one on-demand full single-shot measurement (0x219D, ~5 s) for CO2 + T + RH,
 * polling data_ready (0xE4B8) and verifying all 3 Sensirion CRC-8 checksums.
 *
 * Set discard_first=true on cold power-up to drop the first warm-up sample per
 * Sensirion SCD41 Low-Power Single-Shot datasheet recommendation.
 */
esp_err_t scd41_measure_single_shot(scd41_reading_t *out, bool discard_first);

/**
 * Perform fast on-demand Temperature + Humidity ONLY measurement (0x2196, ~50 ms).
 * Draws ~100x less energy than full CO2 measurement, allowing 60s T/RH updates
 * while running CO2 single-shot every 5 minutes (300s) for multi-month battery life.
 */
esp_err_t scd41_measure_single_shot_rht_only(scd41_reading_t *out);

#ifdef __cplusplus
}
#endif
