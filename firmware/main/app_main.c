#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "driver/usb_serial_jtag.h"
#include "esp_chip_info.h"
#include "esp_idf_version.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_sleep.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "ble_client.h"
#include "board_pins.h"
#include "eink_proto.h"
#include "scd41.h"
#include "ssd1683.h"

static const char *TAG = "app_main";

/* =========================================================================
 * Production Cadence & Power Policy
 *   - Temp & Humidity : measured & advertised every 60 s (fast 50 ms RHT-only)
 *   - CO2 (SCD41)     : measured on cold boot + every 5 min (5 x 60 s = 300 s)
 *                       (saves ~80% CO2 lamp energy -> ~4-5 months on 1200 mAh)
 *   - USB connected   : stays awake in continuous 60 s FreeRTOS loop so USB
 *                       logs, flashing, and instant GATT frame pushes work
 *   - Battery only    : 5 s BLE window per 60 s wake, then ~20 uA Deep Sleep
 * ========================================================================= */
#define TELEMETRY_PERIOD_SEC        60
#define CO2_MEASURE_INTERVAL_CYCLES 5
#define BATTERY_ADV_WINDOW_MS       5000
#define BATTERY_GATT_MAX_WAIT_MS    18000

/* Contiguous 30 KB dual-plane BWR framebuffer: [0..14999]=BW, [15000..29999]=RED */
static uint8_t s_fb_bw_red[EINK_RAW_FRAME_BYTES] __attribute__((aligned(4)));

/* Retained across ESP32-C3 Deep Sleep wakes */
static RTC_DATA_ATTR uint16_t s_rtc_seq = 0;
static RTC_DATA_ATTR uint16_t s_rtc_last_co2_ppm = 0;
static RTC_DATA_ATTR uint32_t s_rtc_frame_hash = 0;
static RTC_DATA_ATTR bool     s_rtc_initialized = false;

static uint32_t nvs_load_frame_hash(void)
{
    nvs_handle_t h;
    uint32_t hash = 0;
    if (nvs_open("eink", NVS_READONLY, &h) == ESP_OK) {
        (void)nvs_get_u32(h, "frame_hash", &hash);
        nvs_close(h);
    }
    return hash;
}

static void nvs_save_frame_hash(uint32_t hash)
{
    nvs_handle_t h;
    if (nvs_open("eink", NVS_READWRITE, &h) == ESP_OK) {
        if (nvs_set_u32(h, "frame_hash", hash) == ESP_OK) {
            (void)nvs_commit(h);
        }
        nvs_close(h);
    }
}

static esp_err_t paint_received_frame(uint32_t frame_hash, bool fast_refresh)
{
    uint32_t swreset_ms = 0;
    esp_err_t err = ssd1683_init(&swreset_ms);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "SSD1683 init failed: %s", esp_err_to_name(err));
        return err;
    }

    const uint8_t *bw = s_fb_bw_red;
    const uint8_t *red = s_fb_bw_red + EINK_PLANE_BYTES;

    err = ssd1683_write_frame(bw, red);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "SSD1683 write_frame failed: %s", esp_err_to_name(err));
        ssd1683_deep_sleep();
        return err;
    }

    uint32_t refresh_ms = 0;
    err = ssd1683_refresh_full(fast_refresh, &refresh_ms);
    ssd1683_deep_sleep();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "SSD1683 refresh failed: %s", esp_err_to_name(err));
        return err;
    }

    s_rtc_frame_hash = frame_hash;
    nvs_save_frame_hash(frame_hash);
    ESP_LOGI(TAG, "E-Ink refreshed cleanly: hash=%08lx (%s, %lu ms)",
             (unsigned long)frame_hash, fast_refresh ? "fast" : "std",
             (unsigned long)refresh_ms);
    return ESP_OK;
}

