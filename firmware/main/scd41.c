#include "scd41.h"

#include <string.h>

#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "board_pins.h"

static const char *TAG = "scd41";

/* Sensirion SCD41 I2C command opcodes (big-endian 16-bit) */
#define CMD_STOP_PERIODIC_MEAS   0x3F86
#define CMD_GET_SERIAL_NUMBER    0x3682
#define CMD_MEASURE_SINGLE_SHOT  0x219D
#define CMD_MEASURE_RHT_ONLY     0x2196
#define CMD_READ_MEASUREMENT     0xEC05
#define CMD_GET_DATA_READY       0xE4B8
#define CMD_POWER_DOWN           0x36E0
#define CMD_WAKE_UP              0x36F6

static i2c_master_bus_handle_t s_bus = NULL;
static i2c_master_dev_handle_t s_dev = NULL;

/* Sensirion CRC-8: polynomial 0x31 (x^8 + x^5 + x^4 + 1), init 0xFF */
static uint8_t sensirion_crc8(const uint8_t *data, size_t len)
{
    uint8_t crc = 0xFF;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; bit++) {
            if (crc & 0x80) {
                crc = (uint8_t)((crc << 1) ^ 0x31);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }
    return crc;
}

static esp_err_t scd41_send_cmd(uint16_t cmd)
{
    if (!s_dev) {
        return ESP_ERR_INVALID_STATE;
    }
    uint8_t buf[2] = { (uint8_t)(cmd >> 8), (uint8_t)(cmd & 0xFF) };
    return i2c_master_transmit(s_dev, buf, sizeof(buf), 100);
}

static esp_err_t scd41_read_words(uint16_t cmd, uint16_t *words, size_t num_words, uint32_t delay_ms)
{
    esp_err_t err = scd41_send_cmd(cmd);
    if (err != ESP_OK) {
        return err;
    }
    if (delay_ms > 0) {
        vTaskDelay(pdMS_TO_TICKS(delay_ms));
    }

    uint8_t rx[9] = {0}; /* Max 3 words = 9 bytes */
    size_t rx_len = num_words * 3;
    if (rx_len > sizeof(rx)) {
        return ESP_ERR_INVALID_ARG;
    }

    err = i2c_master_receive(s_dev, rx, rx_len, 100);
    if (err != ESP_OK) {
        return err;
    }

    for (size_t i = 0; i < num_words; i++) {
        const uint8_t *w = &rx[i * 3];
        uint8_t expected = sensirion_crc8(w, 2);
        if (expected != w[2]) {
            ESP_LOGE(TAG, "CRC mismatch on cmd 0x%04X word %u: got 0x%02X, exp 0x%02X",
                     cmd, (unsigned)i, w[2], expected);
            return ESP_ERR_INVALID_CRC;
        }
        words[i] = (uint16_t)((w[0] << 8) | w[1]);
    }
    return ESP_OK;
}

esp_err_t scd41_wake_up(void)
{
    /* Per datasheet, SCD41 does not ACK wake_up when waking from power_down — ignore NACK */
    (void)scd41_send_cmd(CMD_WAKE_UP);
    vTaskDelay(pdMS_TO_TICKS(30));
    return ESP_OK;
}

esp_err_t scd41_power_down(void)
{
    esp_err_t err = scd41_send_cmd(CMD_POWER_DOWN);
    vTaskDelay(pdMS_TO_TICKS(2));
    return err;
}

esp_err_t scd41_init(scd41_info_t *out_info)
{
    if (out_info) {
        memset(out_info, 0, sizeof(*out_info));
    }
    if (s_bus != NULL) {
        scd41_deinit();
    }

    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = PIN_I2C_SDA,
        .scl_io_num = PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &s_bus);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "i2c_new_master_bus failed: %s", esp_err_to_name(err));
        return err;
    }

    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = SCD41_I2C_ADDR,
        .scl_speed_hz = I2C_BUS_FREQ_HZ,
    };
    err = i2c_master_bus_add_device(s_bus, &dev_cfg, &s_dev);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "i2c_master_bus_add_device failed: %s", esp_err_to_name(err));
        scd41_deinit();
        return err;
    }

    /* Wake from potential power_down before probing */
    scd41_wake_up();

    err = i2c_master_probe(s_bus, SCD41_I2C_ADDR, 50);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "No SCD41 found at 0x%02X on IO%d/IO%d (%s)",
                 SCD41_I2C_ADDR, (int)PIN_I2C_SDA, (int)PIN_I2C_SCL, esp_err_to_name(err));
        scd41_deinit();
        return ESP_ERR_NOT_FOUND;
    }

    /* Stop any residual periodic measurement (safe even if already idle) */
    (void)scd41_send_cmd(CMD_STOP_PERIODIC_MEAS);
    vTaskDelay(pdMS_TO_TICKS(500));

    uint16_t sn[3] = {0};
    err = scd41_read_words(CMD_GET_SERIAL_NUMBER, sn, 3, 2);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Failed to read SCD41 serial number: %s", esp_err_to_name(err));
        scd41_deinit();
        return err;
    }

    uint64_t serial = ((uint64_t)sn[0] << 32) | ((uint64_t)sn[1] << 16) | (uint64_t)sn[2];
    ESP_LOGI(TAG, "SCD41 detected @ 0x%02X (IO%d/IO%d) | Serial: 0x%04X-%04X-%04X",
             SCD41_I2C_ADDR, (int)PIN_I2C_SDA, (int)PIN_I2C_SCL, sn[0], sn[1], sn[2]);

    if (out_info) {
        out_info->present = true;
        out_info->serial_number = serial;
    }
    return ESP_OK;
}

