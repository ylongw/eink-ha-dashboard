#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* =========================================================================
 * Shared Wire Protocol v1 (matches gateway/protocol.py & gateway/ble_protocol.py)
 * ========================================================================= */

#define EINK_PROTO_VERSION          1
#define EINK_CODEC_RAW              0
#define EINK_CODEC_ZLIB             1
#define EINK_FLAG_FAST_REFRESH      (1U << 0)

#define EINK_PANEL_WIDTH            400
#define EINK_PANEL_HEIGHT           300
#define EINK_PLANE_BYTES            15000
#define EINK_RAW_FRAME_BYTES        30000
#define EINK_HEADER_BYTES           24
#define EINK_MAX_PACKET_BYTES       (EINK_HEADER_BYTES + EINK_RAW_FRAME_BYTES)

/* BLE Advertising constants */
#define EINK_BLE_COMPANY_ID         0xE14B
#define EINK_BLE_ADV_SVC_UUID16     0xE140

/* Telemetry advertisement flags */
#define EINK_ADV_FLAG_CO2_FRESH     (1U << 0)  /* CO2 measured on this cycle (vs cached) */
#define EINK_ADV_FLAG_USB_POWERED   (1U << 1)  /* USB-Serial/JTAG host connected (dev mode) */
#define EINK_ADV_FLAG_SCD41_OK      (1U << 2)  /* SCD41 sensor present & healthy */
#define EINK_ADV_FLAG_BOOT_FIRST    (1U << 3)  /* First wake since cold power-on */

/* Control characteristic commands (Gateway -> Device) */
#define EINK_CTRL_CMD_BEGIN         0x01  /* [0x01, total_len_u32, expected_hash_u32] (9 bytes) */
#define EINK_CTRL_CMD_COMMIT        0x02  /* [0x02] (1 byte) -> validate, decompress & trigger refresh */
#define EINK_CTRL_CMD_ABORT         0x03  /* [0x03] -> discard partial transfer */
#define EINK_CTRL_CMD_MEASURE_CO2   0x04  /* [0x04] -> request immediate full CO2 reading */

/* Control characteristic status notifications (Device -> Gateway) */
#define EINK_CTRL_RSP_READY         0x81  /* [0x81, 0x00] */
#define EINK_CTRL_RSP_OK            0x82  /* [0x82, frame_hash_u32] (5 bytes) */
#define EINK_CTRL_RSP_CO2_QUEUED    0x84  /* [0x84, 0x00] */
#define EINK_CTRL_RSP_ERR           0xE0  /* [0xE0, err_code] (2 bytes) */

#define EINK_ERR_BAD_CMD            0x01
#define EINK_ERR_TOO_LARGE          0x02
#define EINK_ERR_LEN_MISMATCH       0x03
#define EINK_ERR_HEADER             0x04
#define EINK_ERR_PAYLOAD_CRC        0x05
#define EINK_ERR_DECOMPRESS         0x06
#define EINK_ERR_FRAME_CRC          0x07

/* 24-byte EINK v1 packet header (little-endian) */
typedef struct __attribute__((packed)) {
    uint8_t  magic[4];         /* "EINK" */
    uint8_t  version;          /* 0x01 */
    uint8_t  codec;            /* 0=raw, 1=zlib */
    uint8_t  flags;            /* bit0 = fast_refresh */
    uint8_t  reserved;         /* 0x00 */
    uint16_t width;            /* 400 */
    uint16_t height;           /* 300 */
    uint32_t frame_hash;       /* CRC32 of uncompressed (bw || red) */
    uint32_t payload_len;      /* Byte length of payload */
    uint32_t payload_crc32;    /* CRC32 of compressed payload */
} eink_frame_header_t;

_Static_assert(sizeof(eink_frame_header_t) == EINK_HEADER_BYTES, "Header must be 24 bytes");

/* 16-byte BLE Manufacturer Data telemetry payload (follows 2-byte Company ID 0xE14B) */
typedef struct __attribute__((packed)) {
    uint8_t  version;            /* 0x01 */
    uint8_t  flags;              /* EINK_ADV_FLAG_* */
    uint16_t seq;                /* Monotonic cycle sequence */
    int16_t  temp_c_x100;        /* 0.01 C (INT16_MIN = N/A) */
    uint16_t rh_pct_x100;        /* 0.01 %RH (0xFFFF = N/A) */
    uint16_t co2_ppm;            /* ppm (0 = N/A) */
    uint16_t bat_mv;             /* Battery mV (0 = USB / N/A) */
    uint32_t current_frame_hash; /* uint32 LE CRC32 of active displayed frame */
} eink_ble_adv_telemetry_t;

_Static_assert(sizeof(eink_ble_adv_telemetry_t) == 16, "Adv telemetry must be 16 bytes");

typedef struct {
    uint32_t frame_hash;
    bool     fast_refresh;
    uint8_t  codec;
    uint32_t payload_len;
    uint8_t  err_code;
} eink_decode_result_t;

/**
 * Compute protocol CRC32 over (bw[15000] || red[15000]), matching Python zlib.crc32.
 */
uint32_t eink_proto_frame_hash(const uint8_t *bw, const uint8_t *red);

/**
 * Validate and decode an EINK v1 packet (raw or zlib) into a 30,000-byte contiguous
 * output buffer (out_bw_red[0..14999] = BW plane, [15000..29999] = RED plane).
 * Uses static ROM tinfl state (zero large stack allocations).
 */
esp_err_t eink_proto_decode(
    const uint8_t *packet,
    size_t packet_len,
    uint8_t *out_bw_red,
    size_t out_capacity,
    eink_decode_result_t *out_res
);

#ifdef __cplusplus
}
#endif
