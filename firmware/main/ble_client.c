#include "ble_client.h"

#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_mac.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "host/ble_att.h"
#include "host/ble_gap.h"
#include "host/ble_gatt.h"
#include "host/ble_hs.h"
#include "host/ble_uuid.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

static const char *TAG = "ble_client";

/*
 * 128-bit UUIDs (stored little-endian in BLE_UUID128_INIT):
 *   Service:  e14b0001-5a3c-4f9d-8b1e-2c7d9a0e4200
 *   Control:  e14b0002-5a3c-4f9d-8b1e-2c7d9a0e4200  (Write + Notify)
 *   Data:     e14b0003-5a3c-4f9d-8b1e-2c7d9a0e4200  (Write + Write No Rsp)
 *   Status:   e14b0004-5a3c-4f9d-8b1e-2c7d9a0e4200  (Read)
 */
static const ble_uuid128_t UUID_SVC_EINK = BLE_UUID128_INIT(
    0x00, 0x42, 0x0e, 0x9a, 0x7d, 0x2c, 0x1e, 0x8b,
    0x9d, 0x4f, 0x3c, 0x5a, 0x01, 0x00, 0x4b, 0xe1
);
static const ble_uuid128_t UUID_CHR_CTRL = BLE_UUID128_INIT(
    0x00, 0x42, 0x0e, 0x9a, 0x7d, 0x2c, 0x1e, 0x8b,
    0x9d, 0x4f, 0x3c, 0x5a, 0x02, 0x00, 0x4b, 0xe1
);
static const ble_uuid128_t UUID_CHR_DATA = BLE_UUID128_INIT(
    0x00, 0x42, 0x0e, 0x9a, 0x7d, 0x2c, 0x1e, 0x8b,
    0x9d, 0x4f, 0x3c, 0x5a, 0x03, 0x00, 0x4b, 0xe1
);
static const ble_uuid128_t UUID_CHR_STATUS = BLE_UUID128_INIT(
    0x00, 0x42, 0x0e, 0x9a, 0x7d, 0x2c, 0x1e, 0x8b,
    0x9d, 0x4f, 0x3c, 0x5a, 0x04, 0x00, 0x4b, 0xe1
);

/* Static 32 KB packet receive buffer (handles full uncompressed or zlib EINK v1 packet) */
static uint8_t s_rx_buf[EINK_MAX_PACKET_BYTES + 64] __attribute__((aligned(4)));
static uint32_t s_rx_expected_len = 0;
static uint32_t s_rx_expected_hash = 0;
static uint32_t s_rx_offset = 0;
static bool s_rx_active = false;

static uint8_t *s_shared_fb = NULL;
static size_t s_shared_fb_size = 0;

static char s_dev_name[20] = "EINK-0000";
static uint8_t s_own_addr_type = BLE_OWN_ADDR_PUBLIC;
static uint16_t s_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t s_ctrl_val_handle = 0;
static bool s_ctrl_notify_enabled = false;
static bool s_stack_synced = false;
static bool s_adv_desired = false;

static eink_ble_adv_telemetry_t s_adv_telemetry;
static SemaphoreHandle_t s_sync_sem = NULL;
static SemaphoreHandle_t s_evt_sem = NULL;
static portMUX_TYPE s_evt_mux = portMUX_INITIALIZER_UNLOCKED;
static ble_client_event_t s_pending_evt;

static int ble_gap_event_cb(struct ble_gap_event *event, void *arg);
static void start_advertising_internal(void);

static void send_ctrl_notify(const uint8_t *data, size_t len)
{
    if (s_conn_handle == BLE_HS_CONN_HANDLE_NONE || !s_ctrl_notify_enabled) {
        return;
    }
    struct os_mbuf *om = ble_hs_mbuf_from_flat(data, len);
    if (!om) {
        return;
    }
    int rc = ble_gatts_notify_custom(s_conn_handle, s_ctrl_val_handle, om);
    if (rc != 0) {
        ESP_LOGW(TAG, "Notify failed: rc=%d", rc);
    }
}

