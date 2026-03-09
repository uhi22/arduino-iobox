# Arduino Serial API — `arduino-iobox.ino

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

| Channel | Arduino Pin |
|---------|------------|
| PWM0 | 9 |
| PWM1 | 10 |
| PWM2 | 11 |
| PWM3 | 3 |
| PWM4 | 5 |
| PWM5 | 6 |

**Response on success:**
```json
{"PWM3":128}
```

---

## Error Responses

Any malformed command returns a JSON error line:

```json
{"error":"unknown command"}
{"error":"invalid PWM channel (use 0-5)"}
{"error":"missing '=' in command"}
{"error":"PWM value out of range (0-255)"}
```

---

## Notes

- Commands are **case-insensitive** (`read5`, `pwm0=128` are valid).
- Spaces around `=` are optional (`PWM0=128` and `PWM0 = 128` both work).
- The Arduino **never transmits unsolicited data** — all output is triggered by a `READ` command. This prevents RX buffer overruns when sending rapid PWM commands.
