#pragma once

#include "driver/gpio.h"
#include "driver/spi_master.h"

/*
 * Hardware pin mapping for ESP32-C3 SuperMini + 4.2" SSD1683 BWR E-Ink Dashboard
 *
 * Verified soldered wiring (ESP32-C3 SuperMini <-> 24-pin Green EPD Driver Board):
 *   GND  <-> G (GND)
 *   3V3  <-> 3V3
 *   IO4  <-> SCK  (ESP32-C3 native SPI2 FSPICLK)
 *   IO6  <-> SDA  (ESP32-C3 native SPI2 FSPID / MOSI, bidirectional for 3-wire readback)
 *   IO7  <-> CS   (ESP32-C3 native SPI2 FSPICS0, driven manually for multi-phase DC control)
 *   IO10 <-> DC   (Data=1 / Command=0)
 *   IO3  <-> RST  (Active-Low reset)
 *   IO1  <-> BUSY (Active-High busy status from SSD1683)
 *   NC   <-> CS2
 *
 * Reserved pins for Stage 2 peripherals:
 *   IO20 <-> I2C SDA (GY-SHT40 0x44 / Sensirion SCD41 0x62, 100 kHz)
 *   IO21 <-> I2C SCL
 *   IO0  <-> Battery voltage divider ADC1_CH0 (future)
 *
 * Avoided pins:
 *   IO2  (Strapping)
 *   IO8  (Onboard LED / Strapping)
 *   IO9  (BOOT button / Strapping)
 */

/* E-Ink SPI2 bus */
#define EPD_SPI_HOST        SPI2_HOST
#define PIN_EPD_SCK         GPIO_NUM_4
#define PIN_EPD_MOSI        GPIO_NUM_6
#define PIN_EPD_CS          GPIO_NUM_7
#define PIN_EPD_DC          GPIO_NUM_10
#define PIN_EPD_RST         GPIO_NUM_3
#define PIN_EPD_BUSY        GPIO_NUM_1

/* I2C bus for SHT40 / SCD41 environmental sensor */
#define PIN_I2C_SDA         GPIO_NUM_20
#define PIN_I2C_SCL         GPIO_NUM_21
#define I2C_BUS_FREQ_HZ     100000

/* Future battery monitor ADC & onboard status LED */
#define PIN_BAT_ADC         GPIO_NUM_0
#define PIN_STATUS_LED      GPIO_NUM_8