static void send_ctrl_error(uint8_t err_code)
{
    uint8_t rsp[2] = { EINK_CTRL_RSP_ERR, err_code };
    send_ctrl_notify(rsp, sizeof(rsp));
}

static int gatt_chr_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                              struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)conn_handle;
    (void)attr_handle;
    const uintptr_t chr_id = (uintptr_t)arg;

    if (chr_id == 3) {
        /* CHAR_STATUS: Read 16-byte telemetry struct */
        if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
            int rc = os_mbuf_append(ctxt->om, &s_adv_telemetry, sizeof(s_adv_telemetry));
            return rc == 0 ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
        }
        return BLE_ATT_ERR_UNLIKELY;
    }

    if (chr_id == 2) {
        /* CHAR_DATA: Receive compressed EINK v1 frame chunks */
        if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR) {
            return BLE_ATT_ERR_UNLIKELY;
        }
        if (!s_rx_active) {
            return BLE_ATT_ERR_WRITE_NOT_PERMITTED;
        }
        uint16_t chunk_len = OS_MBUF_PKTLEN(ctxt->om);
        if (s_rx_offset + chunk_len > sizeof(s_rx_buf) ||
            s_rx_offset + chunk_len > s_rx_expected_len) {
            ESP_LOGE(TAG, "RX overflow: off=%lu + %u > exp=%lu",
                     (unsigned long)s_rx_offset, (unsigned)chunk_len,
                     (unsigned long)s_rx_expected_len);
            s_rx_active = false;
            send_ctrl_error(EINK_ERR_TOO_LARGE);
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }
        uint16_t copied = 0;
        int rc = ble_hs_mbuf_to_flat(ctxt->om, s_rx_buf + s_rx_offset, chunk_len, &copied);
        if (rc != 0) {
            return BLE_ATT_ERR_UNLIKELY;
        }
        s_rx_offset += copied;
        return 0;
    }

    if (chr_id == 1) {
        /* CHAR_CONTROL: BEGIN / COMMIT / ABORT / MEASURE_CO2 */
        if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR) {
            return BLE_ATT_ERR_UNLIKELY;
        }
        uint8_t cmd_buf[16] = {0};
        uint16_t cmd_len = 0;
        if (ble_hs_mbuf_to_flat(ctxt->om, cmd_buf, sizeof(cmd_buf), &cmd_len) != 0 || cmd_len < 1) {
            send_ctrl_error(EINK_ERR_BAD_CMD);
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }

        uint8_t opcode = cmd_buf[0];
        if (opcode == EINK_CTRL_CMD_BEGIN) {
            if (cmd_len < 9) {
                send_ctrl_error(EINK_ERR_BAD_CMD);
                return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
            }
            uint32_t total_len = 0;
            uint32_t exp_hash = 0;
            memcpy(&total_len, &cmd_buf[1], 4);
            memcpy(&exp_hash, &cmd_buf[5], 4);
            if (total_len < EINK_HEADER_BYTES || total_len > sizeof(s_rx_buf)) {
                ESP_LOGE(TAG, "BEGIN invalid length: %lu", (unsigned long)total_len);
                send_ctrl_error(EINK_ERR_TOO_LARGE);
                return 0;
            }
            s_rx_expected_len = total_len;
            s_rx_expected_hash = exp_hash;
            s_rx_offset = 0;
            s_rx_active = true;
            ESP_LOGI(TAG, "GATT RX BEGIN: len=%lu exp_hash=%08lx",
                     (unsigned long)total_len, (unsigned long)exp_hash);
            uint8_t rsp[2] = { EINK_CTRL_RSP_READY, 0x00 };
            send_ctrl_notify(rsp, sizeof(rsp));
            return 0;
        }

        if (opcode == EINK_CTRL_CMD_COMMIT) {
            if (!s_rx_active) {
                send_ctrl_error(EINK_ERR_BAD_CMD);
                return 0;
            }
            s_rx_active = false;
            if (s_rx_offset != s_rx_expected_len) {
                ESP_LOGE(TAG, "COMMIT short RX: got %lu / exp %lu",
                         (unsigned long)s_rx_offset, (unsigned long)s_rx_expected_len);
                send_ctrl_error(EINK_ERR_LEN_MISMATCH);
                return 0;
            }
            eink_decode_result_t res = {0};
            esp_err_t err = eink_proto_decode(s_rx_buf, s_rx_offset, s_shared_fb, s_shared_fb_size, &res);
            if (err != ESP_OK) {
                send_ctrl_error(res.err_code ? res.err_code : EINK_ERR_DECOMPRESS);
                return 0;
            }
            if (s_rx_expected_hash != 0 && res.frame_hash != s_rx_expected_hash) {
                ESP_LOGE(TAG, "COMMIT hash mismatch: decoded=%08lx vs BEGIN=%08lx",
                         (unsigned long)res.frame_hash, (unsigned long)s_rx_expected_hash);
                send_ctrl_error(EINK_ERR_FRAME_CRC);
                return 0;
            }

            /* Notify gateway immediately before E-Ink refresh begins (~20s) */
            uint8_t rsp[5] = { EINK_CTRL_RSP_OK, 0, 0, 0, 0 };
            memcpy(&rsp[1], &res.frame_hash, 4);
            send_ctrl_notify(rsp, sizeof(rsp));

            portENTER_CRITICAL(&s_evt_mux);
            s_pending_evt.has_frame = true;
            s_pending_evt.frame_hash = res.frame_hash;
            s_pending_evt.fast_refresh = res.fast_refresh;
            portEXIT_CRITICAL(&s_evt_mux);
            xSemaphoreGive(s_evt_sem);
            return 0;
        }

        if (opcode == EINK_CTRL_CMD_ABORT) {
            s_rx_active = false;
            s_rx_offset = 0;
            ESP_LOGW(TAG, "GATT RX aborted by gateway");
            return 0;
        }

        if (opcode == EINK_CTRL_CMD_MEASURE_CO2) {
            portENTER_CRITICAL(&s_evt_mux);
            s_pending_evt.force_co2_requested = true;
            portEXIT_CRITICAL(&s_evt_mux);
            xSemaphoreGive(s_evt_sem);
            uint8_t rsp[2] = { EINK_CTRL_RSP_CO2_QUEUED, 0x00 };
            send_ctrl_notify(rsp, sizeof(rsp));
            return 0;
        }

        send_ctrl_error(EINK_ERR_BAD_CMD);
        return 0;
    }

    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_svc_def s_gatt_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &UUID_SVC_EINK.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &UUID_CHR_CTRL.u,
                .access_cb = gatt_chr_access_cb,
                .arg = (void *)1,
                .val_handle = &s_ctrl_val_handle,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_NOTIFY,
            },
            {
                .uuid = &UUID_CHR_DATA.u,
                .access_cb = gatt_chr_access_cb,
                .arg = (void *)2,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP,
            },
            {
                .uuid = &UUID_CHR_STATUS.u,
                .access_cb = gatt_chr_access_cb,
                .arg = (void *)3,
                .flags = BLE_GATT_CHR_F_READ,
            },
            { 0 },
        },
    },
    { 0 },
};