static void sample_scd41(bool do_full_co2, bool cold_boot, bool *out_present,
                         scd41_reading_t *out_reading)
{
    memset(out_reading, 0, sizeof(*out_reading));
    *out_present = false;

    scd41_info_t info = {0};
    if (scd41_init(&info) != ESP_OK || !info.present) {
        return;
    }
    *out_present = true;

    esp_err_t err;
    if (do_full_co2) {
        err = scd41_measure_single_shot(out_reading, cold_boot);
        if (err == ESP_OK && out_reading->co2_valid) {
            s_rtc_last_co2_ppm = out_reading->co2_ppm;
        }
    } else {
        err = scd41_measure_single_shot_rht_only(out_reading);
        if (err == ESP_OK) {
            out_reading->co2_ppm = s_rtc_last_co2_ppm;
            out_reading->co2_valid = false; /* cached CO2 from latest 5-min read */
        }
    }

    (void)scd41_power_down();
    scd41_deinit();
}

static void build_adv_telemetry(const scd41_reading_t *r, bool scd_ok, bool usb_on,
                                bool cold_boot, eink_ble_adv_telemetry_t *out)
{
    memset(out, 0, sizeof(*out));
    out->version = EINK_PROTO_VERSION;
    out->flags = 0;
    if (r->co2_valid)  out->flags |= EINK_ADV_FLAG_CO2_FRESH;
    if (usb_on)        out->flags |= EINK_ADV_FLAG_USB_POWERED;
    if (scd_ok)        out->flags |= EINK_ADV_FLAG_SCD41_OK;
    if (cold_boot)     out->flags |= EINK_ADV_FLAG_BOOT_FIRST;

    out->seq = s_rtc_seq;
    if (r->valid) {
        out->temp_c_x100 = (int16_t)lroundf(r->temperature_c * 100.0f);
        out->rh_pct_x100 = (uint16_t)lroundf(r->humidity_pct * 100.0f);
    } else {
        out->temp_c_x100 = INT16_MIN;
        out->rh_pct_x100 = 0xFFFF;
    }
    out->co2_ppm = r->valid ? r->co2_ppm : s_rtc_last_co2_ppm;
    out->bat_mv = 0; /* Battery ADC (IO0) enabled once LiPo + divider are wired */
    out->current_frame_hash = s_rtc_frame_hash;
}

