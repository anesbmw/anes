/*
 * esp32_mcp2515_gvret.ino
 * ESP32 (WROOM-32) + MCP2515 (8 MHz crystal, TJA1050) CAN sniffer.
 *
 *  - MCP2515 ALWAYS in LISTEN-ONLY mode: never transmits, never ACKs.
 *  - RX rollover (BUKT), polling task on core 0, 1024-frame queue.
 *  - Text mode in Serial Monitor (1000000 baud), auto-switches to
 *    GVRET binary protocol when SavvyCAN connects (sends 0xE7).
 *  - GVRET "send frame" commands are parsed and DROPPED (nothing is sent).
 *
 * Wiring (through BSS138 level shifter):
 *   GPIO18 -> SCK, GPIO23 -> SI, GPIO19 <- SO, GPIO5 -> CS, INT not used.
 *
 * Board: "ESP32 Dev Module" (esp32 by Espressif). No extra libraries needed.
 *
 * Text commands:
 *   a = auto-detect bitrate     s = statistics      p = pause/resume printing
 *   5 = 500k  2 = 250k  1 = 125k  0 = 100k          h = help
 */

#include <Arduino.h>
#include <SPI.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

// ---------------- Pins / config ----------------
#define PIN_SCK      18
#define PIN_MISO     19
#define PIN_MOSI     23
#define PIN_CS       5
#define SPI_HZ       1000000UL      // 1 MHz because of the BSS138 level shifter
#define SERIAL_BAUD  1000000UL
#define QUEUE_LEN    1024

// ---------------- MCP2515 ----------------
#define INS_RESET       0xC0
#define INS_READ        0x03
#define INS_WRITE       0x02
#define INS_BITMOD      0x05
#define INS_READ_STATUS 0xA0
#define INS_READ_RXB0   0x90
#define INS_READ_RXB1   0x94

#define REG_CANSTAT  0x0E
#define REG_CANCTRL  0x0F
#define REG_TEC      0x1C
#define REG_REC      0x1D
#define REG_CNF3     0x28
#define REG_CNF2     0x29
#define REG_CNF1     0x2A
#define REG_CANINTE  0x2B
#define REG_CANINTF  0x2C
#define REG_EFLG     0x2D
#define REG_RXB0CTRL 0x60
#define REG_RXB1CTRL 0x70

#define MODE_MASK    0xE0
#define MODE_CONFIG  0x80
#define MODE_LISTEN  0x60

// Bit timing for 8 MHz crystal (Tosc = 125 ns, TQ = 2*(BRP+1)*Tosc), SJW = 2
struct Rate { uint32_t bps; uint8_t cnf1, cnf2, cnf3; const char *note; };
static const Rate RATES[] = {
  {500000, 0x40, 0x91, 0x01, " 8TQ  sample 75.0%"},   // BRP0: 1+2+3+2
  {250000, 0x40, 0xB4, 0x02, "16TQ  sample 81.3%"},   // BRP0: 1+5+7+3
  {125000, 0x41, 0xB4, 0x02, "16TQ  sample 81.3%"},   // BRP1: 1+5+7+3
  {100000, 0x41, 0xBE, 0x03, "20TQ  sample 80.0%"},   // BRP1: 1+7+8+4
};
static const int NUM_RATES = sizeof(RATES) / sizeof(RATES[0]);

struct CanFrame {
  uint32_t ts_us;
  uint32_t id;
  uint8_t  len;
  uint8_t  ext;
  uint8_t  rtr;
  uint8_t  data[8];
};

static SPISettings spiSet(SPI_HZ, MSBFIRST, SPI_MODE0);
static QueueHandle_t rxQueue = nullptr;

// ---------------- Shared state ----------------
static volatile int      curRate      = 0;
static volatile int      reqRate      = -1;
static volatile bool     reqAuto      = false;
static volatile bool     autoDone     = false;
static volatile bool     autoActive   = false;
static volatile bool     modeOk       = false;
static volatile uint32_t cntFrames    = 0;
static volatile uint32_t cntQueueDrop = 0;
static volatile uint32_t cntHwOvf     = 0;
static volatile uint32_t cntErr       = 0;
static volatile uint8_t  regTEC = 0, regREC = 0, regEFLG = 0, regSTAT = 0;
static uint32_t autoFrames[NUM_RATES];
static uint32_t autoErrs[NUM_RATES];
static int      autoBest = -1;