static void configure_adv_payload(void)
{
    /* Primary AD (27 bytes <= 31B): Flags (3) + 16-bit UUID 0xE140 (4) + Mfg Data (20) */
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;

    static const ble_uuid16_t svc16 = BLE_UUID16_INIT(EINK_BLE_ADV_SVC_UUID16);
    fields.uuids16 = &svc16;
    fields.num_uuids16 = 1;
    fields.uuids16_is_complete = 1;

    uint8_t mfg[2 + sizeof(eink_ble_adv_telemetry_t)];
    mfg[0] = (uint8_t)(EINK_BLE_COMPANY_ID & 0xFF);
    mfg[1] = (uint8_t)((EINK_BLE_COMPANY_ID >> 8) & 0xFF);
    memcpy(&mfg[2], &s_adv_telemetry, sizeof(s_adv_telemetry));
    fields.mfg_data = mfg;
    fields.mfg_data_len = sizeof(mfg);

    int rc = ble_gap_adv_set_fields(&fields);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gap_adv_set_fields failed: rc=%d", rc);
    }

    /* Scan Response: Complete Local Name ("EINK-938C") */
    struct ble_hs_adv_fields rsp_fields;
    memset(&rsp_fields, 0, sizeof(rsp_fields));
    rsp_fields.name = (uint8_t *)s_dev_name;
    rsp_fields.name_len = (uint8_t)strlen(s_dev_name);
    rsp_fields.name_is_complete = 1;

    rc = ble_gap_adv_rsp_set_fields(&rsp_fields);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gap_adv_rsp_set_fields failed: rc=%d", rc);
    }
}

