#include "ssd1683.h"
#include "board_pins.h"

#include <string.h>
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "ssd1683";

/* SSD1683 Command Set (Solomon Systech / Good Display GDEY042Z98) */
#define CMD_DRIVER_OUTPUT_CTRL   0x01
#define CMD_DEEP_SLEEP_MODE      0x10
#define CMD_DATA_ENTRY_MODE      0x11
#define CMD_SW_RESET             0x12
#define CMD_TEMP_SENSOR_CTRL     0x18
#define CMD_TEMP_SENSOR_WRITE    0x1A
#define CMD_TEMP_SENSOR_READ     0x1B
#define CMD_MASTER_ACTIVATION    0x20
#define CMD_DISP_UPDATE_CTRL1    0x21
#define CMD_DISP_UPDATE_CTRL2    0x22
#define CMD_WRITE_RAM_BW         0x24
#define CMD_WRITE_RAM_RED        0x26
#define CMD_READ_RAM             0x27
#define CMD_STATUS_BIT_READ      0x2F
#define CMD_BORDER_WAVEFORM      0x3C
#define CMD_READ_RAM_OPTION      0x41
#define CMD_SET_RAM_X_RANGE      0x44
#define CMD_SET_RAM_Y_RANGE      0x45
#define CMD_SET_RAM_X_COUNTER    0x4E
#define CMD_SET_RAM_Y_COUNTER    0x4F

#define SPI_WRITE_HZ             (4 * 1000 * 1000) /* 4 MHz: ~30 ms per 15 KB plane, rock-solid on fly wires */
#define SPI_READ_HZ              (500 * 1000)      /* 500 kHz: well below SSD1683 2.5 MHz max read clock */
#define SPI_MAX_CHUNK_BYTES      4096

static spi_device_handle_t s_spi_wr = NULL;
static spi_device_handle_t s_spi_rd = NULL;
static bool s_bus_inited = false;

static inline uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000ULL);
}

int ssd1683_get_busy_level(void)
{
    return gpio_get_level(PIN_EPD_BUSY);
}

