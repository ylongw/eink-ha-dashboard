#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    EPD_COLOR_WHITE = 0,
    EPD_COLOR_BLACK = 1,
    EPD_COLOR_RED   = 2,
} epd_color_t;

typedef struct {
    uint8_t *bw;     /* 1 = White, 0 = Black, MSB first */
    uint8_t *red;    /* 1 = Red,   0 = Not Red, MSB first */
    uint16_t width;
    uint16_t height;
} epd_canvas_t;

void epd_gfx_clear(epd_canvas_t *c, epd_color_t color);
void epd_gfx_load_planes(epd_canvas_t *c, const uint8_t *src_bw, const uint8_t *src_red);
void epd_gfx_set_pixel(epd_canvas_t *c, int x, int y, epd_color_t color);
void epd_gfx_fill_rect(epd_canvas_t *c, int x, int y, int w, int h, epd_color_t color);
void epd_gfx_draw_char(epd_canvas_t *c, int x, int y, char ch, epd_color_t color, int scale);
void epd_gfx_draw_text(epd_canvas_t *c, int x, int y, const char *str, epd_color_t color, int scale);

#ifdef __cplusplus
}
#endif