static void start_advertising_internal(void)
{
    if (!s_stack_synced || !s_adv_desired) {
        return;
    }
    if (s_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
        return;
    }
    if (ble_gap_adv_active()) {
        ble_gap_adv_stop();
    }
    configure_adv_payload();

    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    /* 100 ms..150 ms interval: fast discovery by FnOS gateway within <0.5 s */
    adv_params.itvl_min = 160;
    adv_params.itvl_max = 240;

    int rc = ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER,
                               &adv_params, ble_gap_event_cb, NULL);
    if (rc != 0 && rc != BLE_HS_EALREADY) {
        ESP_LOGE(TAG, "ble_gap_adv_start failed: rc=%d", rc);
    }
}

static int ble_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            s_conn_handle = event->connect.conn_handle;
            s_ctrl_notify_enabled = false;
            s_rx_active = false;
            s_rx_offset = 0;
            ESP_LOGI(TAG, "BLE peer connected (handle=%u)", (unsigned)s_conn_handle);
            /* Request fast connection interval (7.5..15 ms) for rapid 2.8KB frame burst */
            struct ble_gap_upd_params upd = {
                .itvl_min = 6,
                .itvl_max = 12,
                .latency = 0,
                .supervision_timeout = 400,
                .min_ce_len = 0,
                .max_ce_len = 0,
            };
            (void)ble_gap_update_params(s_conn_handle, &upd);
        } else {
            ESP_LOGW(TAG, "BLE connect failed (status=%d), restarting adv", event->connect.status);
            s_conn_handle = BLE_HS_CONN_HANDLE_NONE;
            start_advertising_internal();
        }
        return 0;

    case BLE_GAP_EVENT_DISCONNECT:
        ESP_LOGI(TAG, "BLE peer disconnected (reason=%d)", event->disconnect.reason);
        s_conn_handle = BLE_HS_CONN_HANDLE_NONE;
        s_ctrl_notify_enabled = false;
        s_rx_active = false;
        if (s_adv_desired) {
            start_advertising_internal();
        }
        return 0;

    case BLE_GAP_EVENT_MTU:
        ESP_LOGI(TAG, "BLE ATT MTU updated: %u bytes", (unsigned)event->mtu.value);
        return 0;

    case BLE_GAP_EVENT_SUBSCRIBE:
        if (event->subscribe.attr_handle == s_ctrl_val_handle) {
            s_ctrl_notify_enabled = event->subscribe.cur_notify != 0;
            ESP_LOGI(TAG, "CHAR_CONTROL notify=%d", s_ctrl_notify_enabled ? 1 : 0);
        }
        return 0;

    case BLE_GAP_EVENT_ADV_COMPLETE:
        if (s_adv_desired && s_conn_handle == BLE_HS_CONN_HANDLE_NONE) {
            start_advertising_internal();
        }
        return 0;

    default:
        return 0;
    }
}

static void ble_on_reset(int reason)
{
    ESP_LOGW(TAG, "NimBLE host reset (reason=%d)", reason);
}

