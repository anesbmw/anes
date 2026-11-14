/*
 * ESP32 + MCP2515 (HW-184) CAN sniffer — SavvyCAN compatible (GVRET protocol)
 *
 * - MCP2515 is put in LISTEN-ONLY mode: it never transmits, never ACKs,
 *   never sends error frames. Safe to connect to a car bus.
 * - Uses RX buffer rollover (BUKT) + a dedicated polling task on core 0
 *   so frames are pulled out of the MCP2515 as fast as possible.
 * - Text mode (Arduino Serial Monitor, 1000000 baud) for testing:
 *       a = auto-detect bus speed     s = show statistics
 *       1 = 125k  2 = 250k  5 = 500k  0 = 1000k  p = pause/resume printing
 * - Binary GVRET mode is entered automatically when SavvyCAN connects.
 *
 * Wiring (through a BSS138 4-channel level shifter, LV = 3.3V side, HV = 5V side):
 *   ESP32 3V3  -> LV          ESP32 VIN(5V) -> HV and MCP2515 VCC
 *   ESP32 GND  -> GND (both sides) and MCP2515 GND
 *   GPIO18 -> LV1 / HV1 -> SCK
 *   GPIO23 -> LV2 / HV2 -> SI
 *   GPIO19 <- LV3 / HV3 <- SO
 *   GPIO5  -> LV4 / HV4 -> CS
 *   INT is NOT needed (the firmware polls the chip).
 */

#include <Arduino.h>
#include <SPI.h>

// ---------------------------------------------------------------- settings
#define MCP_CRYSTAL_MHZ   8          // crystal on the module: 8 (8.000) or 16 (16.000)
#define SPI_HZ            1000000    // BSS138 level shifters are slow; try 2000000 later
#define DEFAULT_SPEED     500000     // starting CAN speed
#define SERIAL_BAUD       1000000

#define PIN_SCK   18
#define PIN_MISO  19
#define PIN_MOSI  23
#define PIN_CS    5
#define PIN_LED   2

#define FW_BUILD  1

// ------------------------------------------------------------ MCP2515 regs
#define INS_RESET        0xC0
#define INS_READ         0x03
#define INS_WRITE        0x02
#define INS_BITMOD       0x05
#define INS_READ_STATUS  0xA0
#define INS_READ_RXB0    0x90
#define INS_READ_RXB1    0x94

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

#define MODE_CONFIG  0x80
#define MODE_LISTEN  0x60

// ------------------------------------------------------------------ types
struct CanFrame {
  uint32_t ts;
  uint32_t id;
  bool     ext;
  uint8_t  len;
  uint8_t  data[8];
};

// --------------------------------------------------------------- globals
static SPIClass   spi(VSPI);
static SPISettings spiCfg(SPI_HZ, MSBFIRST, SPI_MODE0);
static QueueHandle_t rxQueue;

static volatile uint32_t curSpeed      = DEFAULT_SPEED;
static volatile uint32_t reqSpeed      = 0;      // set by serial side, applied by CAN task
static volatile bool     busEnabled    = true;
static volatile bool     reqAutobaud   = false;
static volatile uint32_t statFrames    = 0;
static volatile uint32_t statHwOverrun = 0;      // lost inside MCP2515
static volatile uint32_t statQOverrun  = 0;      // lost in ESP32 queue
static volatile uint32_t statErrors    = 0;      // MERRF (bad bits / wrong speed)

static bool binaryMode = false;
static bool textPaused = false;

// ============================================================ SPI helpers
static inline void csLow()  { digitalWrite(PIN_CS, LOW); }
static inline void csHigh() { digitalWrite(PIN_CS, HIGH); }

static void mcpReset() {
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(INS_RESET);
  csHigh(); spi.endTransaction();
  delay(10);
}

static uint8_t mcpRead(uint8_t reg) {
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(INS_READ); spi.transfer(reg);
  uint8_t v = spi.transfer(0);
  csHigh(); spi.endTransaction();
  return v;
}

