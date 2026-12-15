/*
 * DisasterMesh Arduino Uno firmware: MPU6050 (GY-521) over I2C -> DMT/1 lines over USB serial.
 * Status: builds; IMPLEMENTED BUT NOT HARDWARE-TESTED.
 *
 * Output (115200 baud, see shared/c/dm_telemetry.c and dmesh_core/telemetry.py):
 *   $DMB,1,<fw>,<who_am_i>,<status>*CRC   boot / identification
 *   $DMC,1,<n>,<ax>,<ay>,<az>,<gx>,<gy>,<gz>*CRC   calibration offsets (raw LSB)
 *   $DMT,1,<seq>,<ms>,<ax_mg>,<ay_mg>,<az_mg>,<gx_cdps>,<gy_cdps>,<gz_cdps>,<temp_c100>,<status>*CRC
 *   $DME,1,<code>*CRC   1=no sensor ACK 2=I2C read error 3=unexpected WHO_AM_I 4=moved during calibration
 * Serial input: 'c' = recalibrate (keep the sensor still and level, Z axis up).
 *
 * These are motion/orientation measurements. They are NOT a position or GPS fix.
 */
#include <Arduino.h>
#include <Wire.h>

#include "dm_telemetry.h"

#ifndef DM_SAMPLE_HZ
#define DM_SAMPLE_HZ 20
#endif
#define FW_VERSION 100
#define MPU_ADDR 0x68 /* AD0 low (GY-521 default). Set to 0x69 if AD0 is tied high. */
#define REG_SMPLRT_DIV 0x19
#define REG_CONFIG 0x1A
#define REG_GYRO_CONFIG 0x1B
#define REG_ACCEL_CONFIG 0x1C
#define REG_ACCEL_XOUT_H 0x3B
#define REG_PWR_MGMT_1 0x6B
#define REG_WHO_AM_I 0x75
#define ACCEL_LSB_PER_G 16384L   /* +-2 g */
#define GYRO_LSB_PER_DPS_X10 1310L /* 131 LSB per deg/s at +-250 dps */

enum { ST_OK = 0, ST_NOT_FOUND = 1, ST_I2C = 2, ST_NOT_CAL = 4, ST_SAT = 8 };

static char line[DM_LINE_MAX];
static int16_t acc_off[3] = {0, 0, 0}, gyr_off[3] = {0, 0, 0};
static uint8_t status_bits = ST_NOT_CAL;
static uint16_t seq = 0;
static bool sensor_ok = false;

static void emit(size_t n) {
    if (n) Serial.write((const uint8_t *)line, n);
}
static void emit_error(uint8_t code) { emit(dm_format_error(line, sizeof line, code)); }

static bool write_reg(uint8_t reg, uint8_t val) {
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(reg);
    Wire.write(val);
    return Wire.endTransmission() == 0;
}

static bool read_regs(uint8_t reg, uint8_t *buf, uint8_t n) {
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom((uint8_t)MPU_ADDR, n) != n) return false;
    for (uint8_t i = 0; i < n; i++) buf[i] = (uint8_t)Wire.read();
    return true;
}

static bool sensor_init() {
    uint8_t who = 0;
    if (!read_regs(REG_WHO_AM_I, &who, 1)) {
        emit(dm_format_boot(line, sizeof line, FW_VERSION, 0, ST_NOT_FOUND));
        emit_error(1);
        return false;
    }
    bool ok = write_reg(REG_PWR_MGMT_1, 0x01)      /* wake, clock = PLL gyro X */
              && write_reg(REG_SMPLRT_DIV, 9)      /* 1 kHz / (1+9) = 100 Hz internal rate */
              && write_reg(REG_CONFIG, 0x03)       /* DLPF ~44 Hz */
              && write_reg(REG_GYRO_CONFIG, 0x00)  /* +-250 dps */
              && write_reg(REG_ACCEL_CONFIG, 0x00); /* +-2 g */
    emit(dm_format_boot(line, sizeof line, FW_VERSION, who, ok ? status_bits : ST_I2C));
    if (who != 0x68) emit_error(3); /* clones/MPU6500 report other IDs; data still reported, flagged */
    if (!ok) emit_error(2);
    return ok;
}