void scd41_deinit(void)
{
    if (s_dev) {
        i2c_master_bus_rm_device(s_dev);
        s_dev = NULL;
    }
    if (s_bus) {
        i2c_del_master_bus(s_bus);
        s_bus = NULL;
    }
}

static esp_err_t scd41_wait_data_ready(uint32_t timeout_ms)
{
    uint32_t elapsed = 0;
    while (elapsed < timeout_ms) {
        uint16_t status = 0;
        esp_err_t err = scd41_read_words(CMD_GET_DATA_READY, &status, 1, 2);
        if (err == ESP_OK && (status & 0x07FF) != 0) {
            return ESP_OK;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
        elapsed += 100;
    }
    return ESP_ERR_TIMEOUT;
}

static esp_err_t scd41_read_raw_measurement(scd41_reading_t *out, bool include_co2)
{
    uint16_t raw[3] = {0};
    esp_err_t err = scd41_read_words(CMD_READ_MEASUREMENT, raw, 3, 2);
    if (err != ESP_OK) {
        return err;
    }

    float temp_c = -45.0f + 175.0f * ((float)raw[1] / 65535.0f);
    float rh_pct = 100.0f * ((float)raw[2] / 65535.0f);
    if (rh_pct < 0.0f) rh_pct = 0.0f;
    if (rh_pct > 100.0f) rh_pct = 100.0f;

    out->co2_ppm = include_co2 ? raw[0] : 0;
    out->temperature_c = temp_c;
    out->humidity_pct = rh_pct;
    out->co2_valid = include_co2 && (raw[0] > 0);
    out->valid = true;
    return ESP_OK;
}

esp_err_t scd41_measure_single_shot(scd41_reading_t *out, bool discard_first)
{
    if (!out) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));

    int passes = discard_first ? 2 : 1;
    for (int p = 0; p < passes; p++) {
        esp_err_t err = scd41_send_cmd(CMD_MEASURE_SINGLE_SHOT);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "measure_single_shot cmd failed: %s", esp_err_to_name(err));
            return err;
        }
        /* Datasheet conversion time is ~5000 ms; sleep 4800 ms then poll data_ready */
        vTaskDelay(pdMS_TO_TICKS(4800));
        err = scd41_wait_data_ready(2000);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "measure_single_shot data_ready timeout");
            return err;
        }
        err = scd41_read_raw_measurement(out, true);
        if (err != ESP_OK) {
            return err;
        }
        if (discard_first && p == 0) {
            ESP_LOGI(TAG, "Discarded cold-start sample (CO2=%u ppm, T=%.2f C, RH=%.1f%%)",
                     (unsigned)out->co2_ppm, out->temperature_c, out->humidity_pct);
        }
    }

    ESP_LOGI(TAG, "Single-shot CO2+T+RH: CO2=%u ppm | T=%.2f C | RH=%.1f%%",
             (unsigned)out->co2_ppm, out->temperature_c, out->humidity_pct);
    return ESP_OK;
}

esp_err_t scd41_measure_single_shot_rht_only(scd41_reading_t *out)
{
    if (!out) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));

    esp_err_t err = scd41_send_cmd(CMD_MEASURE_RHT_ONLY);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "measure_rht_only cmd failed: %s", esp_err_to_name(err));
        return err;
    }
    /* Datasheet conversion time for RHT-only is 50 ms */
    vTaskDelay(pdMS_TO_TICKS(60));
    err = scd41_wait_data_ready(300);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "measure_rht_only data_ready timeout");
        return err;
    }
    err = scd41_read_raw_measurement(out, false);
    if (err != ESP_OK) {
        return err;
    }
    ESP_LOGI(TAG, "Fast RHT-only (50ms): T=%.2f C | RH=%.1f%%",
             out->temperature_c, out->humidity_pct);
    return ESP_OK;
}
