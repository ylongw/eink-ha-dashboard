#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Panel geometry: Good Display GDEY042Z98 (4.2" 400x300 Black/White/Red, SSD1683) */
#define SSD1683_WIDTH       400
#define SSD1683_HEIGHT      300
#define SSD1683_ROW_BYTES   (SSD1683_WIDTH / 8)                  /* 50 bytes/row */
#define SSD1683_PLANE_BYTES (SSD1683_ROW_BYTES * SSD1683_HEIGHT) /* 15,000 bytes/plane */

typedef struct {
    bool     temp_load_ok;
    uint32_t temp_load_ms;
    uint8_t  status_reg_2f;
    uint8_t  temp_raw[2];
    bool     temp_valid;
    float    temp_celsius;
} ssd1683_chip_info_t;

typedef struct {
    size_t   bw_checked;
    size_t   bw_matched;
    size_t   red_checked;
    size_t   red_matched;
    bool     all_passed;
    uint8_t  bw_sample_exp[8];
    uint8_t  bw_sample_got[8];
    uint8_t  red_sample_exp[8];
    uint8_t  red_sample_got[8];
} ssd1683_ram_verify_t;

/**
 * Initialize GPIO pins, SPI2 bus (4 MHz write + 500 kHz 3-wire SIO readback),
 * perform hardware reset + SWRESET + standard GDEY042Z98 initialization.
 */
esp_err_t ssd1683_init(uint32_t *swreset_busy_ms);

/**
 * Trigger internal temperature sensor read (0x18=0x80, 0x22=0xB1, 0x20)
 * and read back 0x2F (Status) and 0x1B (12-bit signed die temperature) over 3-wire SPI.
 */
esp_err_t ssd1683_probe_chip(ssd1683_chip_info_t *info);

/**
 * Write full 400x300 dual-plane framebuffers to SSD1683 internal RAM:
 *   bw  -> Command 0x24 (1 = White, 0 = Black, MSB first)
 *   red -> Command 0x26 (1 = Red,   0 = Not Red, MSB first)
 */
esp_err_t ssd1683_write_frame(const uint8_t *bw, const uint8_t *red);

/**
 * Read back sampled regions from both BW RAM (0x41=0x00) and RED RAM (0x41=0x01)
 * via Command 0x27 over 3-wire SPI and compare byte-for-byte against written buffers.
 */
esp_err_t ssd1683_verify_ram(const uint8_t *bw, const uint8_t *red, ssd1683_ram_verify_t *result);

/**
 * Trigger full 3-color display update:
 *   fast_mode = false -> Standard OTP temperature LUT (0x22=0xF7, ~14-16s, best contrast)
 *   fast_mode = true  -> Fast OTP update (0x1A=0x5A, 0x22=0x91/0xC7, ~10-11s)
 */
esp_err_t ssd1683_refresh_full(bool fast_mode, uint32_t *busy_ms);

/**
 * Enter ultra-low-power Deep Sleep Mode 2 (0x10=0x11).
 * Turns off panel boost voltages; wakes cleanly via hardware reset on next ssd1683_init().
 */
esp_err_t ssd1683_deep_sleep(void);

/** Read current BUSY pin logic level (1 = busy, 0 = idle). */
int ssd1683_get_busy_level(void);

#ifdef __cplusplus
}
#endif