static bool binaryMode = false;
static bool printing   = true;

// ---------------- Low level SPI ----------------
static inline void csLow()  { digitalWrite(PIN_CS, LOW); }
static inline void csHigh() { digitalWrite(PIN_CS, HIGH); }

static void mcpReset() {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(INS_RESET);
  csHigh(); SPI.endTransaction();
  delay(10);
}
static uint8_t mcpRead(uint8_t reg) {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(INS_READ); SPI.transfer(reg);
  uint8_t v = SPI.transfer(0x00);
  csHigh(); SPI.endTransaction();
  return v;
}
static void mcpWrite(uint8_t reg, uint8_t v) {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(INS_WRITE); SPI.transfer(reg); SPI.transfer(v);
  csHigh(); SPI.endTransaction();
}
static void mcpBitMod(uint8_t reg, uint8_t mask, uint8_t v) {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(INS_BITMOD); SPI.transfer(reg); SPI.transfer(mask); SPI.transfer(v);
  csHigh(); SPI.endTransaction();
}
static uint8_t mcpStatus() {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(INS_READ_STATUS);
  uint8_t v = SPI.transfer(0x00);
  csHigh(); SPI.endTransaction();
  return v;
}
// Reads SIDH..D7 (13 bytes). Raising CS clears the matching RXnIF.
static void mcpReadRx(uint8_t ins, uint8_t *b) {
  SPI.beginTransaction(spiSet); csLow();
  SPI.transfer(ins);
  for (int i = 0; i < 13; i++) b[i] = SPI.transfer(0x00);
  csHigh(); SPI.endTransaction();
}

static bool mcpSetMode(uint8_t mode) {
  mcpBitMod(REG_CANCTRL, MODE_MASK, mode);
  uint32_t t0 = millis();
  while (millis() - t0 < 50) {
    if ((mcpRead(REG_CANSTAT) & MODE_MASK) == mode) return true;
    delay(1);
  }
  return false;
}

// Configure bitrate and enter LISTEN-ONLY. There is no code path to any TX mode.
static bool applyRate(int idx) {
  if (idx < 0 || idx >= NUM_RATES) return false;
  mcpSetMode(MODE_CONFIG);
  mcpWrite(REG_CNF1, RATES[idx].cnf1);
  mcpWrite(REG_CNF2, RATES[idx].cnf2);
  mcpWrite(REG_CNF3, RATES[idx].cnf3);
  mcpWrite(REG_RXB0CTRL, 0x64);     // RXM=11 (accept all) + BUKT rollover
  mcpWrite(REG_RXB1CTRL, 0x60);     // RXM=11 (accept all)
  mcpWrite(REG_CANINTE, 0xA3);      // MERRE, ERRIE, RX1IE, RX0IE (flags only, INT unused)
  mcpWrite(REG_CANINTF, 0x00);
  mcpBitMod(REG_EFLG, 0xC0, 0x00);
  bool ok = mcpSetMode(MODE_LISTEN);
  curRate = idx;
  modeOk = ok;
  return ok;
}

// ---------------- RX / diagnostics ----------------
static void readFrame(uint8_t ins) {
  uint8_t b[13];
  uint32_t ts = micros();
  mcpReadRx(ins, b);
  CanFrame f;
  f.ts_us = ts;
  f.ext = (b[1] & 0x08) ? 1 : 0;
  if (f.ext) {
    f.id = ((uint32_t)b[0] << 21) | ((uint32_t)(b[1] & 0xE0) << 13) |
           ((uint32_t)(b[1] & 0x03) << 16) | ((uint32_t)b[2] << 8) | b[3];
    f.rtr = (b[4] & 0x40) ? 1 : 0;
  } else {
    f.id = ((uint32_t)b[0] << 3) | (b[1] >> 5);
    f.rtr = (b[1] & 0x10) ? 1 : 0;
  }
  f.len = b[4] & 0x0F;
  if (f.len > 8) f.len = 8;
  memcpy(f.data, &b[5], 8);
  cntFrames++;
  if (autoActive) return;
  if (xQueueSend(rxQueue, &f, 0) != pdTRUE) cntQueueDrop++;
}

