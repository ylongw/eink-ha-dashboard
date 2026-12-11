#include "eink_proto.h"

#include <string.h>

#include "esp_log.h"
#include "esp_rom_crc.h"
#include "miniz.h"

static const char *TAG = "eink_proto";

/* Static ROM tinfl decompressor (~11 KB in BSS -> zero stack pressure on NimBLE task!) */
static tinfl_decompressor s_inflator;

uint32_t eink_proto_frame_hash(const uint8_t *bw, const uint8_t *red)
{
    uint32_t crc = esp_rom_crc32_le(0, bw, EINK_PLANE_BYTES);
    crc = esp_rom_crc32_le(crc, red, EINK_PLANE_BYTES);
    return crc;
}

esp_err_t eink_proto_decode(
    const uint8_t *packet,
    size_t packet_len,
    uint8_t *out_bw_red,
    size_t out_capacity,
    eink_decode_result_t *out_res)
{
    if (out_res) {
        memset(out_res, 0, sizeof(*out_res));
    }
    if (!packet || !out_bw_red || out_capacity < EINK_RAW_FRAME_BYTES) {
        if (out_res) out_res->err_code = EINK_ERR_HEADER;
        return ESP_ERR_INVALID_ARG;
    }
    if (packet_len < EINK_HEADER_BYTES) {
        ESP_LOGE(TAG, "Packet too short: %u < %u", (unsigned)packet_len, (unsigned)EINK_HEADER_BYTES);
        if (out_res) out_res->err_code = EINK_ERR_LEN_MISMATCH;
        return ESP_ERR_INVALID_SIZE;
    }

    eink_frame_header_t hdr;
    memcpy(&hdr, packet, sizeof(hdr));

    if (memcmp(hdr.magic, "EINK", 4) != 0 ||
        hdr.version != EINK_PROTO_VERSION ||
        hdr.width != EINK_PANEL_WIDTH ||
        hdr.height != EINK_PANEL_HEIGHT) {
        ESP_LOGE(TAG, "Invalid header: magic=%.4s ver=%u %ux%u",
                 (const char *)hdr.magic, hdr.version, hdr.width, hdr.height);
        if (out_res) out_res->err_code = EINK_ERR_HEADER;
        return ESP_ERR_INVALID_RESPONSE;
    }

    size_t actual_payload_len = packet_len - EINK_HEADER_BYTES;
    if (actual_payload_len != hdr.payload_len) {
        ESP_LOGE(TAG, "Payload length mismatch: got %u, header=%lu",
                 (unsigned)actual_payload_len, (unsigned long)hdr.payload_len);
        if (out_res) out_res->err_code = EINK_ERR_LEN_MISMATCH;
        return ESP_ERR_INVALID_SIZE;
    }

    const uint8_t *payload = packet + EINK_HEADER_BYTES;
    uint32_t payload_crc = esp_rom_crc32_le(0, payload, hdr.payload_len);
    if (payload_crc != hdr.payload_crc32) {
        ESP_LOGE(TAG, "Payload CRC32 mismatch: got %08lx, exp %08lx",
                 (unsigned long)payload_crc, (unsigned long)hdr.payload_crc32);
        if (out_res) out_res->err_code = EINK_ERR_PAYLOAD_CRC;
        return ESP_ERR_INVALID_CRC;
    }

    if (hdr.codec == EINK_CODEC_RAW) {
        if (hdr.payload_len != EINK_RAW_FRAME_BYTES) {
            if (out_res) out_res->err_code = EINK_ERR_LEN_MISMATCH;
            return ESP_ERR_INVALID_SIZE;
        }
        memcpy(out_bw_red, payload, EINK_RAW_FRAME_BYTES);
    } else if (hdr.codec == EINK_CODEC_ZLIB) {
        tinfl_init(&s_inflator);
        size_t in_bytes = hdr.payload_len;
        size_t out_bytes = EINK_RAW_FRAME_BYTES;
        tinfl_status st = tinfl_decompress(
            &s_inflator,
            payload,
            &in_bytes,
            out_bw_red,
            out_bw_red,
            &out_bytes,
            TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF
        );
        if (st != TINFL_STATUS_DONE || out_bytes != EINK_RAW_FRAME_BYTES) {
            ESP_LOGE(TAG, "ROM zlib decompress failed: status=%d out=%u (exp %u)",
                     (int)st, (unsigned)out_bytes, (unsigned)EINK_RAW_FRAME_BYTES);
            if (out_res) out_res->err_code = EINK_ERR_DECOMPRESS;
            return ESP_FAIL;
        }
    } else {
        ESP_LOGE(TAG, "Unsupported codec: %u", hdr.codec);
        if (out_res) out_res->err_code = EINK_ERR_HEADER;
        return ESP_ERR_NOT_SUPPORTED;
    }

    uint32_t actual_hash = esp_rom_crc32_le(0, out_bw_red, EINK_RAW_FRAME_BYTES);
    if (actual_hash != hdr.frame_hash) {
        ESP_LOGE(TAG, "Frame CRC32 mismatch: got %08lx, exp %08lx",
                 (unsigned long)actual_hash, (unsigned long)hdr.frame_hash);
        if (out_res) out_res->err_code = EINK_ERR_FRAME_CRC;
        return ESP_ERR_INVALID_CRC;
    }

    if (out_res) {
        out_res->frame_hash = actual_hash;
        out_res->fast_refresh = (hdr.flags & EINK_FLAG_FAST_REFRESH) != 0;
        out_res->codec = hdr.codec;
        out_res->payload_len = hdr.payload_len;
        out_res->err_code = 0;
    }
    ESP_LOGI(TAG, "Decoded EINK v1 frame: hash=%08lx codec=%u %luB -> 30000B (fast=%d)",
             (unsigned long)actual_hash, hdr.codec, (unsigned long)hdr.payload_len,
             (hdr.flags & EINK_FLAG_FAST_REFRESH) ? 1 : 0);
    return ESP_OK;
}
