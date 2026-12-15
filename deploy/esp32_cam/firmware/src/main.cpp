/*
 * DisasterMesh ESP32-CAM firmware - MVE-BLE/1 camera node.
 * Status: builds in CI/locally; IMPLEMENTED BUT NOT HARDWARE-TESTED.
 *
 * Roles: BLE peripheral (GATT server, NimBLE). The Raspberry Pi gateway is the central.
 * No Wi-Fi is initialised or used, ever.
 *
 * Pipeline: capture (JPEG, or RGB565 for BITPLANE mode) -> unit (16-byte header + body,
 * CRC-32) -> TxQueue (priority, ACK/NACK, retransmission, TTL, bounded PSRAM) -> fragment
 * into notifications sized for the negotiated MTU.
 * Adaptation: AIMD inter-packet delay driven by NACKs; frame skipping and JPEG quality
 * degradation when the queue backs up (no unbounded growth).
 */
#include <Arduino.h>
#include <NimBLEDevice.h>
#include <esp_camera.h>
#include <esp_random.h>
#include <esp_system.h>
#include <esp_wifi.h>

#include "board_profiles.h"
#include "dm_config.h"
#include "mve_bitplane.h"
#include "mve_ble.h"
#include "tx_queue.h"

static const char *FW_VERSION = "dmesh-cam 0.1.0";

static TxQueue txq;
static NimBLECharacteristic *g_data = nullptr;
static NimBLECharacteristic *g_status = nullptr;
static volatile bool g_connected = false;
static volatile bool g_subscribed = false;
static volatile uint16_t g_mtu = 23;
static volatile bool g_link_reset = false;
static uint8_t g_session = 1;
static uint16_t g_frame_id = 0;
static uint16_t g_sensor_pid = 0;
static bool g_camera_ok = false;
static bool g_psram = false;
static uint8_t g_mode = DM_MODE;
static uint8_t g_quality = DM_JPEG_QUALITY;
static uint8_t g_quality_cfg = DM_JPEG_QUALITY;
static uint32_t g_interval_ms = DM_FRAME_INTERVAL_MS;
static uint32_t g_tx_delay_us = 3000;
static uint32_t g_skipped = 0, g_captured = 0, g_capture_fail = 0;
static uint32_t g_bytes_window = 0, g_bps = 0;

/* Control writes arrive on the BLE host task; hand them to loop() through a queue. */
struct CtlMsg {
    uint16_t len;
    uint8_t buf[MVE_HEADER_SIZE + MVE_NACK_MAX_ENTRIES * 2 + MVE_TRAILER_SIZE];
};
static QueueHandle_t g_ctlq;

class ServerCB : public NimBLEServerCallbacks {
    void onConnect(NimBLEServer *s, ble_gap_conn_desc *desc) override {
        g_connected = true;
        Serial.printf("[ble] central connected %s\n", NimBLEAddress(desc->peer_ota_addr).toString().c_str());
        /* Faster connection interval (7.5-15 ms) improves throughput; peer may refuse. */
        s->updateConnParams(desc->conn_handle, 6, 12, 0, 400);
    }
    void onDisconnect(NimBLEServer *s, ble_gap_conn_desc *desc) override {
        g_connected = false;
        g_subscribed = false;
        g_mtu = 23;
        g_link_reset = true;
        Serial.println("[ble] central disconnected; advertising again");
    }
    void onMTUChange(uint16_t mtu, ble_gap_conn_desc *desc) override {
        g_mtu = mtu;
        Serial.printf("[ble] MTU %u -> payload %d\n", mtu, mve_payload_for_mtu(mtu));
    }
};

class DataCB : public NimBLECharacteristicCallbacks {
    void onSubscribe(NimBLECharacteristic *c, ble_gap_conn_desc *desc, uint16_t sub) override {
        g_subscribed = (sub & 0x0001) != 0;
        Serial.printf("[ble] notifications %s\n", g_subscribed ? "enabled" : "disabled");
    }
};

class CtlCB : public NimBLECharacteristicCallbacks {
    void onWrite(NimBLECharacteristic *c) override {
        NimBLEAttValue v = c->getValue();
        CtlMsg m;
        if (v.length() > sizeof m.buf) return; /* oversize: drop (bounds check) */
        m.len = (uint16_t)v.length();
        memcpy(m.buf, v.data(), m.len);
        xQueueSend(g_ctlq, &m, 0);
    }
};

