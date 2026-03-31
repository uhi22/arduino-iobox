/*
 * arduino-iobox.ino
 *
 * Serial command interface (115200 baud, newline-terminated ASCII, JSON replies).
 *
 * ── Analog inputs ────────────────────────────────────────────────────────────
 *   READ          — send one analog JSON line
 *   READn         — send n analog JSON lines (1–100)
 *   Response:  {"A0":1.234,"A1":0.056,...,"A5":4.999}
 *
 * ── PWM outputs ──────────────────────────────────────────────────────────────
 *   PWMx = value  — set PWM channel x (0–5) to raw duty cycle (0–255)
 *   Response:  {"PWM0":128}
 *   Pin mapping:  PWM0=D9  PWM1=D10  PWM2=D11  PWM3=D3  PWM4=D5  PWM5=D6
 *
 * ── Digital outputs ──────────────────────────────────────────────────────────
 *   DOUTx = value — set digital output x (0–1) to 0 or 1
 *   Response:  {"DOUT0":1}
 *   Pin mapping:  DOUT0=D13  DOUT1=D12
 *
 * ── Digital inputs ───────────────────────────────────────────────────────────
 *   DINx          — read digital input x (0–1)
 *   Response:  {"DIN0":1}
 *   Pin mapping:  DIN0=D2  DIN1=D4
 *
 * ── Voltage conversion ───────────────────────────────────────────────────────
 *   VREF      : reference voltage (default 5.0 V, use 3.3 for 3.3 V boards)
 *   ADC_STEPS : 1024 for 10-bit ADC
 */

// ── Configuration ────────────────────────────────────────────────────────────
#define VREF       5.0f
#define ADC_STEPS  1024.0f

const uint8_t PWM_PINS[6] = {9, 10, 11, 3, 5, 6};   // PWM0 … PWM5
const uint8_t DOUT_PINS[2] = {13, 12};                // DOUT0=D13, DOUT1=D12
const uint8_t DIN_PINS[2]  = {2, 4};                  // DIN0=D2,   DIN1=D4

// ── Helpers ──────────────────────────────────────────────────────────────────
inline float toVoltage(int raw) {
  return raw * (VREF / ADC_STEPS);
}

// ── Analog JSON response ──────────────────────────────────────────────────────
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
//   READ          — send one analog JSON line
//   READ5         — send 5 analog JSON lines
//   PWM0 = 128    — set PWM channel 0–5 to value 0–255
//   DOUT0 = 1     — set digital output 0–1 to 0 or 1
//   DIN0          — read digital input 0–1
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

  // ── DIN command ───────────────────────────────────────────────────────────
  if (s.startsWith("DIN")) {
    int channel = s.charAt(3) - '0';
    if (channel < 0 || channel > 1) {
      Serial.println("{\"error\":\"invalid DIN channel (use 0-1)\"}");
      return;
    }
    int val = digitalRead(DIN_PINS[channel]);
    Serial.print("{\"DIN");
    Serial.print(channel);
    Serial.print("\":");
    Serial.print(val);
    Serial.println("}");
    return;
  }

  // ── DOUT command ──────────────────────────────────────────────────────────
  if (s.startsWith("DOUT")) {
    int channel = s.charAt(4) - '0';
    if (channel < 0 || channel > 1) {
      Serial.println("{\"error\":\"invalid DOUT channel (use 0-1)\"}");
      return;
    }
    int eqPos = s.indexOf('=');
    if (eqPos < 0) {
      Serial.println("{\"error\":\"missing '=' in command\"}");
      return;
    }
    int value = s.substring(eqPos + 1).toInt();
    if (value < 0 || value > 1) {
      Serial.println("{\"error\":\"DOUT value out of range (0-1)\"}");
      return;
    }
    digitalWrite(DOUT_PINS[channel], value);
    Serial.print("{\"DOUT");
    Serial.print(channel);
    Serial.print("\":");
    Serial.print(value);
    Serial.println("}");
    return;
  }

  // ── PWM command ───────────────────────────────────────────────────────────
  if (!s.startsWith("PWM")) {
    Serial.println("{\"error\":\"unknown command\"}");
    return;
  }

  int channel = s.charAt(3) - '0';
  if (channel < 0 || channel > 5) {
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

  // PWM outputs — initialise to 0 V
  for (uint8_t i = 0; i < 6; i++) {
    pinMode(PWM_PINS[i], OUTPUT);
    analogWrite(PWM_PINS[i], 0);
  }

  // Digital outputs — initialise LOW
  for (uint8_t i = 0; i < 2; i++) {
    pinMode(DOUT_PINS[i], OUTPUT);
    digitalWrite(DOUT_PINS[i], LOW);
  }

  // Digital inputs — internal pull-up enabled
  for (uint8_t i = 0; i < 2; i++) {
    pinMode(DIN_PINS[i], INPUT_PULLUP);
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