static void mcpWrite(uint8_t reg, uint8_t val) {
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(INS_WRITE); spi.transfer(reg); spi.transfer(val);
  csHigh(); spi.endTransaction();
}

static void mcpBitMod(uint8_t reg, uint8_t mask, uint8_t val) {
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(INS_BITMOD); spi.transfer(reg); spi.transfer(mask); spi.transfer(val);
  csHigh(); spi.endTransaction();
}

static uint8_t mcpStatus() {
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(INS_READ_STATUS);
  uint8_t v = spi.transfer(0);
  csHigh(); spi.endTransaction();
  return v;
}

static bool mcpSetMode(uint8_t mode) {
  mcpBitMod(REG_CANCTRL, 0xE0, mode);
  for (int i = 0; i < 50; i++) {
    if ((mcpRead(REG_CANSTAT) & 0xE0) == mode) return true;
    delay(1);
  }
  return false;
}

// Bit timing tables: sample point ~75-81% (automotive style), SJW = 2 TQ.
// Check: 1(sync) + PRSEG + PS1 + PS2 = TQ per bit, PS2 >= 2.
static bool timingFor(uint32_t speed, uint8_t &c1, uint8_t &c2, uint8_t &c3) {
#if MCP_CRYSTAL_MHZ == 8
  switch (speed) {                                                     // TQ = 2*(BRP+1)/8MHz
    case 500000:  c1 = 0x40; c2 = 0x91; c3 = 0x01; return true;       // 1+2+3+2 = 8  (75%)
    case 250000:  c1 = 0x40; c2 = 0xB4; c3 = 0x02; return true;       // 1+5+7+3 = 16 (81%)
    case 125000:  c1 = 0x41; c2 = 0xB4; c3 = 0x02; return true;       // 1+5+7+3 = 16 (81%)
    case 100000:  c1 = 0x41; c2 = 0xBE; c3 = 0x03; return true;       // 1+7+8+4 = 20 (80%)
    // 1000k is not possible within spec with an 8 MHz crystal
  }
#else
  switch (speed) {                                                     // TQ = 2*(BRP+1)/16MHz
    case 1000000: c1 = 0x40; c2 = 0x91; c3 = 0x01; return true;       // 1+2+3+2 = 8  (75%)
    case 500000:  c1 = 0x40; c2 = 0xB4; c3 = 0x02; return true;       // 1+5+7+3 = 16 (81%)
    case 250000:  c1 = 0x41; c2 = 0xB4; c3 = 0x02; return true;
    case 125000:  c1 = 0x43; c2 = 0xB4; c3 = 0x02; return true;
    case 100000:  c1 = 0x43; c2 = 0xBE; c3 = 0x03; return true;       // 1+7+8+4 = 20 (80%)
  }
#endif
  return false;
}

// Configure chip: listen-only, receive everything, rollover RXB0 -> RXB1
static bool mcpBegin(uint32_t speed) {
  uint8_t c1, c2, c3;
  if (!timingFor(speed, c1, c2, c3)) return false;
  mcpReset();
  if (!mcpSetMode(MODE_CONFIG)) return false;
  mcpWrite(REG_CNF1, c1);
  mcpWrite(REG_CNF2, c2);
  mcpWrite(REG_CNF3, c3);
  mcpWrite(REG_RXB0CTRL, 0x60 | 0x04);   // RXM=11 (any msg), BUKT rollover
  mcpWrite(REG_RXB1CTRL, 0x60);          // RXM=11 (any msg)
  mcpWrite(REG_CANINTE, 0x83);           // RX0IE, RX1IE, MERRE (flags only, INT pin unused)
  mcpWrite(REG_CANINTF, 0x00);
  mcpWrite(REG_EFLG, 0x00);
  return mcpSetMode(MODE_LISTEN);
}