static bool camera_init() {
    camera_config_t c = {};
    c.pin_pwdn = CAM_PIN_PWDN;
    c.pin_reset = CAM_PIN_RESET;
    c.pin_xclk = CAM_PIN_XCLK;
    c.pin_sccb_sda = CAM_PIN_SIOD;
    c.pin_sccb_scl = CAM_PIN_SIOC;
    c.pin_d7 = CAM_PIN_D7;
    c.pin_d6 = CAM_PIN_D6;
    c.pin_d5 = CAM_PIN_D5;
    c.pin_d4 = CAM_PIN_D4;
    c.pin_d3 = CAM_PIN_D3;
    c.pin_d2 = CAM_PIN_D2;
    c.pin_d1 = CAM_PIN_D1;
    c.pin_d0 = CAM_PIN_D0;
    c.pin_vsync = CAM_PIN_VSYNC;
    c.pin_href = CAM_PIN_HREF;
    c.pin_pclk = CAM_PIN_PCLK;
    c.xclk_freq_hz = 20000000;
    c.ledc_timer = LEDC_TIMER_0;
    c.ledc_channel = LEDC_CHANNEL_0;
    c.pixel_format = g_mode == 1 ? PIXFORMAT_RGB565 : PIXFORMAT_JPEG;
    c.frame_size = DM_FRAME_SIZE;
    c.jpeg_quality = g_quality;
    c.fb_count = g_psram ? 2 : 1;
    c.fb_location = g_psram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
    c.grab_mode = CAMERA_GRAB_LATEST;
    esp_err_t err = esp_camera_init(&c);
    if (err != ESP_OK) {
        Serial.printf("[cam] init FAILED 0x%x - check board_profile pins / ribbon / power\n", err);
        return false;
    }
    sensor_t *s = esp_camera_sensor_get();
    g_sensor_pid = s ? s->id.PID : 0;
    const char *name = g_sensor_pid == OV2640_PID ? "OV2640"
                       : g_sensor_pid == OV3660_PID ? "OV3660"
                       : g_sensor_pid == OV5640_PID ? "OV5640"
                                                    : "UNKNOWN (not in known list)";
    Serial.printf("[cam] init OK: sensor PID 0x%04x = %s, MIDH 0x%02x MIDL 0x%02x\n", g_sensor_pid, name,
                  s ? s->id.MIDH : 0, s ? s->id.MIDL : 0);
    return true;
}

static uint8_t *alloc_buf(size_t n) {
    uint8_t *p = g_psram ? (uint8_t *)ps_malloc(n) : nullptr;
    return p ? p : (uint8_t *)malloc(n);
}

static void put_unit_header(uint8_t *dst, uint8_t ct, uint8_t flags, uint16_t ref, uint16_t w, uint16_t h,
                            uint8_t pa, uint8_t pb, const uint8_t *body, uint32_t body_len) {
    mve_unit_header_t hd = {ct, flags, ref, w, h, pa, pb, mve_crc32_update(0, body, body_len)};
    mve_unit_header_encode(&hd, dst);
}

static int current_payload() { return mve_payload_for_mtu(g_mtu); }

