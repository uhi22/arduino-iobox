# Arduino Serial API — `arduino-iobox.ino`

## Overview

The sketch exposes a simple **text-based, request/response serial interface** at **115200 baud**. The host sends ASCII commands terminated by `\n` or `\r\n`; the Arduino replies with JSON lines.

---

## Connection Settings

| Parameter | Value |
|-----------|-------|
| Baud rate | 115200 |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Line ending | `\n` or `\r\n` |

---

## Commands

### `READ` — Request analog readings

Triggers one or more ADC snapshots. Each reading is returned as a single JSON line.

**Syntax:**
```
READ
READn
```

| Variant | Description |
|---------|-------------|
| `READ` | Returns **1** reading |
| `READ5` | Returns **5** readings |
| `READn` | Returns **n** readings (1–100) |

**Response** — one JSON line per reading:
```json
{"A0":1.234,"A1":0.056,"A2":3.141,"A3":2.500,"A4":0.012,"A5":4.999}
```

All values are **voltages in Volts** (3 decimal places), converted from the 10-bit ADC using a 5 V reference.

---

### `PWMx = value` — Set a PWM output

Sets one of the 6 PWM channels to a raw 8-bit duty cycle value.

**Syntax:**
```
PWM0 = 128
```

| Field | Range | Description |
|-------|-------|-------------|
| `x` (channel) | `0` – `5` | Selects the PWM pin |
| `value` | `0` – `255` | Raw PWM duty cycle |

**Pin mapping:**

| Channel | Arduino Pin | Timer |
|---------|-------------|-------|
| PWM0 | D9 | Timer 1A |
| PWM1 | D10 | Timer 1B |
| PWM2 | D11 | Timer 2A |
| PWM3 | D3 | Timer 2B |
| PWM4 | D5 | Timer 0B |
| PWM5 | D6 | Timer 0A |

**Response on success:**
```json
{"PWM3":128}
```

PWM value `0` = 0 V. PWM value `255` = 5 V.

---

### `DOUTx = value` — Set a digital output

Sets one of the 2 digital output channels to LOW or HIGH.

**Syntax:**
```
DOUT0 = 1
```

| Field | Range | Description |
|-------|-------|-------------|
| `x` (channel) | `0` – `1` | Selects the output pin |
| `value` | `0` or `1` | `0` = LOW (0 V), `1` = HIGH (5 V) |

**Pin mapping:**

| Channel | Arduino Pin |
|---------|-------------|
| DOUT0 | D13 (on-board LED) |
| DOUT1 | D12 |

**Response on success:**
```json
{"DOUT0":1}
```

---

### `DINx` — Read a digital input

Reads the current logic level of one of the 2 digital input channels.

**Syntax:**
```
DIN0
```

| Field | Range | Description |
|-------|-------|-------------|
| `x` (channel) | `0` – `1` | Selects the input pin |

**Pin mapping:**

| Channel | Arduino Pin | Pull-up |
|---------|-------------|---------|
| DIN0 | D2 | Internal pull-up enabled |
| DIN1 | D4 | Internal pull-up enabled |

**Response:**
```json
{"DIN0":1}
```

Value `0` = LOW, `1` = HIGH. With internal pull-ups enabled, an unconnected pin reads `1`.

---

## Error Responses

Any malformed command returns a JSON error line:

```json
{"error":"unknown command"}
{"error":"invalid PWM channel (use 0-5)"}
{"error":"invalid DOUT channel (use 0-1)"}
{"error":"invalid DIN channel (use 0-1)"}
{"error":"missing '=' in command"}
{"error":"PWM value out of range (0-255)"}
{"error":"DOUT value out of range (0-1)"}
```

---

## Arduino Pro Mini — Pin Usage

### Used Pins

| Pin | Label | Direction | Function |
|-----|-------|-----------|----------|
| D0 | RX | Input | Serial RX (USB/FTDI adapter) |
| D1 | TX | Output | Serial TX (USB/FTDI adapter) |
| D2 | DIN0 | Input | Digital input 0 (internal pull-up) |
| D3 | PWM3 | Output | PWM channel 3 (Timer 2B) |
| D4 | DIN1 | Input | Digital input 1 (internal pull-up) |
| D5 | PWM4 | Output | PWM channel 4 (Timer 0B) |
| D6 | PWM5 | Output | PWM channel 5 (Timer 0A) |
| D9 | PWM0 | Output | PWM channel 0 (Timer 1A) |
| D10 | PWM1 | Output | PWM channel 1 (Timer 1B) |
| D11 | PWM2 | Output | PWM channel 2 (Timer 2A) |
| D12 | DOUT1 | Output | Digital output 1 |
| D13 | DOUT0 | Output | Digital output 0 (on-board LED) |
| A0 | A0 | Input | Analog input channel 0 |
| A1 | A1 | Input | Analog input channel 1 |
| A2 | A2 | Input | Analog input channel 2 |
| A3 | A3 | Input | Analog input channel 3 |
| A4 | A4 | Input | Analog input channel 4 |
| A5 | A5 | Input | Analog input channel 5 |

### Free Pins

| Pin | PWM capable | Notes |
|-----|-------------|-------|
| D7 | No | General-purpose digital I/O |
| D8 | No | General-purpose digital I/O |
| A6 | No | Analog input only (no digital I/O on Pro Mini) |
| A7 | No | Analog input only (no digital I/O on Pro Mini) |

> **Notes:**
> - D0/D1 are reserved for serial communication and must not be used for other purposes while the serial interface is active.
> - A4 and A5 are used as analog inputs; they cannot simultaneously serve as I²C (SDA/SCL) bus lines.
> - D13 drives the on-board LED in addition to DOUT0.
> - D2 supports external interrupt INT0; D3 supports INT1 — both are already assigned (DIN0 / PWM3).
> - Internal pull-ups are enabled on DIN0 (D2) and DIN1 (D4); an unconnected input reads HIGH.

---

## Notes

- Commands are **case-insensitive** (`read5`, `pwm0=128`, `dout0=1`, `din0` are all valid).
- Spaces around `=` are optional (`PWM0=128` and `PWM0 = 128` both work).
- The Arduino **never transmits unsolicited data** — all output is triggered by a command. This prevents RX buffer overruns when sending rapid commands.