static void readRxBuffer(uint8_t ins, CanFrame &f) {
  uint8_t b[13];
  spi.beginTransaction(spiCfg); csLow();
  spi.transfer(ins);
  for (int i = 0; i < 13; i++) b[i] = spi.transfer(0);
  csHigh(); spi.endTransaction();           // raising CS clears RXnIF automatically

  f.ts  = micros();
  f.ext = b[1] & 0x08;
  if (f.ext) {
    f.id = ((uint32_t)b[0] << 21) | ((uint32_t)(b[1] & 0xE0) << 13) |
           ((uint32_t)(b[1] & 0x03) << 16) | ((uint32_t)b[2] << 8) | b[3];
  } else {
    f.id = ((uint32_t)b[0] << 3) | (b[1] >> 5);
  }
  f.len = b[4] & 0x0F;
  if (f.len > 8) f.len = 8;
  memcpy(f.data, &b[5], 8);
}

// ============================================================== CAN task
static void autobaud() {
  const uint32_t speeds[] = {500000, 250000, 125000, 1000000, 100000};
  uint32_t found = 0;
  for (uint32_t s : speeds) {
    if (!mcpBegin(s)) continue;
    uint32_t ok = 0, err = 0, t0 = millis();
    while (millis() - t0 < 400) {
      uint8_t st = mcpStatus();
      CanFrame f;
      if (st & 0x01) { readRxBuffer(INS_READ_RXB0, f); ok++; }
      if (st & 0x02) { readRxBuffer(INS_READ_RXB1, f); ok++; }
      uint8_t intf = mcpRead(REG_CANINTF);
      if (intf & 0x80) { err++; mcpBitMod(REG_CANINTF, 0x80, 0x00); }
    }
    if (!binaryMode)
      Serial.printf("  %7lu bps: %lu frames, %lu errors\n", (unsigned long)s,
                    (unsigned long)ok, (unsigned long)err);
    if (ok > 5 && err == 0 && !found) found = s;
  }
  if (found) curSpeed = found;
  mcpBegin(curSpeed);
  if (!binaryMode) {
    if (found) Serial.printf(">> Bus speed detected: %lu bps\n", (unsigned long)found);
    else       Serial.println(">> No clean traffic found (check wiring / ignition ON / maybe CAN-FD)");
  }
}

static void canTask(void *) {
  uint32_t lastCheck = 0;
  for (;;) {
    if (reqAutobaud) { reqAutobaud = false; autobaud(); }
    if (reqSpeed)    { uint32_t s = reqSpeed; reqSpeed = 0;
                       if (mcpBegin(s)) curSpeed = s;
                       else { mcpBegin(curSpeed);
                              if (!binaryMode) Serial.println("speed not supported with this crystal"); } }

    if (!busEnabled) { vTaskDelay(10); continue; }

    uint8_t st = mcpStatus();
    if (st & 0x03) {
      CanFrame f;
      if (st & 0x01) {
        readRxBuffer(INS_READ_RXB0, f); statFrames++;
        if (xQueueSend(rxQueue, &f, 0) != pdTRUE) statQOverrun++;
      }
      if (st & 0x02) {
        readRxBuffer(INS_READ_RXB1, f); statFrames++;
        if (xQueueSend(rxQueue, &f, 0) != pdTRUE) statQOverrun++;
      }
    }

    uint32_t now = millis();
    if (now - lastCheck >= 20) {             // check error flags every 20 ms
      lastCheck = now;
      uint8_t eflg = mcpRead(REG_EFLG);
      if (eflg & 0xC0) { statHwOverrun++; mcpBitMod(REG_EFLG, 0xC0, 0x00); }
      uint8_t intf = mcpRead(REG_CANINTF);
      if (intf & 0x80) { statErrors++; mcpBitMod(REG_CANINTF, 0x80, 0x00); }
      vTaskDelay(1);                         // keep the watchdog happy
    }
  }
}

// ======================================================= GVRET protocol
enum GvState { GV_IDLE, GV_CMD, GV_BUILD_FRAME, GV_SKIP };
static GvState  gvState = GV_IDLE;
static int      gvStep  = 0;
static int      gvNeed  = 0;      // bytes to skip / frame length
static uint8_t  gvBuf[16];