static void capture_and_queue(uint32_t now) {
    int payload = current_payload();
    if (payload <= 0) return; /* MTU too small: never fragment below protocol minimum */
    if (txq.nearly_full()) {
        g_skipped++;
        if (g_mode == 0 && g_quality < DM_JPEG_QUALITY_WORST) {
            g_quality += 2; /* degrade quality under congestion */
            sensor_t *s = esp_camera_sensor_get();
            if (s) s->set_quality(s, g_quality);
        }
        return;
    }
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
        g_capture_fail++;
        return;
    }
    g_frame_id++;
    g_captured++;
    if (g_mode == 0 && fb->format == PIXFORMAT_JPEG) {
        uint8_t *u = alloc_buf(MVE_UNIT_HEADER_SIZE + fb->len);
        if (u) {
            memcpy(u + MVE_UNIT_HEADER_SIZE, fb->buf, fb->len);
            put_unit_header(u, MVE_CT_JPEG, 0, g_frame_id, fb->width, fb->height, g_quality, 0,
                            u + MVE_UNIT_HEADER_SIZE, fb->len);
            txq.submit(u, MVE_UNIT_HEADER_SIZE + fb->len, g_frame_id, MVE_LAYER_FULL, MVE_PRIO_HIGH, true,
                       (uint16_t)payload, now);
        }
    } else if (g_mode == 1 && fb->format == PIXFORMAT_RGB565) {
        /* RGB565 -> RGB888 on the fly, split into MSB base and LSB refinement bit-planes.
         * Note: low bits of a 5/6-bit channel are synthesised by bit replication, so the
         * refinement layer restores the sensor's RGB565 data, not 8 true bits per channel. */
        const uint32_t samples = (uint32_t)fb->width * fb->height * 3;
        const uint8_t k = DM_BASE_BITS;
        size_t bsz = mve_bitpack_size(samples, k), rsz = mve_bitpack_size(samples, 8 - k);
        uint8_t *bu = alloc_buf(MVE_UNIT_HEADER_SIZE + bsz);
        uint8_t *ru = alloc_buf(MVE_UNIT_HEADER_SIZE + 4 + rsz);
        if (bu && ru) {
            mve_bitpacker_t bp, rp;
            mve_bitpack_init(&bp, bu + MVE_UNIT_HEADER_SIZE, bsz, k);
            mve_bitpack_init(&rp, ru + MVE_UNIT_HEADER_SIZE + 4, rsz, 8 - k);
            uint8_t rgb[48];
            uint8_t lsb[48];
            const uint8_t mask = (uint8_t)((1u << (8 - k)) - 1u);
            for (uint32_t i = 0; i < fb->len; i += 32) { /* 16 pixels per chunk */
                uint32_t n = 0;
                for (uint32_t j = i; j + 1 < fb->len && j < i + 32; j += 2) {
                    uint16_t px = (uint16_t)(fb->buf[j] << 8 | fb->buf[j + 1]); /* big-endian RGB565 */
                    uint8_t r = (px >> 11) & 0x1F, g = (px >> 5) & 0x3F, b = px & 0x1F;
                    rgb[n++] = (uint8_t)(r << 3 | r >> 2);
                    rgb[n++] = (uint8_t)(g << 2 | g >> 4);
                    rgb[n++] = (uint8_t)(b << 3 | b >> 2);
                }
                for (uint32_t q = 0; q < n; q++) lsb[q] = rgb[q] & mask;
                mve_bitpack_push_msb(&bp, rgb, n);
                mve_bitpack_push_lsb(&rp, lsb, n);
            }
            size_t bl = mve_bitpack_finish(&bp), rl = mve_bitpack_finish(&rp);
            if (bl == bsz && rl == rsz) {
                uint8_t *bbody = bu + MVE_UNIT_HEADER_SIZE;
                put_unit_header(bu, MVE_CT_BITPLANE_BASE, 0, g_frame_id, fb->width, fb->height, k, 3, bbody, bsz);
                uint32_t bcrc = mve_crc32_update(0, bbody, bsz);
                uint8_t *rbody = ru + MVE_UNIT_HEADER_SIZE;
                rbody[0] = (uint8_t)bcrc; rbody[1] = (uint8_t)(bcrc >> 8);
                rbody[2] = (uint8_t)(bcrc >> 16); rbody[3] = (uint8_t)(bcrc >> 24);
                put_unit_header(ru, MVE_CT_BITPLANE_REFINE, 0, g_frame_id, fb->width, fb->height, k, 3, rbody, 4 + rsz);
                txq.submit(bu, MVE_UNIT_HEADER_SIZE + bsz, g_frame_id, MVE_LAYER_BASE, MVE_PRIO_HIGH, true,
                           (uint16_t)payload, now);
                txq.submit(ru, MVE_UNIT_HEADER_SIZE + 4 + rsz, g_frame_id, MVE_LAYER_REFINE_1, MVE_PRIO_LOW, false,
                           (uint16_t)payload, now);
                bu = ru = nullptr; /* ownership passed */
            }
        }
        free(bu);
        free(ru);
    }
    esp_camera_fb_return(fb);
}

static void handle_control(const CtlMsg &m, uint32_t now) {
    mve_packet_t p;
    int st = mve_packet_decode(m.buf, m.len, &p);
    if (st != MVE_OK) {
        Serial.printf("[ctl] rejected packet: %s\n", mve_status_str(st));
        return;
    }
    if (p.type == MVE_PT_ACK || p.type == MVE_PT_NACK) {
        txq.on_control(p, now);
        if (p.type == MVE_PT_NACK) g_tx_delay_us = min<uint32_t>(g_tx_delay_us * 2, DM_TX_DELAY_MAX_US);
    } else if (p.type == MVE_PT_KEYFRAME_REQUEST) {
        Serial.println("[ctl] keyframe requested (JPEG/bitplane frames are always intra-coded)");
    } else if (p.type == MVE_PT_CONTROL && p.payload_len == 3) {
        uint8_t op = p.payload[0];
        uint16_t val = (uint16_t)(p.payload[1] | p.payload[2] << 8);
        if (op == MVE_CTRL_SET_JPEG_QUALITY && val <= 63) {
            g_quality = g_quality_cfg = (uint8_t)val;
            sensor_t *s = esp_camera_sensor_get();
            if (s) s->set_quality(s, g_quality);
        } else if (op == MVE_CTRL_SET_FRAME_INTERVAL_MS && val >= 100) {
            g_interval_ms = val;
        }
        Serial.printf("[ctl] op %u value %u\n", op, val);
    }
}