static bool read_raw(int16_t a[3], int16_t *t, int16_t g[3]) {
    uint8_t b[14];
    if (!read_regs(REG_ACCEL_XOUT_H, b, 14)) return false;
    for (uint8_t i = 0; i < 3; i++) a[i] = (int16_t)((b[2 * i] << 8) | b[2 * i + 1]);
    *t = (int16_t)((b[6] << 8) | b[7]);
    for (uint8_t i = 0; i < 3; i++) g[i] = (int16_t)((b[8 + 2 * i] << 8) | b[9 + 2 * i]);
    return true;
}

static void calibrate() {
    const uint16_t N = 400;
    long sa[3] = {0, 0, 0}, sg[3] = {0, 0, 0};
    int16_t a[3], g[3], t, gmin = 32767, gmax = -32768;
    uint16_t got = 0;
    for (uint16_t i = 0; i < N; i++) {
        if (read_raw(a, &t, g)) {
            for (uint8_t k = 0; k < 3; k++) { sa[k] += a[k]; sg[k] += g[k]; }
            if (g[0] < gmin) gmin = g[0];
            if (g[0] > gmax) gmax = g[0];
            got++;
        }
        delay(3);
    }
    if (got < N / 2) { emit_error(2); return; }
    for (uint8_t k = 0; k < 3; k++) {
        acc_off[k] = (int16_t)(sa[k] / got);
        gyr_off[k] = (int16_t)(sg[k] / got);
    }
    acc_off[2] -= (int16_t)ACCEL_LSB_PER_G; /* assumes Z axis up and level during calibration */
    status_bits &= (uint8_t)~ST_NOT_CAL;
    if (gmax - gmin > 400) { /* ~3 dps peak-to-peak: sensor was moving */
        status_bits |= ST_NOT_CAL;
        emit_error(4);
    }
    emit(dm_format_calibration(line, sizeof line, got, acc_off, gyr_off));
}

static int16_t clamp16(long v) { return (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v); }

void setup() {
    Serial.begin(115200);
    Wire.begin();
    /* Wire.begin() enables the AVR internal pull-ups to 5 V. GY-521 boards already pull SDA/SCL
     * up to their own 3.3 V rail; disable the internal ones so the bus is not pulled to 5 V. */
    digitalWrite(SDA, LOW);
    digitalWrite(SCL, LOW);
    Wire.setClock(100000);
    Wire.setWireTimeout(3000, true); /* never hang forever on a stuck bus */
    sensor_ok = sensor_init();
    if (sensor_ok) calibrate();
}

void loop() {
    static uint32_t next = 0, retry = 0;
    if (Serial.available() && Serial.read() == 'c' && sensor_ok) calibrate();
    uint32_t now = millis();
    if (!sensor_ok) {
        if (now - retry > 2000) { retry = now; sensor_ok = sensor_init(); if (sensor_ok) calibrate(); }
        return;
    }
    if ((int32_t)(now - next) < 0) return;
    next = now + 1000UL / DM_SAMPLE_HZ;
    int16_t a[3], g[3], t;
    uint8_t st = status_bits;
    if (!read_raw(a, &t, g)) {
        emit_error(2);
        if (Wire.getWireTimeoutFlag()) Wire.clearWireTimeoutFlag();
        sensor_ok = false;
        return;
    }
    int16_t amg[3], gcd[3];
    for (uint8_t k = 0; k < 3; k++) {
        if (a[k] == 32767 || a[k] == -32768 || g[k] == 32767 || g[k] == -32768) st |= ST_SAT;
        amg[k] = clamp16(((long)a[k] - acc_off[k]) * 1000L / ACCEL_LSB_PER_G);
        gcd[k] = clamp16(((long)g[k] - gyr_off[k]) * 1000L / GYRO_LSB_PER_DPS_X10);
    }
    int16_t temp_c100 = clamp16((long)t * 100L / 340L + 3653L);
    emit(dm_format_sample(line, sizeof line, seq++, now, amg, gcd, temp_c100, st));
}