static void diag() {
  uint8_t intf = mcpRead(REG_CANINTF);
  if (intf & 0x80) cntErr++;                       // MERRF: bus/message error seen
  if (intf & 0xA0) mcpBitMod(REG_CANINTF, 0xA0, 0x00);
  uint8_t e = mcpRead(REG_EFLG);
  if (e & 0xC0) {                                  // RX0OVR / RX1OVR: frame lost in chip
    if (e & 0x40) cntHwOvf++;
    if (e & 0x80) cntHwOvf++;
    mcpBitMod(REG_EFLG, 0xC0, 0x00);
  }
  regEFLG = e;
  regTEC  = mcpRead(REG_TEC);
  regREC  = mcpRead(REG_REC);
  regSTAT = mcpRead(REG_CANSTAT);
}

static void pollOnce(uint32_t &lastDiagUs) {
  uint8_t st = mcpStatus();
  if (st & 0x01) readFrame(INS_READ_RXB0);         // RXB0 is the older one with BUKT
  if (st & 0x02) readFrame(INS_READ_RXB1);
  if (!(st & 0x03)) {
    uint32_t now = micros();
    if (now - lastDiagUs >= 5000) { lastDiagUs = now; diag(); }
  }
}

static void doAutobaud() {
  autoActive = true;
  autoBest = -1;
  uint32_t bestFrames = 0;
  for (int i = 0; i < NUM_RATES; i++) {
    applyRate(i);
    uint32_t f0 = cntFrames, e0 = cntErr, lastD = micros();
    uint32_t t0 = millis();
    while (millis() - t0 < 800) pollOnce(lastD);
    autoFrames[i] = cntFrames - f0;
    autoErrs[i]   = cntErr - e0;
    bool clean = autoFrames[i] > 0 && autoErrs[i] == 0;
    if (clean && autoFrames[i] > bestFrames) { bestFrames = autoFrames[i]; autoBest = i; }
  }
  if (autoBest < 0) {                              // nothing clean: pick most frames
    for (int i = 0; i < NUM_RATES; i++)
      if (autoFrames[i] > bestFrames) { bestFrames = autoFrames[i]; autoBest = i; }
  }
  applyRate(autoBest >= 0 ? autoBest : 0);
  autoActive = false;
}

static void pollTask(void *) {
  uint32_t lastDiagUs = micros();
  for (;;) {
    if (reqRate >= 0) { int r = reqRate; reqRate = -1; applyRate(r); }
    if (reqAuto) { doAutobaud(); reqAuto = false; autoDone = true; }
    pollOnce(lastDiagUs);
  }
}

// ---------------- Text mode ----------------
static void printHelp() {
  Serial.println(F("Commands: a=autobaud  s=stats  p=pause/resume  5=500k 2=250k 1=125k 0=100k  h=help"));
  Serial.println(F("SavvyCAN: Connection -> Serial Connection (GVRET). Mode is LISTEN-ONLY."));
}

static void printStats() {
  uint8_t m = regSTAT & MODE_MASK;
  Serial.println(F("---------------- STATS ----------------"));
  Serial.printf("Bitrate      : %lu  (%s)\n", (unsigned long)RATES[curRate].bps, RATES[curRate].note);
  Serial.printf("Mode         : %s (CANSTAT=0x%02X)\n", m == MODE_LISTEN ? "LISTEN-ONLY" : "NOT LISTEN-ONLY!", regSTAT);
  Serial.printf("Frames       : %lu\n", (unsigned long)cntFrames);
  Serial.printf("Lost in chip : %lu   (RX overflow)\n", (unsigned long)cntHwOvf);
  Serial.printf("Lost in queue: %lu\n", (unsigned long)cntQueueDrop);
  Serial.printf("Error events : %lu\n", (unsigned long)cntErr);
  Serial.printf("TEC=%u  REC=%u  EFLG=0x%02X\n", regTEC, regREC, regEFLG);
  Serial.println(F("---------------------------------------"));
}