static void wr32(uint8_t *p, uint32_t v) {
  p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24;
}

static void gvSendFrame(const CanFrame &f) {
  uint8_t b[20];
  b[0] = 0xF1; b[1] = 0x00;
  wr32(&b[2], f.ts);
  wr32(&b[6], f.id | (f.ext ? 0x80000000UL : 0));
  b[10] = f.len;                      // bus 0 in upper nibble
  memcpy(&b[11], f.data, f.len);
  b[11 + f.len] = 0;                  // checksum (unused)
  Serial.write(b, 12 + f.len);
}

static void gvCommand(uint8_t cmd) {
  uint8_t b[24];
  switch (cmd) {
    case 0x00: gvState = GV_BUILD_FRAME; gvStep = 0; return;   // host TX frame (ignored)
    case 0x01: b[0] = 0xF1; b[1] = 0x01; wr32(&b[2], micros()); Serial.write(b, 6); break;
    case 0x02: b[0] = 0xF1; b[1] = 0x02; b[2] = 0; b[3] = 0; Serial.write(b, 4); break;
    case 0x03: memset(b, 0, 12); b[0] = 0xF1; b[1] = 0x03; Serial.write(b, 12); break;
    case 0x04: gvState = GV_SKIP; gvNeed = 1;  return;
    case 0x05: gvState = GV_SKIP; gvNeed = 8;  gvStep = 0; gvBuf[15] = 0x05; return;
    case 0x06:
      b[0] = 0xF1; b[1] = 0x06;
      b[2] = (busEnabled ? 1 : 0) | (1 << 4);          // enabled + listen-only
      wr32(&b[3], curSpeed);
      b[7] = 0; wr32(&b[8], 0);                        // bus 1 not present
      Serial.write(b, 12); break;
    case 0x07:
      b[0] = 0xF1; b[1] = 0x07; b[2] = FW_BUILD & 0xFF; b[3] = FW_BUILD >> 8;
      b[4] = 0x20; b[5] = 0; b[6] = 0; b[7] = 0;
      Serial.write(b, 8); break;
    case 0x08: gvState = GV_SKIP; gvNeed = 1;  return;
    case 0x09: b[0] = 0xF1; b[1] = 0x09; b[2] = 0xDE; b[3] = 0xAD; Serial.write(b, 4); break;
    case 0x0A: gvState = GV_SKIP; gvNeed = 1;  return;
    case 0x0B: gvState = GV_BUILD_FRAME; gvStep = 0; return;
    case 0x0C: b[0] = 0xF1; b[1] = 0x0C; b[2] = 1; Serial.write(b, 3); break;
    case 0x0D: memset(b, 0, 17); b[0] = 0xF1; b[1] = 0x0D; Serial.write(b, 17); break;
    case 0x0E: gvState = GV_SKIP; gvNeed = 12; return;
    default: break;
  }
  gvState = GV_IDLE;
}

static void gvApplyBusConfig() {           // payload of 0xF1 0x05 in gvBuf[0..7]
  uint32_t v = gvBuf[0] | (gvBuf[1] << 8) | (gvBuf[2] << 16) | ((uint32_t)gvBuf[3] << 24);
  bool en = true;
  if (v & 0x80000000UL) { en = v & 0x40000000UL; v &= 0xFFFFF; }
  busEnabled = en;
  if (v && v != curSpeed) reqSpeed = v;    // listen-only is always forced
}

static void gvByte(uint8_t c) {
  switch (gvState) {
    case GV_IDLE:
      if (c == 0xF1) gvState = GV_CMD;
      break;
    case GV_CMD:
      gvCommand(c);
      break;
    case GV_BUILD_FRAME:                   // id(4) bus(1) len(1) data(len) chk(1)
      if (gvStep == 5) { gvNeed = c & 0x0F; if (gvNeed > 8) gvNeed = 8; }
      if (gvStep >= 5 && gvStep >= 6 + gvNeed) { gvState = GV_IDLE; gvStep = 0; break; }
      gvStep++;
      break;
    case GV_SKIP:
      if (gvBuf[15] == 0x05 && gvStep < 8) gvBuf[gvStep] = c;
      gvStep++;
      if (--gvNeed <= 0) {
        if (gvBuf[15] == 0x05) gvApplyBusConfig();
        gvBuf[15] = 0; gvStep = 0; gvState = GV_IDLE;
      }
      break;
  }
}