void app_main(void)
{
    esp_sleep_wakeup_cause_t wake_cause = esp_sleep_get_wakeup_cause();
    bool is_cold_boot = (wake_cause != ESP_SLEEP_WAKEUP_TIMER) || !s_rtc_initialized;
    bool usb_connected = usb_serial_jtag_is_connected();

    if (is_cold_boot && usb_connected) {
        vTaskDelay(pdMS_TO_TICKS(1200));
    }

    /* Initialize NVS (required by NimBLE & persistent frame_hash) */
    esp_err_t nvs_err = nvs_flash_init();
    if (nvs_err == ESP_ERR_NVS_NO_FREE_PAGES || nvs_err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nvs_err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nvs_err);

    if (is_cold_boot) {
        s_rtc_frame_hash = nvs_load_frame_hash();
        s_rtc_seq = 0;
        s_rtc_last_co2_ppm = 0;
        s_rtc_initialized = true;
    }

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_BT);

    esp_chip_info_t chip = {0};
    esp_chip_info(&chip);

    ESP_LOGI(TAG, "==============================================================");
    ESP_LOGI(TAG, " E-Ink HA Dashboard v2.0 (Pure-C NimBLE + SCD41 + SSD1683)");
    ESP_LOGI(TAG, " ESP32-C3 rev %d | BT MAC: %02X:%02X:%02X:%02X:%02X:%02X | Mode: %s",
             chip.revision, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5],
             usb_connected ? "USB-DEV (always-on BLE)" : "BATTERY (60s Deep Sleep)");
    ESP_LOGI(TAG, " Cadence: T/RH every %ds | CO2 every %ds | Stored Hash: %08lx",
             TELEMETRY_PERIOD_SEC, TELEMETRY_PERIOD_SEC * CO2_MEASURE_INTERVAL_CYCLES,
             (unsigned long)s_rtc_frame_hash);
    ESP_LOGI(TAG, "==============================================================");

    /* Initialize NimBLE peripheral + GATT EINK v1 receiver */
    ESP_ERROR_CHECK(ble_client_init(s_fb_bw_red, sizeof(s_fb_bw_red)));

    bool force_co2_next = false;

    while (true) {
        int64_t cycle_start_us = esp_timer_get_time();
        usb_connected = usb_serial_jtag_is_connected();

        bool do_full_co2 = force_co2_next ||
                           (s_rtc_seq == 0) ||
                           ((s_rtc_seq % CO2_MEASURE_INTERVAL_CYCLES) == 0) ||
                           (s_rtc_last_co2_ppm == 0);
        bool discard_first = (s_rtc_seq == 0) && is_cold_boot;
        force_co2_next = false;

        /* 1. Read SCD41 (5s full CO2 every 5 min, 50ms fast RHT every 60 s) */
        bool scd_ok = false;
        scd41_reading_t reading = {0};
        sample_scd41(do_full_co2, discard_first, &scd_ok, &reading);

        s_rtc_seq++;

        /* 2. Publish fresh telemetry in BLE Manufacturer Data (Company ID 0xE14B) */
        eink_ble_adv_telemetry_t adv_pkt = {0};
        build_adv_telemetry(&reading, scd_ok, usb_connected, is_cold_boot, &adv_pkt);
        is_cold_boot = false;
        ESP_ERROR_CHECK(ble_client_update_adv(&adv_pkt));

        ESP_LOGI(TAG, "[Cycle #%u] BLE Adv '%s' | T=%.2f C | RH=%.1f%% | CO2=%u ppm (%s) | Hash=%08lx",
                 (unsigned)adv_pkt.seq,
                 ble_client_get_device_name(),
                 reading.valid ? reading.temperature_c : -99.0f,
                 reading.valid ? reading.humidity_pct : 0.0f,
                 (unsigned)adv_pkt.co2_ppm,
                 reading.co2_valid ? "fresh" : "cached",
                 (unsigned long)adv_pkt.current_frame_hash);

        /* 3. Wait for gateway GATT frame push (or cycle end) */
        if (usb_connected) {
            /* USB-powered bench/dev mode: stay connectable continuously for the full 60s slot */
            while (true) {
                int64_t elapsed_ms = (esp_timer_get_time() - cycle_start_us) / 1000;
                int64_t remain_ms = ((int64_t)TELEMETRY_PERIOD_SEC * 1000) - elapsed_ms;
                if (remain_ms <= 0) {
                    break;
                }
                uint32_t wait_ms = (remain_ms > 2000) ? 2000 : (uint32_t)remain_ms;
                ble_client_event_t evt = {0};
                if (ble_client_wait_event(wait_ms, &evt)) {
                    if (evt.force_co2_requested) {
                        ESP_LOGI(TAG, "Gateway requested immediate CO2 measurement");
                        force_co2_next = true;
                        break;
                    }
                    if (evt.has_frame) {
                        if (paint_received_frame(evt.frame_hash, evt.fast_refresh) == ESP_OK) {
                            adv_pkt.current_frame_hash = s_rtc_frame_hash;
                            (void)ble_client_update_adv(&adv_pkt);
                        }
                    }
                }
            }
        } else {
            /* Battery Deep-Sleep mode: brief 5 s adv window; extend if gateway connects */
            ble_client_event_t evt = {0};
            bool got_evt = ble_client_wait_event(BATTERY_ADV_WINDOW_MS, &evt);
            if (!got_evt && ble_client_is_connected()) {
                ESP_LOGI(TAG, "Gateway connected; extending awake window for GATT transfer");
                got_evt = ble_client_wait_event(BATTERY_GATT_MAX_WAIT_MS, &evt);
            }
            if (got_evt && evt.has_frame) {
                /* Wait briefly so gateway receives STATUS_OK notify cleanly before refresh */
                vTaskDelay(pdMS_TO_TICKS(150));
                ble_client_stop();
                (void)paint_received_frame(evt.frame_hash, evt.fast_refresh);
            } else {
                ble_client_stop();
            }

            int64_t elapsed_us = esp_timer_get_time() - cycle_start_us;
            int64_t sleep_us = ((int64_t)TELEMETRY_PERIOD_SEC * 1000000LL) - elapsed_us;
            if (sleep_us < 5000000LL) {
                sleep_us = 5000000LL;
            }
            ESP_LOGI(TAG, "Entering ESP32-C3 Deep Sleep for %.1f s (~20 uA)",
                     (double)sleep_us / 1e6);
            esp_sleep_enable_timer_wakeup((uint64_t)sleep_us);
            esp_deep_sleep_start();
        }
    }
}