static void send_status() {
    uint8_t rec[28];
    uint32_t v[4] = {millis() / 1000, ESP.getFreeHeap(), g_psram ? ESP.getFreePsram() : 0, g_bps};
    for (int i = 0; i < 4; i++) {
        rec[i * 4] = (uint8_t)v[i]; rec[i * 4 + 1] = (uint8_t)(v[i] >> 8);
        rec[i * 4 + 2] = (uint8_t)(v[i] >> 16); rec[i * 4 + 3] = (uint8_t)(v[i] >> 24);
    }
    uint16_t qn = txq.count();
    rec[16] = (uint8_t)qn; rec[17] = (uint8_t)(qn >> 8);
    rec[18] = (uint8_t)g_sensor_pid; rec[19] = (uint8_t)(g_sensor_pid >> 8);
    rec[20] = g_quality; rec[21] = g_mode;
    rec[22] = (uint8_t)g_interval_ms; rec[23] = (uint8_t)(g_interval_ms >> 8);
    memset(rec + 24, 0, 4);
    mve_packet_t p = {};
    p.version = MVE_PROTOCOL_VERSION;
    p.type = MVE_PT_STATUS;
    p.flags = MVE_PRIO_LOW;
    p.node_id = DM_NODE_ID;
    p.stream_id = DM_STREAM_ID;
    p.session_id = g_session;
    p.seq = txq.next_seq();
    p.frag_count = 1;
    p.timestamp_ms = millis();
    p.payload_len = sizeof rec;
    p.payload = rec;
    uint8_t out[64];
    int n = mve_packet_encode(&p, out, sizeof out);
    if (n > 0 && g_subscribed && n <= g_mtu - MVE_ATT_OVERHEAD) {
        g_data->setValue(out, (size_t)n);
        g_data->notify();
    }
    Serial.printf("[status] up %lus heap %u psram %u mtu %u q %u/%luB tx %lu B/s delay %luus quality %u "
                  "captured %lu skipped %lu fail %lu acked %lu retx %lu drop(ovf %lu exp %lu retry %lu)\n",
                  (unsigned long)v[0], (unsigned)v[1], (unsigned)v[2], g_mtu, txq.count(),
                  (unsigned long)txq.bytes(), (unsigned long)g_bps, (unsigned long)g_tx_delay_us, g_quality,
                  (unsigned long)g_captured, (unsigned long)g_skipped, (unsigned long)g_capture_fail,
                  (unsigned long)txq.stats.acked, (unsigned long)txq.stats.retransmitted,
                  (unsigned long)txq.stats.dropped_overflow, (unsigned long)txq.stats.dropped_expired,
                  (unsigned long)txq.stats.dropped_retries);
}

static void serial_commands() {
    static char line[64];
    static uint8_t n = 0;
    while (Serial.available()) {
        char c = (char)Serial.read();
        if (c == '\r') continue;
        if (c != '\n') {
            if (n < sizeof line - 1) line[n++] = c;
            continue;
        }
        line[n] = 0;
        n = 0;
        if (!strcmp(line, "status")) send_status();
        else if (!strncmp(line, "quality ", 8)) g_quality = g_quality_cfg = (uint8_t)constrain(atoi(line + 8), 4, 63);
        else if (!strncmp(line, "interval ", 9)) g_interval_ms = (uint32_t)max(100, atoi(line + 9));
        else if (!strcmp(line, "reboot")) ESP.restart();
        else Serial.println("commands: status | quality N | interval MS | reboot");
    }
}

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.printf("\n%s board=%s node=0x%02x protocol MVE-BLE/%d\n", FW_VERSION, DM_BOARD_NAME, DM_NODE_ID,
                  MVE_PROTOCOL_VERSION);
    esp_wifi_stop(); /* Wi-Fi is never used by this firmware */
#ifdef DM_FLASH_LED_PIN
    pinMode(DM_FLASH_LED_PIN, OUTPUT);
    digitalWrite(DM_FLASH_LED_PIN, LOW);
