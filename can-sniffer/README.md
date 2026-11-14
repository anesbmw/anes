# كيت تسجيل CAN: ESP32 + MCP2515 (HW-184)

الفيرموير بالمجلد `esp32_mcp2515_gvret/` ويشتغل ويه برنامج **SavvyCAN**.
الـ MCP2515 يشتغل على وضع **Listen-Only**: يسمع بس، وما يرسل ولا يأثر على السيارة.

## القطع
- ESP32 DevKit (WROOM-32)
- MCP2515 HW-184 (كرستالة **8.000**)
- Logic Level Converter 4CH (BSS138)
- Breadboard + جمبرات
- كيبل OBD2 (راس الـ DB9 مقصوص)

## التوصيل

| ESP32 | المحوّل (LV) | المحوّل (HV) | MCP2515 |
|---|---|---|---|
| 3V3 | LV | — | — |
| VIN (5V) | — | HV | VCC |
| GND | GND | GND | GND |
| GPIO18 | LV1 | HV1 | SCK |
| GPIO23 | LV2 | HV2 | SI |
| GPIO19 | LV3 | HV3 | SO |
| GPIO5 | LV4 | HV4 | CS |
| — | — | — | INT ← ما يحتاج |

| MCP2515 | OBD2 |
|---|---|
| H | Pin 6 (CAN-H) |
| L | Pin 14 (CAN-L) |
| GND (من الـ breadboard) | Pin 5 (Signal GND) |

- شيل غطاء الجمبر **J1** (مقاومة 120 أوم).
- الكهرباء من USB اللابتوب فقط، ولا تشبك 12V السيارة.

## التنزيل
1. نزّل **Arduino IDE 2**.
2. افتح `File → Preferences` وضيف هذا الرابط بـ Additional boards URLs:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. افتح `Tools → Board → Boards Manager`، ودوّر على **esp32** (by Espressif)، ونزّله.
4. نزّل درايفر الـ USB حسب الشريحة اللي جنب منفذ الـ USB: **CP210x** أو **CH340**.
5. افتح ملف `esp32_mcp2515_gvret.ino`، واختار `Tools → Board → ESP32 Dev Module`، واختار الـ Port.
6. اضغط **Upload**. إذا علك على `Connecting...` اضغط زر **BOOT** على البورد لحد ما يبدي.

## الفحص (بدون سيارة)
افتح `Serial Monitor` على سرعة **1000000** ودوس زر EN. لازم تطلعلك:
```
MCP2515 CANSTAT after reset = 0x80  (OK - chip found)
```
إذا طلع ERROR، راجع وايرات الـ SPI والمحوّل والـ 5V.

## الأوامر بالـ Serial Monitor

| الأمر | الوظيفة |
|---|---|
| `a` | يكتشف سرعة الباص تلقائياً |
| `s` | إحصائيات (الرسائل والضايعة والأخطاء) |
| `p` | يوقف أو يرجع طباعة الرسائل |
| `1` / `2` / `5` | 125k / 250k / 500k |

## SavvyCAN
سد الـ Serial Monitor أول. بعدين افتح SavvyCAN، ومن `Connection → Open Connection Window → Add New Device Connection` اختار **Serial Connection (GVRET)** والبورت مال البورد.
