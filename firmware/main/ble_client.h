#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "eink_proto.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool     has_frame;
    uint32_t frame_hash;
    bool     fast_refresh;
    bool     force_co2_requested;
} ble_client_event_t;

/**
 * Initialize NimBLE peripheral stack, GATT service (e14b0001-...), and device name
 * ("EINK-XXXX" derived from BLE MAC address).
 *
 * Caller provides a contiguous 30,000-byte framebuffer (bw[15000] || red[15000])
 * where verified incoming GATT frames are decoded directly in-place.
 */
esp_err_t ble_client_init(uint8_t *shared_fb_bw_red, size_t shared_fb_size);

/**
 * Update the 16-byte telemetry Manufacturer Data and start/refresh BLE advertising.
 */
esp_err_t ble_client_update_adv(const eink_ble_adv_telemetry_t *telemetry);

/**
 * Stop BLE advertising (and disconnect any peer) cleanly before entering Deep Sleep.
 */
void ble_client_stop(void);

/**
 * True if a BLE central (FnOS Gateway) is currently connected.
 */
bool ble_client_is_connected(void);

/**
 * Block up to timeout_ms waiting for a decoded new EINK v1 frame or force-CO2 command.
 * Returns true if an event occurred (and populates *out_evt).
 */
bool ble_client_wait_event(uint32_t timeout_ms, ble_client_event_t *out_evt);

/**
 * Retrieve the BLE device local name (e.g. "EINK-938C").
 */
const char *ble_client_get_device_name(void);

#ifdef __cplusplus
}
#endif