#endif
    g_psram = psramFound();
    Serial.printf("[mem] PSRAM %s (%u bytes free), heap %u\n", g_psram ? "found" : "NOT found",
                  g_psram ? ESP.getFreePsram() : 0, ESP.getFreeHeap());
    uint32_t qbytes = g_psram ? DM_TX_MAX_BYTES : 64 * 1024;
    if (!g_psram && g_mode == 1) {
        Serial.println("[cam] BITPLANE mode needs PSRAM - falling back to JPEG");
        g_mode = 0;
    }
    g_session = (uint8_t)(esp_random() % 255 + 1);
    txq.begin(DM_NODE_ID, g_session, DM_STREAM_ID, qbytes, DM_TX_MAX_OBJECTS);
    g_camera_ok = camera_init();

    g_ctlq = xQueueCreate(16, sizeof(CtlMsg));
    NimBLEDevice::init(DM_DEVICE_NAME);
    NimBLEDevice::setMTU(MVE_PREFERRED_MTU);
    NimBLEDevice::setPower(ESP_PWR_LVL_P9);
    NimBLEServer *srv = NimBLEDevice::createServer();
    srv->setCallbacks(new ServerCB());
    NimBLEService *svc = srv->createService(MVE_SERVICE_UUID);
    g_data = svc->createCharacteristic(MVE_DATA_CHAR_UUID, NIMBLE_PROPERTY::NOTIFY);
    g_data->setCallbacks(new DataCB());
    NimBLECharacteristic *ctl =
        svc->createCharacteristic(MVE_CONTROL_CHAR_UUID, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
    ctl->setCallbacks(new CtlCB());
    g_status = svc->createCharacteristic(MVE_STATUS_CHAR_UUID, NIMBLE_PROPERTY::READ);
    g_status->setValue(FW_VERSION);
    svc->start();
    NimBLEAdvertising *adv = NimBLEDevice::getAdvertising();
    adv->addServiceUUID(MVE_SERVICE_UUID);
    adv->setScanResponse(true); /* device name goes in the scan response */
    adv->start();
    Serial.printf("[ble] advertising as %s session %u\n", DM_DEVICE_NAME, g_session);
}

void loop() {
    static uint32_t last_cap = 0, last_status = 0, last_tick = 0, last_bps = 0, last_tx_us = 0;
    static uint32_t last_acked = 0;
    static uint8_t pkt[MVE_HEADER_SIZE + MVE_MAX_PAYLOAD + MVE_TRAILER_SIZE];
    uint32_t now = millis();
    serial_commands();
    CtlMsg m;
    while (xQueueReceive(g_ctlq, &m, 0) == pdTRUE) handle_control(m, now);
    if (g_link_reset) {
        g_link_reset = false;
        txq.reset_link();
    }
    static uint16_t fitted_mtu = 0;
    if (g_connected && g_mtu != fitted_mtu && current_payload() > 0) {
        fitted_mtu = g_mtu;
        txq.refit((uint16_t)current_payload());
    }
    if (g_camera_ok && now - last_cap >= g_interval_ms) {
        last_cap = now;
        capture_and_queue(now);
    }
    if (now - last_tick >= 50) {
        last_tick = now;
        txq.tick(now);
        if (txq.stats.acked != last_acked && now - txq.last_nack_ms > 2000) {
            /* additive decrease of the delay while ACKs flow without NACKs */
            g_tx_delay_us = g_tx_delay_us > DM_TX_DELAY_MIN_US + 250 ? g_tx_delay_us - 250 : DM_TX_DELAY_MIN_US;
            if (g_quality > g_quality_cfg && !txq.nearly_full()) g_quality--;
        }
        last_acked = txq.stats.acked;
    }
    if (g_connected && g_subscribed && micros() - last_tx_us >= g_tx_delay_us) {
        int n = txq.next_packet(pkt, sizeof pkt, now);
        if (n > 0) {
            if (n <= g_mtu - MVE_ATT_OVERHEAD) {
                g_data->setValue(pkt, (size_t)n);
                g_data->notify();
                g_bytes_window += (uint32_t)n;
            }
            last_tx_us = micros();
        }
    }
    if (now - last_bps >= 1000) {
        g_bps = g_bytes_window * 1000 / (now - last_bps);
        g_bytes_window = 0;
        last_bps = now;
    }
    if (now - last_status >= DM_STATUS_INTERVAL_MS) {
        last_status = now;
        send_status();
    }
    delay(1);
}