// ============================================================ text mode
static void printStats() {
  Serial.printf("speed=%lu  frames=%lu  lost_in_chip=%lu  lost_in_queue=%lu  bus_errors=%lu  TEC=%u REC=%u\n",
                (unsigned long)curSpeed, (unsigned long)statFrames,
                (unsigned long)statHwOverrun, (unsigned long)statQOverrun,
                (unsigned long)statErrors, mcpRead(REG_TEC), mcpRead(REG_REC));
}

static void textCommand(char c) {
  switch (c) {
    case 'a': Serial.println("Auto-detecting bus speed..."); reqAutobaud = true; break;
    case 's': printStats(); break;
    case 'p': textPaused = !textPaused; Serial.println(textPaused ? "paused" : "resumed"); break;
    case '1': reqSpeed = 125000;  Serial.println("-> 125k"); break;
    case '2': reqSpeed = 250000;  Serial.println("-> 250k"); break;
    case '5': reqSpeed = 500000;  Serial.println("-> 500k"); break;
    case '0': reqSpeed = 1000000; Serial.println("-> 1000k"); break;
  }
}

static void textPrintFrame(const CanFrame &f) {
  char line[64];
  int n = snprintf(line, sizeof(line), "%10lu  %s%08lX  [%u] ",
                   (unsigned long)f.ts, f.ext ? "X " : "S ",
                   (unsigned long)f.id, f.len);
  for (int i = 0; i < f.len; i++) n += snprintf(line + n, sizeof(line) - n, "%02X ", f.data[i]);
  Serial.println(line);
}

// ============================================================ setup/loop
void setup() {
  Serial.setRxBufferSize(1024);
  Serial.setTxBufferSize(8192);
  Serial.begin(SERIAL_BAUD);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_CS, OUTPUT); csHigh();
  spi.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_CS);

  delay(300);
  Serial.println();
  Serial.println("=== ESP32 + MCP2515 CAN sniffer (listen-only) ===");

  // simple SPI sanity check: CANSTAT after reset must be in config mode (0x80)
  mcpReset();
  uint8_t st = mcpRead(REG_CANSTAT);
  Serial.printf("MCP2515 CANSTAT after reset = 0x%02X  %s\n", st,
                (st & 0xE0) == 0x80 ? "(OK - chip found)" : "(ERROR - check SPI wiring / level shifter / 5V)");

  if (mcpBegin(curSpeed)) Serial.printf("Listening at %lu bps. Commands: a s p 1 2 5 0\n", (unsigned long)curSpeed);
  else                    Serial.println("MCP2515 init FAILED");

  rxQueue = xQueueCreate(1024, sizeof(CanFrame));
  xTaskCreatePinnedToCore(canTask, "can", 4096, nullptr, 5, nullptr, 0);
}

void loop() {
  // ---- input from PC
  while (Serial.available()) {
    uint8_t c = Serial.read();
    if (!binaryMode && c == 0xE7) {        // SavvyCAN connects with 0xE7 0xE7
      binaryMode = true; gvState = GV_IDLE;
      continue;
    }
    if (binaryMode) {
      if (c == 0xE7 && gvState == GV_IDLE) continue;   // repeated "enter binary" bytes
      gvByte(c);
    }
    else textCommand((char)c);
  }

  // ---- frames to PC
  CanFrame f;
  int n = 0;
  while (n < 64 && xQueueReceive(rxQueue, &f, 0) == pdTRUE) {
    if (binaryMode) gvSendFrame(f);
    else if (!textPaused) textPrintFrame(f);
    n++;
  }
  if (n) digitalWrite(PIN_LED, !digitalRead(PIN_LED));
  else   delay(1);
}