static void ble_on_sync(void)
{
    int rc = ble_hs_util_ensure_addr(0);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_hs_util_ensure_addr failed: %d", rc);
        return;
    }
    rc = ble_hs_id_infer_auto(0, &s_own_addr_type);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_hs_id_infer_auto failed: %d", rc);
        return;
    }

    uint8_t addr_val[6] = {0};
    ble_hs_id_copy_addr(s_own_addr_type, addr_val, NULL);
    ESP_LOGI(TAG, "BLE synced | Name=%s | Addr=%02X:%02X:%02X:%02X:%02X:%02X",
             s_dev_name,
             addr_val[5], addr_val[4], addr_val[3], addr_val[2], addr_val[1], addr_val[0]);

    s_stack_synced = true;
    if (s_sync_sem) {
        xSemaphoreGive(s_sync_sem);
    }
    if (s_adv_desired) {
        start_advertising_internal();
    }
}

static void nimble_host_task(void *param)
{
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

esp_err_t ble_client_init(uint8_t *shared_fb_bw_red, size_t shared_fb_size)
{
    if (!shared_fb_bw_red || shared_fb_size < EINK_RAW_FRAME_BYTES) {
        return ESP_ERR_INVALID_ARG;
    }
    s_shared_fb = shared_fb_bw_red;
    s_shared_fb_size = shared_fb_size;

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_BT);
    snprintf(s_dev_name, sizeof(s_dev_name), "EINK-%02X%02X", mac[4], mac[5]);

    if (!s_sync_sem) s_sync_sem = xSemaphoreCreateBinary();
    if (!s_evt_sem)  s_evt_sem = xSemaphoreCreateBinary();

    esp_err_t err = nimble_port_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nimble_port_init failed: %s", esp_err_to_name(err));
        return err;
    }

    ble_hs_cfg.reset_cb = ble_on_reset;
    ble_hs_cfg.sync_cb = ble_on_sync;
    ble_hs_cfg.store_status_cb = ble_store_util_status_rr;

    ble_svc_gap_init();
    ble_svc_gatt_init();
    ble_att_set_preferred_mtu(247);

    int rc = ble_gatts_count_cfg(s_gatt_svcs);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gatts_count_cfg failed: %d", rc);
        return ESP_FAIL;
    }
    rc = ble_gatts_add_svcs(s_gatt_svcs);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gatts_add_svcs failed: %d", rc);
        return ESP_FAIL;
    }
    ble_svc_gap_device_name_set(s_dev_name);

    nimble_port_freertos_init(nimble_host_task);

    if (xSemaphoreTake(s_sync_sem, pdMS_TO_TICKS(5000)) != pdTRUE) {
        ESP_LOGE(TAG, "Timeout waiting for NimBLE host sync");
        return ESP_ERR_TIMEOUT;
    }
    return ESP_OK;
}

esp_err_t ble_client_update_adv(const eink_ble_adv_telemetry_t *telemetry)
{
    if (!telemetry) {
        return ESP_ERR_INVALID_ARG;
    }
    memcpy(&s_adv_telemetry, telemetry, sizeof(s_adv_telemetry));
    s_adv_desired = true;
    if (s_stack_synced && s_conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        start_advertising_internal();
    }
    return ESP_OK;
}

void ble_client_stop(void)
{
    s_adv_desired = false;
    if (ble_gap_adv_active()) {
        ble_gap_adv_stop();
    }
    if (s_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
        ble_gap_terminate(s_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

bool ble_client_is_connected(void)
{
    return s_conn_handle != BLE_HS_CONN_HANDLE_NONE;
}

bool ble_client_wait_event(uint32_t timeout_ms, ble_client_event_t *out_evt)
{
    if (!s_evt_sem) {
        vTaskDelay(pdMS_TO_TICKS(timeout_ms));
        return false;
    }
    if (xSemaphoreTake(s_evt_sem, pdMS_TO_TICKS(timeout_ms)) != pdTRUE) {
        return false;
    }
    if (out_evt) {
        portENTER_CRITICAL(&s_evt_mux);
        *out_evt = s_pending_evt;
        memset(&s_pending_evt, 0, sizeof(s_pending_evt));
        portEXIT_CRITICAL(&s_evt_mux);
    }
    return true;
}

const char *ble_client_get_device_name(void)
{
    return s_dev_name;
}