static esp_err_t wait_busy(const char *stage, uint32_t timeout_ms, uint32_t *elapsed_out)
{
    uint32_t t0 = now_ms();
    /* Allow controller ~1 ms to assert BUSY after command trigger */
    vTaskDelay(pdMS_TO_TICKS(2));

    while (gpio_get_level(PIN_EPD_BUSY) != 0) {
        uint32_t dt = now_ms() - t0;
        if (dt >= timeout_ms) {
            if (elapsed_out) {
                *elapsed_out = dt;
            }
            ESP_LOGE(TAG, "[%s] BUSY timeout after %lu ms (pin IO%d stuck HIGH — check BUSY/RST/3V3 wiring)",
                     stage, (unsigned long)dt, (int)PIN_EPD_BUSY);
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }

    uint32_t dt = now_ms() - t0;
    if (elapsed_out) {
        *elapsed_out = dt;
    }
    ESP_LOGI(TAG, "[%s] BUSY cleared in %lu ms", stage, (unsigned long)dt);
    return ESP_OK;
}

static esp_err_t spi_tx_bytes(spi_device_handle_t dev, const uint8_t *data, size_t len)
{
    size_t offset = 0;
    while (offset < len) {
        size_t chunk = len - offset;
        if (chunk > SPI_MAX_CHUNK_BYTES) {
            chunk = SPI_MAX_CHUNK_BYTES;
        }
        spi_transaction_t t = {
            .length = chunk * 8,
            .tx_buffer = data + offset,
        };
        esp_err_t err = spi_device_polling_transmit(dev, &t);
        if (err != ESP_OK) {
            return err;
        }
        offset += chunk;
    }
    return ESP_OK;
}

static esp_err_t send_cmd(uint8_t cmd)
{
    gpio_set_level(PIN_EPD_DC, 0);
    gpio_set_level(PIN_EPD_CS, 0);
    esp_err_t err = spi_tx_bytes(s_spi_wr, &cmd, 1);
    gpio_set_level(PIN_EPD_CS, 1);
    return err;
}

static esp_err_t send_data(const uint8_t *data, size_t len)
{
    gpio_set_level(PIN_EPD_DC, 1);
    gpio_set_level(PIN_EPD_CS, 0);
    esp_err_t err = spi_tx_bytes(s_spi_wr, data, len);
    gpio_set_level(PIN_EPD_CS, 1);
    return err;
}

static esp_err_t send_cmd_data(uint8_t cmd, const uint8_t *data, size_t len)
{
    esp_err_t err = send_cmd(cmd);
    if (err != ESP_OK) {
        return err;
    }
    if (data && len > 0) {
        err = send_data(data, len);
    }
    return err;
}

static esp_err_t send_cmd_u8(uint8_t cmd, uint8_t val)
{
    return send_cmd_data(cmd, &val, 1);
}

/**
 * 3-wire bidirectional SPI register read on SDA (GPIO 6):
 *   1. CS=0, DC=0 -> TX 1-byte command on MOSI
 *   2. DC=1       -> RX len bytes on MOSI (tri-stated via SPI_DEVICE_3WIRE)
 *   3. CS=1
 */
static esp_err_t read_reg(uint8_t cmd, uint8_t *rx_buf, size_t len)
{
    if (!rx_buf || len == 0 || len > 64) {
        return ESP_ERR_INVALID_ARG;
    }

    spi_device_acquire_bus(s_spi_rd, portMAX_DELAY);

    gpio_set_level(PIN_EPD_CS, 0);
    gpio_set_level(PIN_EPD_DC, 0);

    spi_transaction_t tx = {
        .length = 8,
        .rxlength = 0,
        .tx_buffer = &cmd,
    };
    esp_err_t err = spi_device_polling_transmit(s_spi_rd, &tx);

    if (err == ESP_OK) {
        gpio_set_level(PIN_EPD_DC, 1);
        spi_transaction_t rx = {
            .length = 0,
            .rxlength = len * 8,
            .rx_buffer = rx_buf,
        };
        err = spi_device_polling_transmit(s_spi_rd, &rx);
    }

    gpio_set_level(PIN_EPD_CS, 1);
    spi_device_release_bus(s_spi_rd);
    return err;
}

static esp_err_t set_ram_window(uint16_t x_byte_start, uint16_t x_byte_end,
                                uint16_t y_start, uint16_t y_end)
{
    uint8_t x_range[2] = {
        (uint8_t)(x_byte_start & 0xFF),
        (uint8_t)(x_byte_end & 0xFF),
    };
    uint8_t y_range[4] = {
        (uint8_t)(y_start & 0xFF),
        (uint8_t)((y_start >> 8) & 0xFF),
        (uint8_t)(y_end & 0xFF),
        (uint8_t)((y_end >> 8) & 0xFF),
    };

    esp_err_t err = send_cmd_u8(CMD_DATA_ENTRY_MODE, 0x03); /* X inc, Y inc */
    if (err == ESP_OK) err = send_cmd_data(CMD_SET_RAM_X_RANGE, x_range, sizeof(x_range));
    if (err == ESP_OK) err = send_cmd_data(CMD_SET_RAM_Y_RANGE, y_range, sizeof(y_range));
    return err;
}

static esp_err_t set_ram_cursor(uint8_t x_byte, uint16_t y)
{
    uint8_t y_cnt[2] = {
        (uint8_t)(y & 0xFF),
        (uint8_t)((y >> 8) & 0xFF),
    };
    esp_err_t err = send_cmd_u8(CMD_SET_RAM_X_COUNTER, x_byte);
    if (err == ESP_OK) err = send_cmd_data(CMD_SET_RAM_Y_COUNTER, y_cnt, sizeof(y_cnt));
    return err;
}

static esp_err_t hw_bus_init_once(void)
{
    if (s_bus_inited) {
        return ESP_OK;
    }

    /* Configure control GPIOs: CS, DC, RST as output; BUSY as input */
    gpio_config_t out_cfg = {
        .pin_bit_mask = (1ULL << PIN_EPD_CS) | (1ULL << PIN_EPD_DC) | (1ULL << PIN_EPD_RST),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    esp_err_t err = gpio_config(&out_cfg);
    if (err != ESP_OK) return err;

    gpio_set_level(PIN_EPD_CS, 1);
    gpio_set_level(PIN_EPD_DC, 1);
    gpio_set_level(PIN_EPD_RST, 1);

    gpio_config_t in_cfg = {
        .pin_bit_mask = (1ULL << PIN_EPD_BUSY),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    err = gpio_config(&in_cfg);
    if (err != ESP_OK) return err;

    spi_bus_config_t bus_cfg = {
        .mosi_io_num = PIN_EPD_MOSI,
        .miso_io_num = -1,
        .sclk_io_num = PIN_EPD_SCK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = SPI_MAX_CHUNK_BYTES,
    };
    err = spi_bus_initialize(EPD_SPI_HOST, &bus_cfg, SPI_DMA_CH_AUTO);
    if (err != ESP_OK) return err;

    spi_device_interface_config_t wr_cfg = {
        .clock_speed_hz = SPI_WRITE_HZ,
        .mode = 0,
        .spics_io_num = -1, /* Manual CS */
        .queue_size = 1,
        .flags = SPI_DEVICE_HALFDUPLEX,
    };
    err = spi_bus_add_device(EPD_SPI_HOST, &wr_cfg, &s_spi_wr);
    if (err != ESP_OK) return err;

    spi_device_interface_config_t rd_cfg = {
        .clock_speed_hz = SPI_READ_HZ,
        .mode = 0,
        .spics_io_num = -1, /* Manual CS */
        .queue_size = 1,
        .flags = SPI_DEVICE_HALFDUPLEX | SPI_DEVICE_3WIRE | SPI_DEVICE_NO_DUMMY,
    };
    err = spi_bus_add_device(EPD_SPI_HOST, &rd_cfg, &s_spi_rd);
    if (err != ESP_OK) return err;

    s_bus_inited = true;
    ESP_LOGI(TAG, "SPI2 initialized (SCK=IO%d MOSI/SIO=IO%d CS=IO%d DC=IO%d RST=IO%d BUSY=IO%d)",
             (int)PIN_EPD_SCK, (int)PIN_EPD_MOSI, (int)PIN_EPD_CS,
             (int)PIN_EPD_DC, (int)PIN_EPD_RST, (int)PIN_EPD_BUSY);
    return ESP_OK;
}

static void hw_reset(void)
{
    gpio_set_level(PIN_EPD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(PIN_EPD_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(PIN_EPD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(10));
}

esp_err_t ssd1683_init(uint32_t *swreset_busy_ms)
{
    esp_err_t err = hw_bus_init_once();
    if (err != ESP_OK) {
        return err;
    }

    ESP_LOGI(TAG, "Hardware reset (BUSY before reset = %d)", ssd1683_get_busy_level());
    hw_reset();

    err = wait_busy("HW_RESET", 2000, NULL);
    if (err != ESP_OK) return err;

    /* Software reset (0x12) */
    err = send_cmd(CMD_SW_RESET);
    if (err != ESP_OK) return err;
    err = wait_busy("SWRESET", 2000, swreset_busy_ms);
    if (err != ESP_OK) return err;

    /* Driver output control (0x01): MUX = 299 (0x012B), GD=0, SM=0, TB=0 */
    uint8_t drv_out[3] = {
        (uint8_t)((SSD1683_HEIGHT - 1) & 0xFF),
        (uint8_t)(((SSD1683_HEIGHT - 1) >> 8) & 0xFF),
        0x00,
    };
    err = send_cmd_data(CMD_DRIVER_OUTPUT_CTRL, drv_out, sizeof(drv_out));
    if (err != ESP_OK) return err;

    /* Border waveform control (0x3C): follow LUT1 (standard GDEY042Z98 = 0x05) */
    err = send_cmd_u8(CMD_BORDER_WAVEFORM, 0x05);
    if (err != ESP_OK) return err;

    /* Display update control 1 (0x21): normal RAM content, no inversion */
    uint8_t upd1[2] = { 0x00, 0x00 };
    err = send_cmd_data(CMD_DISP_UPDATE_CTRL1, upd1, sizeof(upd1));
    if (err != ESP_OK) return err;

    /* Temperature sensor control (0x18): use built-in internal sensor */
    err = send_cmd_u8(CMD_TEMP_SENSOR_CTRL, 0x80);
    if (err != ESP_OK) return err;

    /* Full 400x300 RAM window */
    err = set_ram_window(0, SSD1683_ROW_BYTES - 1, 0, SSD1683_HEIGHT - 1);
    if (err != ESP_OK) return err;
    err = set_ram_cursor(0, 0);
    if (err != ESP_OK) return err;

    ESP_LOGI(TAG, "SSD1683 (GDEY042Z98 400x300 BWR) initialized");
    return ESP_OK;
}

esp_err_t ssd1683_probe_chip(ssd1683_chip_info_t *info)
{
    if (!info) return ESP_ERR_INVALID_ARG;
    memset(info, 0, sizeof(*info));

    /* Enable clock + load temperature value + load OTP LUT + disable clock (0xB1) */
    esp_err_t err = send_cmd_u8(CMD_TEMP_SENSOR_CTRL, 0x80);
    if (err != ESP_OK) return err;
    err = send_cmd_u8(CMD_DISP_UPDATE_CTRL2, 0xB1);
    if (err != ESP_OK) return err;
    err = send_cmd(CMD_MASTER_ACTIVATION);
    if (err != ESP_OK) return err;

    err = wait_busy("TEMP_LOAD", 2000, &info->temp_load_ms);
    info->temp_load_ok = (err == ESP_OK);
    if (err != ESP_OK) {
        return err;
    }

    /* Read Status Register (0x2F, 1 byte) */
    err = read_reg(CMD_STATUS_BIT_READ, &info->status_reg_2f, 1);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "0x2F status read failed: %s", esp_err_to_name(err));
    }

    /* Read Internal Temperature Register (0x1B, 2 bytes: signed 12-bit left-aligned, 0.0625 C/LSB) */
    err = read_reg(CMD_TEMP_SENSOR_READ, info->temp_raw, 2);
    if (err == ESP_OK) {
        uint16_t raw16 = ((uint16_t)info->temp_raw[0] << 8) | info->temp_raw[1];
        /* Exclude floating bus values (0x0000 or 0xFFFF) */
        if (raw16 != 0x0000 && raw16 != 0xFFFF) {
            int16_t raw12 = ((int16_t)raw16) >> 4;
            float tc = (float)raw12 * 0.0625f;
            if (tc > -40.0f && tc < 85.0f) {
                info->temp_valid = true;
                info->temp_celsius = tc;
            }
        }
    }

    ESP_LOGI(TAG, "Probe: Status(0x2F)=0x%02X | Temp(0x1B)=[0x%02X 0x%02X] -> %s (%.2f C)",
             info->status_reg_2f, info->temp_raw[0], info->temp_raw[1],
             info->temp_valid ? "VALID" : "UNAVAILABLE/FLOATING",
             info->temp_celsius);
    return ESP_OK;
}

esp_err_t ssd1683_write_frame(const uint8_t *bw, const uint8_t *red)
{
    if (!bw || !red) return ESP_ERR_INVALID_ARG;

    uint32_t t0 = now_ms();

    /* Ensure full window */
    esp_err_t err = set_ram_window(0, SSD1683_ROW_BYTES - 1, 0, SSD1683_HEIGHT - 1);
    if (err != ESP_OK) return err;

    /* Plane 1: BW RAM (0x24) — 1=White, 0=Black */
    err = set_ram_cursor(0, 0);
    if (err != ESP_OK) return err;
    err = send_cmd_data(CMD_WRITE_RAM_BW, bw, SSD1683_PLANE_BYTES);
    if (err != ESP_OK) return err;

    /* Plane 2: RED RAM (0x26) — 1=Red, 0=Not Red */
    err = set_ram_cursor(0, 0);
    if (err != ESP_OK) return err;
    err = send_cmd_data(CMD_WRITE_RAM_RED, red, SSD1683_PLANE_BYTES);
    if (err != ESP_OK) return err;

    ESP_LOGI(TAG, "Wrote 30,000 bytes (15KB BW + 15KB RED) in %lu ms",
             (unsigned long)(now_ms() - t0));
    return ESP_OK;
}

static esp_err_t verify_plane_samples(uint8_t ram_opt, const uint8_t *expected,
                                      size_t *checked_out, size_t *matched_out,
                                      uint8_t sample_exp[8], uint8_t sample_got[8])
{
    /* Sample 4 distinct rows across the display: header, mid-top, mid-bottom, footer */
    static const struct {
        uint8_t  x_byte;
        uint16_t y;
    } probes[] = {
        {  0,   4 },  /* Top header bar (black + red stripe) */
        { 35,  14 },  /* Top-right red pill area */
        {  4,  84 },  /* Big temperature digits */
        { 26, 100 },  /* Red urgent Todo text */
    };

    const size_t kChunk = 8;
    uint8_t rx_buf[1 + 8]; /* 1 dummy byte + 8 data bytes per SSD1683 Read RAM spec */

    esp_err_t err = send_cmd_u8(CMD_READ_RAM_OPTION, ram_opt);
    if (err != ESP_OK) return err;

    size_t checked = 0;
    size_t matched = 0;

    for (size_t p = 0; p < sizeof(probes) / sizeof(probes[0]); p++) {
        err = set_ram_cursor(probes[p].x_byte, probes[p].y);
        if (err != ESP_OK) return err;

        memset(rx_buf, 0, sizeof(rx_buf));
        err = read_reg(CMD_READ_RAM, rx_buf, sizeof(rx_buf));
        if (err != ESP_OK) return err;

        size_t base_idx = (size_t)probes[p].y * SSD1683_ROW_BYTES + probes[p].x_byte;
        for (size_t i = 0; i < kChunk; i++) {
            uint8_t exp_b = expected[base_idx + i];
            uint8_t got_b = rx_buf[1 + i]; /* Skip dummy byte at index 0 */
            if (p == 0) {
                sample_exp[i] = exp_b;
                sample_got[i] = got_b;
            }
            checked++;
            if (exp_b == got_b) {
                matched++;
            }
        }
    }

    *checked_out = checked;
    *matched_out = matched;
    return ESP_OK;
}

esp_err_t ssd1683_verify_ram(const uint8_t *bw, const uint8_t *red, ssd1683_ram_verify_t *result)
{
    if (!bw || !red || !result) return ESP_ERR_INVALID_ARG;
    memset(result, 0, sizeof(*result));

    /* Verify BW RAM (0x41 = 0x00) */
    esp_err_t err = verify_plane_samples(0x00, bw,
                                         &result->bw_checked, &result->bw_matched,
                                         result->bw_sample_exp, result->bw_sample_got);
    if (err != ESP_OK) return err;

    /* Verify RED RAM (0x41 = 0x01) */
    err = verify_plane_samples(0x01, red,
                               &result->red_checked, &result->red_matched,
                               result->red_sample_exp, result->red_sample_got);
    if (err != ESP_OK) return err;

    result->all_passed = (result->bw_checked > 0 &&
                          result->bw_matched == result->bw_checked &&
                          result->red_checked > 0 &&
                          result->red_matched == result->red_checked);

    ESP_LOGI(TAG, "RAM Readback Verify: BW %u/%u | RED %u/%u -> %s",
             (unsigned)result->bw_matched, (unsigned)result->bw_checked,
             (unsigned)result->red_matched, (unsigned)result->red_checked,
             result->all_passed ? "PASS (EXACT MATCH)" : "MISMATCH");
    ESP_LOGI(TAG, "  BW[row4]  exp=%02X %02X %02X %02X | got=%02X %02X %02X %02X",
             result->bw_sample_exp[0], result->bw_sample_exp[1], result->bw_sample_exp[2], result->bw_sample_exp[3],
             result->bw_sample_got[0], result->bw_sample_got[1], result->bw_sample_got[2], result->bw_sample_got[3]);
    ESP_LOGI(TAG, "  RED[row4] exp=%02X %02X %02X %02X | got=%02X %02X %02X %02X",
             result->red_sample_exp[0], result->red_sample_exp[1], result->red_sample_exp[2], result->red_sample_exp[3],
             result->red_sample_got[0], result->red_sample_got[1], result->red_sample_got[2], result->red_sample_got[3]);
    return ESP_OK;
}

esp_err_t ssd1683_refresh_full(bool fast_mode, uint32_t *busy_ms)
{
    esp_err_t err;
    if (fast_mode) {
        /* Fast OTP mode (~10.8s): write fixed temp 90C -> load LUT -> display */
        uint8_t fast_temp[2] = { 0x5A, 0x00 };
        err = send_cmd_data(CMD_TEMP_SENSOR_WRITE, fast_temp, sizeof(fast_temp));
        if (err != ESP_OK) return err;
        err = send_cmd_u8(CMD_DISP_UPDATE_CTRL2, 0x91);
        if (err != ESP_OK) return err;
        err = send_cmd(CMD_MASTER_ACTIVATION);
        if (err != ESP_OK) return err;
        err = wait_busy("FAST_LUT", 2000, NULL);
        if (err != ESP_OK) return err;

        ESP_LOGI(TAG, "Starting FAST 3-color display refresh (expect ~10-12 s)...");
        err = send_cmd_u8(CMD_DISP_UPDATE_CTRL2, 0xC7);
        if (err != ESP_OK) return err;
        err = send_cmd(CMD_MASTER_ACTIVATION);
        if (err != ESP_OK) return err;
        return wait_busy("REFRESH_FAST", 30000, busy_ms);
    }

    /* Standard OTP temperature-compensated full refresh (0xF7, ~14-16s) */
    ESP_LOGI(TAG, "Starting STANDARD 3-color display refresh (expect ~14-17 s)...");
    err = send_cmd_u8(CMD_DISP_UPDATE_CTRL2, 0xF7);
    if (err != ESP_OK) return err;
    err = send_cmd(CMD_MASTER_ACTIVATION);
    if (err != ESP_OK) return err;
    return wait_busy("REFRESH_FULL", 35000, busy_ms);
}

esp_err_t ssd1683_deep_sleep(void)
{
    esp_err_t err = send_cmd_u8(CMD_DEEP_SLEEP_MODE, 0x11);
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "SSD1683 entered Deep Sleep Mode 2 (0x10=0x11)");
    }
    return err;
}