static void printFrameText(const CanFrame &f) {
  char line[96];
  int n = snprintf(line, sizeof(line), "%10.3f  %s%0*lX  [%u] ",
                   f.ts_us / 1000000.0, f.ext ? "x" : " ", f.ext ? 8 : 3,
                   (unsigned long)f.id, f.len);
  if (f.rtr) n += snprintf(line + n, sizeof(line) - n, " RTR");
  else for (int i = 0; i < f.len; i++) n += snprintf(line + n, sizeof(line) - n, " %02X", f.data[i]);
  Serial.println(line);
}

static void handleTextByte(uint8_t c) {
  switch (c) {
    case 0xE7: binaryMode = true; break;           // SavvyCAN connected
    case 'a': case 'A':
      Serial.println(F("Autobaud: testing 500k/250k/125k/100k (~3 s)...")); reqAuto = true; break;
    case 's': case 'S': printStats(); break;
    case 'p': case 'P': printing = !printing; Serial.println(printing ? F("Printing ON") : F("Printing PAUSED")); break;
    case '5': reqRate = 0; Serial.println(F("-> 500k listen-only")); break;
    case '2': reqRate = 1; Serial.println(F("-> 250k listen-only")); break;
    case '1': reqRate = 2; Serial.println(F("-> 125k listen-only")); break;
    case '0': reqRate = 3; Serial.println(F("-> 100k listen-only")); break;
    case 'h': case 'H': case '?': printHelp(); break;
    default: break;
  }
}

// ---------------- GVRET binary mode ----------------
enum { G_IDLE, G_CMD, G_DATA };
static int     gState = G_IDLE;
static uint8_t gCmd = 0;
static uint8_t gBuf[24];
static int     gPos = 0, gNeed = 0;

