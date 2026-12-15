/*
 * ESP32-CAM board profiles (camera GPIO maps).
 *
 * VERIFICATION STATUS
 *   DM_BOARD_AI_THINKER : pin map published in Espressif's esp32-camera / arduino-esp32
 *                         CameraWebServer example (camera_pins.h, CAMERA_MODEL_AI_THINKER).
 *                         NOT yet verified against the physical board in this project.
 *                         Most "ESP32-CAM" boards sold with an MB programmer use this map,
 *                         but clones differ. Verify by: boot log shows "camera init OK" and a
 *                         sensor PID, and a captured JPEG decodes.
 *   DM_BOARD_CUSTOM     : you supply every pin in include/board_custom.h (no defaults; the
 *                         build fails until you do - deliberately, so no pin map is guessed).
 *
 * The camera ribbon marking "DC-5M21-5640-8-03-V1" suggests (but does not prove) an OV5640
 * module. The firmware reads the sensor PID at runtime and reports it; it does not assume
 * OV2640 or OV5640.
 */
#ifndef BOARD_PROFILES_H
#define BOARD_PROFILES_H

#if defined(DM_BOARD_AI_THINKER)
#define DM_BOARD_NAME "AI_THINKER (published map, unverified on this hardware)"
#define CAM_PIN_PWDN 32
#define CAM_PIN_RESET -1
#define CAM_PIN_XCLK 0
#define CAM_PIN_SIOD 26
#define CAM_PIN_SIOC 27
#define CAM_PIN_D7 35
#define CAM_PIN_D6 34
#define CAM_PIN_D5 39
#define CAM_PIN_D4 36
#define CAM_PIN_D3 21
#define CAM_PIN_D2 19
#define CAM_PIN_D1 18
#define CAM_PIN_D0 5
#define CAM_PIN_VSYNC 25
#define CAM_PIN_HREF 23
#define CAM_PIN_PCLK 22
#define DM_FLASH_LED_PIN 4 /* high-current white LED; firmware keeps it OFF */

#elif defined(DM_BOARD_CUSTOM)
#include "board_custom.h"
#define DM_BOARD_NAME "CUSTOM (user supplied)"
#if !defined(CAM_PIN_PWDN) || !defined(CAM_PIN_XCLK) || !defined(CAM_PIN_SIOD) || !defined(CAM_PIN_PCLK)
#error "DM_BOARD_CUSTOM: define all CAM_PIN_* in include/board_custom.h (see board_custom.example.h)"
#endif

#else
#error "No board profile selected: set board_profile in config.json (build.sh) or -DDM_BOARD_..."
#endif

#endif /* BOARD_PROFILES_H */
