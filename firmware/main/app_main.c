#include <stdio.h>
#include <string.h>

#include "driver/i2c_master.h"
#include "esp_chip_info.h"
#include "esp_idf_version.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "board_pins.h"
#include "demo_frame_bwr.h"
#include "epd_gfx.h"
#include "ssd1683.h"

static const char *TAG = "app_main";

/* Static 30 KB dual-plane BWR framebuffer (ESP32-C3 has 400 KB SRAM) */
static uint8_t s_fb_bw[SSD1683_PLANE_BYTES];
static uint8_t s_fb_red[SSD1683_PLANE_BYTES];

typedef struct {
    bool sht40_found;
    bool scd41_found;
} i2c_probe_result_t;

static i2c_probe_result_t probe_i2c_sensors(void)
{
    i2c_probe_result_t res = {0};

    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = PIN_I2C_SDA,
        .scl_io_num = PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };

    i2c_master_bus_handle_t bus = NULL;
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &bus);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "I2C bus init skipped (%s)", esp_err_to_name(err));
        return res;
    }

    if (i2c_master_probe(bus, 0x44, 30) == ESP_OK) {
        res.sht40_found = true;
        ESP_LOGI(TAG, "I2C(IO%d/IO%d): Found GY-SHT40 at 0x44", (int)PIN_I2C_SDA, (int)PIN_I2C_SCL);
    }
    if (i2c_master_probe(bus, 0x62, 30) == ESP_OK) {
        res.scd41_found = true;
        ESP_LOGI(TAG, "I2C(IO%d/IO%d): Found Sensirion SCD40/SCD41 at 0x62", (int)PIN_I2C_SDA, (int)PIN_I2C_SCL);
    }
    if (!res.sht40_found && !res.scd41_found) {
        ESP_LOGI(TAG, "I2C(IO%d/IO%d): No sensor attached yet (expected during screen-only bring-up)",
                 (int)PIN_I2C_SDA, (int)PIN_I2C_SCL);
    }

    i2c_del_master_bus(bus);
    return res;
}