static void put32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static uint32_t get32(const uint8_t *p) { return p[0] | (p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }

static void gvretSendFrame(const CanFrame &f) {
  uint8_t b[20];
  int n = 0;
  b[n++] = 0xF1; b[n++] = 0x00;
  put32(&b[n], f.ts_us); n += 4;
  put32(&b[n], f.id | (f.ext ? 0x80000000UL : 0)); n += 4;
  b[n++] = f.len & 0x0F;                           // bus 0 in high nibble
  for (int i = 0; i < f.len; i++) b[n++] = f.data[i];
  b[n++] = 0;
  Serial.write(b, n);
}

static void gvretRespond(uint8_t cmd) {
  uint8_t b[24];
  int n = 0;
  b[n++] = 0xF1; b[n++] = cmd;
  switch (cmd) {
    case 0x01: put32(&b[n], micros()); n += 4; break;                 // time sync
    case 0x02: b[n++] = 0; b[n++] = 0; break;                          // digital inputs
    case 0x03: for (int i = 0; i < 15; i++) b[n++] = 0; break;         // analog inputs
    case 0x06:                                                         // bus params
      b[n++] = 0x01 | (1 << 4);                                        // enabled + listen-only
      put32(&b[n], RATES[curRate].bps); n += 4;
      b[n++] = 0; put32(&b[n], 0); n += 4;
      break;
    case 0x07: b[n++] = 0x9A; b[n++] = 0x01; b[n++] = 0x20; b[n++] = 0; b[n++] = 0; b[n++] = 0; break;
    case 0x09: b[n++] = 0xDE; b[n++] = 0xAD; break;                    // keepalive
    case 0x0C: b[n++] = 1; break;                                      // one bus
    case 0x0D: for (int i = 0; i < 15; i++) b[n++] = 0; break;         // no ext buses
    default: return;
  }
  Serial.write(b, n);
}

static void gvretProcess() {
  if (gCmd == 0x05 && gPos >= 8) {                 // SETUP_CANBUS: accept speed only
    uint32_t v = get32(gBuf);
    uint32_t spd = (v & 0x80000000UL) ? (v & 0xFFFFF) : v;
    for (int i = 0; i < NUM_RATES; i++)
      if (RATES[i].bps == spd && i != curRate) reqRate = i;
  }
  // 0x00 / 0x0B (transmit / echo frame): intentionally ignored. LISTEN-ONLY.
}

static void handleBinaryByte(uint8_t c) {
  switch (gState) {
    case G_IDLE:
      if (c == 0xF1) gState = G_CMD;
      break;
    case G_CMD:
      gCmd = c; gPos = 0; gNeed = 0;
      switch (c) {
        case 0x00: case 0x0B: gNeed = 6; break;
        case 0x04: case 0x08: case 0x0A: gNeed = 1; break;
        case 0x05: gNeed = 8; break;
        case 0x0E: gNeed = 12; break;
        default: gvretRespond(c); gState = G_IDLE; return;
      }
      gState = G_DATA;
      break;
    case G_DATA:
      if (gPos < (int)sizeof(gBuf)) gBuf[gPos] = c;
      gPos++;
      if ((gCmd == 0x00 || gCmd == 0x0B) && gPos == 6) {
        uint8_t l = gBuf[5] & 0x0F; if (l > 8) l = 8;
        gNeed = 6 + l + 1;                         // data + checksum
      }
      if (gPos >= gNeed) { gvretProcess(); gState = G_IDLE; }
      break;
  }
}

// ---------------- Setup / loop ----------------
static bool chipFound = false;

static bool checkChip() {
  mcpReset();
  uint8_t s = mcpRead(REG_CANSTAT);
  bool ok = (s & 0xEE) == 0x80;                     // config mode after reset
  Serial.printf("MCP2515 CANSTAT after reset = 0x%02X (%s)\n", s,
                ok ? "OK - chip found" : "FAIL - check wiring / power / level shifter");
  return ok;
}

void setup() {
  Serial.setRxBufferSize(1024);
  Serial.setTxBufferSize(4096);
  Serial.begin(SERIAL_BAUD);
  delay(300);
  pinMode(PIN_CS, OUTPUT); csHigh();
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_CS);

  Serial.println();
  Serial.println(F("=== ESP32 + MCP2515 GVRET sniffer (LISTEN-ONLY, 8 MHz xtal) ==="));
  chipFound = checkChip();
  while (!chipFound) { delay(2000); chipFound = checkChip(); }

  bool ok = applyRate(0);
  Serial.printf("Bitrate 500k, LISTEN-ONLY: %s\n", ok ? "OK" : "FAIL (mode change refused)");
  printHelp();

  rxQueue = xQueueCreate(QUEUE_LEN, sizeof(CanFrame));
  disableCore0WDT();                               // polling task never sleeps
  xTaskCreatePinnedToCore(pollTask, "canpoll", 4096, nullptr, 5, nullptr, 0);
}

void loop() {
  while (Serial.available()) {
    uint8_t c = Serial.read();
    if (binaryMode) handleBinaryByte(c); else handleTextByte(c);
  }

  if (autoDone && !binaryMode) {
    autoDone = false;
    for (int i = 0; i < NUM_RATES; i++)
      Serial.printf("  %6lu : frames=%lu errors=%lu\n", (unsigned long)RATES[i].bps,
                    (unsigned long)autoFrames[i], (unsigned long)autoErrs[i]);
    if (autoBest >= 0 && autoFrames[autoBest] > 0)
      Serial.printf("Autobaud -> %lu%s\n", (unsigned long)RATES[autoBest].bps,
                    autoErrs[autoBest] ? "  (WARNING: errors seen)" : "");
    else
      Serial.println(F("Autobaud: no traffic seen. Staying at 500k."));
  }

  CanFrame f;
  int budget = 64;
  while (budget-- > 0 && xQueueReceive(rxQueue, &f, 0) == pdTRUE) {
    if (binaryMode) gvretSendFrame(f);
    else if (printing) printFrameText(f);
  }
  if (budget > 0) delay(1);
}
