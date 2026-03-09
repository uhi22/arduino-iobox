/*
 * analog_json.ino
 *
 * - Receives PWM commands over Serial:      PWM0 = 128
 *   Channel numbers 1–6, raw PWM value 0–255.
 *
 * - Sends an analog JSON reading on demand: READn  (n = number of readings)
 *   Each reading is sent as one JSON line:  {"A0":1.234,"A1":0.056,...}
 *   Omitting n (plain "READ") sends one reading.
 *
 * - Also accepts "READ" with no argument for a single reading (backwards
 *   compatible with any host that just sends "READ\n").
 *
 * Why on-demand?
 *   Continuous 10 Hz transmission causes the RX buffer to fill between
 *   command bytes, corrupting incoming PWM commands. On-demand sampling
 *   eliminates this race entirely.
 *
 * PWM pins (UNO/Nano/Pro Mini): 3, 5, 6, 9, 10, 11  — all support analogWrite()
 *
 * Voltage conversion:
 *   VREF      : reference voltage (default 5.0 V, use 3.3 for 3.3 V boards)
 *   ADC_STEPS : 1024 for 10-bit ADC
 */

// ── Configuration ────────────────────────────────────────────────────────────
#define VREF       5.0f
#define ADC_STEPS  1024.0f

const uint8_t PWM_PINS[6] = {9, 10, 11, 3, 5, 6};  // PWM0 … PWM5

// ── Helpers ──────────────────────────────────────────────────────────────────
inline float toVoltage(int raw) {
  return raw * (VREF / ADC_STEPS);
}

void sendAnalogJSON() {
  Serial.print("{");
  Serial.print("\"A0\":"); Serial.print(toVoltage(analogRead(A0)), 3); Serial.print(",");
  Serial.print("\"A1\":"); Serial.print(toVoltage(analogRead(A1)), 3); Serial.print(",");
  Serial.print("\"A2\":"); Serial.print(toVoltage(analogRead(A2)), 3); Serial.print(",");
  Serial.print("\"A3\":"); Serial.print(toVoltage(analogRead(A3)), 3); Serial.print(",");
  Serial.print("\"A4\":"); Serial.print(toVoltage(analogRead(A4)), 3); Serial.print(",");
  Serial.print("\"A5\":"); Serial.print(toVoltage(analogRead(A5)), 3);
  Serial.println("}");
}

// ── Serial command parser ─────────────────────────────────────────────────────
// Accepted commands (case-insensitive, spaces around '=' optional):
//   PWM1 = 128    — set PWM channel 1–6 to value 0–255
//   READ          — send one analog JSON line
//   READ5         — send 5 analog JSON lines
void parseCommand(const String& line) {
  String s = line;
  s.trim();
  s.toUpperCase();

  // ── READ command ──────────────────────────────────────────────────────────
  if (s.startsWith("READ")) {
    int n = 1;
    String arg = s.substring(4);
    arg.trim();
    if (arg.length() > 0) n = arg.toInt();
    if (n < 1 || n > 100) n = 1;
    for (int i = 0; i < n; i++) {
      sendAnalogJSON();
    }
    return;
  }

  // ── PWM command ───────────────────────────────────────────────────────────
  if (!s.startsWith("PWM")) {
    Serial.println("{\"error\":\"unknown command\"}");
    return;
  }

  int channel = s.charAt(3) - '0';
  if (channel > 5) {
    Serial.println("{\"error\":\"invalid PWM channel (use 0-5)\"}");
    return;
  }

  int eqPos = s.indexOf('=');
  if (eqPos < 0) {
    Serial.println("{\"error\":\"missing '=' in command\"}");
    return;
  }

  int value = s.substring(eqPos + 1).toInt();
  if (value < 0 || value > 255) {
    Serial.println("{\"error\":\"PWM value out of range (0-255)\"}");
    return;
  }

  analogWrite(PWM_PINS[channel], (uint8_t)value);

  // Acknowledge
  Serial.print("{\"PWM");
  Serial.print(channel);
  Serial.print("\":");
  Serial.print(value);
  Serial.println("}");
}

// ── Setup ─────────────────────────────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  for (uint8_t i = 0; i < 6; i++) {
    pinMode(PWM_PINS[i], OUTPUT);
    analogWrite(PWM_PINS[i], 0);
  }
}

// ── Loop ──────────────────────────────────────────────────────────────────────
String rxBuffer = "";

void loop() {
  // Drain every byte currently in the hardware RX FIFO.
  // Using a while loop (rather than a single read per loop() call) ensures
  // that long commands arriving in bursts are fully assembled before we
  // attempt to parse them.
  while (Serial.available()) {
    char c = (char)Serial.read();

    // A newline or carriage return marks the end of a command.
    // CR+LF line endings (Windows) are handled naturally: the second
    // terminator character arrives with an empty buffer and is ignored.
    if (c == '\n' || c == '\r') {
      if (rxBuffer.length() > 0) {
        parseCommand(rxBuffer);  // Hand the complete command off for parsing
        rxBuffer = "";           // Clear buffer, ready for the next command
      }
    } else {
      rxBuffer += c;  // Accumulate printable characters into the command buffer
    }
  }
  // No autonomous transmission — host requests readings explicitly via READ.
  // This keeps the TX side quiet until asked, preventing RX buffer overruns
  // that would corrupt incoming PWM commands.
}