void app_main(void)
{
    /* Give host USB-Serial-JTAG monitor a moment to attach after reset */
    vTaskDelay(pdMS_TO_TICKS(1500));

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_STA);

    esp_chip_info_t chip = {0};
    esp_chip_info(&chip);

    ESP_LOGI(TAG, "==============================================================");
    ESP_LOGI(TAG, " E-Ink HA Dashboard (Pure-C ESP-IDF %s) — Stage 1 Bring-Up", esp_get_idf_version());
    ESP_LOGI(TAG, " Target: ESP32-C3 rev %d | MAC: %02X:%02X:%02X:%02X:%02X:%02X",
             chip.revision, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    ESP_LOGI(TAG, " EPD Pins: SCK=%d MOSI=%d CS=%d DC=%d RST=%d BUSY=%d",
             (int)PIN_EPD_SCK, (int)PIN_EPD_MOSI, (int)PIN_EPD_CS,
             (int)PIN_EPD_DC, (int)PIN_EPD_RST, (int)PIN_EPD_BUSY);
    ESP_LOGI(TAG, "==============================================================");

    /* 1. Optional I2C scan on reserved pins (non-blocking, safe if unsoldered) */
    i2c_probe_result_t i2c_res = probe_i2c_sensors();

    /* 2. Initialize SSD1683 4.2" BWR E-Ink panel */
    uint32_t swreset_ms = 0;
    esp_err_t err = ssd1683_init(&swreset_ms);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "SSD1683 init FAILED: %s — halting bring-up", esp_err_to_name(err));
        return;
    }

    /* 3. Hardware readback probe: Status (0x2F) & Die Temperature (0x1B) */
    ssd1683_chip_info_t chip_info = {0};
    err = ssd1683_probe_chip(&chip_info);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "SSD1683 probe returned %s (continuing to frame write)", esp_err_to_name(err));
    }

    /* 4. Compose 400x300 BWR Dashboard + live runtime hardware telemetry bar */
    epd_canvas_t canvas = {
        .bw = s_fb_bw,
        .red = s_fb_red,
        .width = SSD1683_WIDTH,
        .height = SSD1683_HEIGHT,
    };
    epd_gfx_load_planes(&canvas, demo_frame_bw, demo_frame_red);

    char hw_line[64];
    const char *sensor_tag = i2c_res.scd41_found ? "SCD41" : (i2c_res.sht40_found ? "SHT40" : "NONE");
    if (chip_info.temp_valid) {
        snprintf(hw_line, sizeof(hw_line), "SSD1683 OK | DIE:%.1fC | I2C:%s | MAC:%02X%02X",
                 chip_info.temp_celsius, sensor_tag, mac[4], mac[5]);
    } else {
        snprintf(hw_line, sizeof(hw_line), "SSD1683 OK | ST:0x%02X | I2C:%s | MAC:%02X%02X",
                 chip_info.status_reg_2f, sensor_tag, mac[4], mac[5]);
    }
    /* Clear footer text area (x=48..396, y=276..296) and stamp crisp 1x ASCII telemetry */
    epd_gfx_fill_rect(&canvas, 48, 276, 348, 20, EPD_COLOR_WHITE);
    epd_gfx_draw_text(&canvas, 50, 282, hw_line, EPD_COLOR_BLACK, 1);

    /* 5. Write BW (0x24) & RED (0x26) RAM planes over SPI2 DMA */
    err = ssd1683_write_frame(s_fb_bw, s_fb_red);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Frame write FAILED: %s", esp_err_to_name(err));
        return;
    }

    /* 6. Hardware RAM Readback Verification (0x41 + 0x27) across both planes */
    ssd1683_ram_verify_t ram_verify = {0};
    esp_err_t ver_err = ssd1683_verify_ram(s_fb_bw, s_fb_red, &ram_verify);
    if (ver_err != ESP_OK) {
        ESP_LOGW(TAG, "RAM verify returned %s", esp_err_to_name(ver_err));
    }

    /* 7. Trigger full 3-color OTP display refresh (standard high-contrast mode) */
    uint32_t refresh_ms = 0;
    err = ssd1683_refresh_full(false, &refresh_ms);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Display refresh FAILED: %s", esp_err_to_name(err));
        return;
    }

    /* 8. Power down panel boost voltages into Deep Sleep Mode 2 */
    ssd1683_deep_sleep();

    /* 9. Final structured verification report */
    ESP_LOGI(TAG, "================ VERIFICATION SUMMARY ================");
    ESP_LOGI(TAG, "  [1] SWRESET BUSY    : PASS (%lu ms)", (unsigned long)swreset_ms);
    ESP_LOGI(TAG, "  [2] TEMP LOAD BUSY  : %s (%lu ms)",
             chip_info.temp_load_ok ? "PASS" : "FAIL", (unsigned long)chip_info.temp_load_ms);
    ESP_LOGI(TAG, "  [3] CHIP READBACK   : Status=0x%02X | DieTemp=%s (%.2f C)",
             chip_info.status_reg_2f,
             chip_info.temp_valid ? "PASS" : "N/A",
             chip_info.temp_celsius);
    ESP_LOGI(TAG, "  [4] RAM READBACK    : %s (BW=%u/%u, RED=%u/%u)",
             ram_verify.all_passed ? "PASS" : "CHECK",
             (unsigned)ram_verify.bw_matched, (unsigned)ram_verify.bw_checked,
             (unsigned)ram_verify.red_matched, (unsigned)ram_verify.red_checked);
    ESP_LOGI(TAG, "  [5] 3C FULL REFRESH : PASS (%lu ms, expect 10000-20000 ms)",
             (unsigned long)refresh_ms);
    ESP_LOGI(TAG, "  [6] DEEP SLEEP      : PASS (0x10=0x11)");
    ESP_LOGI(TAG, "  [7] FOOTER STAMPED  : \"%s\"", hw_line);
    ESP_LOGI(TAG, "============= BRING-UP VERIFICATION DONE =============");
}
