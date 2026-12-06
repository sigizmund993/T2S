#include <Arduino.h>
#include <EEPROM.h>
#include <Servo.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

constexpr uint8_t LEFT_PIN = A4;
constexpr uint8_t RIGHT_PIN = A5;
constexpr uint8_t SERVO_PIN = 9;
constexpr int SERVO_MIN_ANGLE = 0;
constexpr int SERVO_MAX_ANGLE = 180;
constexpr int SERVO_MIN_US = 1000;
constexpr int SERVO_MAX_US = 2000;
constexpr uint32_t CONTROL_MS = 20;
constexpr uint32_t REPORT_MS = 200;
constexpr uint32_t LOST_HOLD_MS = 150;
constexpr uint32_t AUTO_DELAY_MS = 2000;
constexpr uint16_t MIN_CONTRAST = 35;
constexpr float BENCH_ERROR_SPAN = 120.0f;
constexpr int BENCH_ANGLE_LIMIT = 10;
constexpr int BENCH_GAIN = 5;
constexpr uint8_t BACKGROUND_CAPTURED = 1;
constexpr uint8_t LINE_CAPTURED = 2;
constexpr uint8_t AUTO_OFF = 0;
constexpr uint8_t AUTO_FOLLOW = 1;
constexpr uint8_t AUTO_BENCH = 2;
constexpr uint32_t SETTINGS_VERSION = 0x4C463102;

struct LightPair {
  uint16_t left;
  uint16_t right;
};

struct Settings {
  float kp;
  float kd;
  float threshold;
  LightPair background;
  LightPair line;
  uint8_t center;
  uint8_t limit;
  int8_t direction;
  uint8_t autoStart;
  uint8_t captures;
};

struct SavedSettings {
  uint32_t version;
  Settings values;
  uint16_t checksum;
};

enum class Mode : uint8_t { Idle, Manual, Follow, Bench };

Settings settings = {10.0f, 0.0f, 0.20f, {0, 0}, {0, 0}, 90, 20, 1, AUTO_BENCH, 0};
Mode mode = Mode::Idle;
Servo steering;
LightPair raw = {0, 0};
float leftLine = 0;
float rightLine = 0;
float error = 0;
float previousError = 0;
float derivative = 0;
int angle = -1;
bool filterReady = false;
bool lineVisible = false;
bool wasVisible = false;
bool autoPending = false;
uint32_t bootAt = 0;
uint32_t lastControlAt = 0;
uint32_t lastReportAt = 0;
uint32_t lastSeenAt = 0;

uint16_t checksum(const SavedSettings &saved) {
  const uint8_t *bytes = reinterpret_cast<const uint8_t *>(&saved);
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < offsetof(SavedSettings, checksum); ++i) {
    crc ^= bytes[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
    }
  }
  return crc;
}

bool usableCalibration(const Settings &values) {
  return values.captures == (BACKGROUND_CAPTURED | LINE_CAPTURED) &&
         abs(int(values.line.left) - int(values.background.left)) >= MIN_CONTRAST &&
         abs(int(values.line.right) - int(values.background.right)) >= MIN_CONTRAST;
}

bool loadSettings() {
  SavedSettings saved;
  EEPROM.get(0, saved);
  if (saved.version != SETTINGS_VERSION || saved.checksum != checksum(saved)) {
    return false;
  }
  settings = saved.values;
  return true;
}

uint16_t readLight(uint8_t pin) {
  analogRead(pin);  // Settle the ADC after switching channels.
  uint16_t sum = 0;
  for (uint8_t i = 0; i < 4; ++i) {
    sum += analogRead(pin);
  }
  return (sum + 2) / 4;
}

float normalizeLight(uint16_t reading, uint16_t background, uint16_t line) {
  const float value = float(int(reading) - int(background)) /
                      float(int(line) - int(background));
  return constrain(value, 0.0f, 1.0f);
}

void sampleLine() {
  raw = {readLight(LEFT_PIN), readLight(RIGHT_PIN)};
  if (mode == Mode::Bench) {
    const float difference = int(raw.right) - int(raw.left);
    const float target = constrain(difference / BENCH_ERROR_SPAN, -1.0f, 1.0f);
    error += 0.45f * (target - error);
    return;
  }
  if (!usableCalibration(settings)) {
    filterReady = false;
    lineVisible = false;
    error = 0;
    return;
  }

  const float left = normalizeLight(raw.left, settings.background.left, settings.line.left);
  const float right = normalizeLight(raw.right, settings.background.right, settings.line.right);
  const float weight = filterReady ? 0.45f : 1.0f;
  leftLine += weight * (left - leftLine);
  rightLine += weight * (right - rightLine);
  filterReady = true;
  lineVisible = max(leftLine, rightLine) >= settings.threshold;
  error = rightLine - leftLine;
}

void steer(int requestedAngle) {
  const int limit = mode == Mode::Bench ? BENCH_GAIN * min(settings.limit, BENCH_ANGLE_LIMIT) : settings.limit;
  const int minAngle = max(SERVO_MIN_ANGLE, settings.center - limit);
  const int maxAngle = min(SERVO_MAX_ANGLE, settings.center + limit);
  angle = constrain(requestedAngle, minAngle, maxAngle);
  steering.writeMicroseconds(map(angle, SERVO_MIN_ANGLE, SERVO_MAX_ANGLE, SERVO_MIN_US, SERVO_MAX_US));
  if (!steering.attached()) {
    steering.attach(SERVO_PIN, SERVO_MIN_US, SERVO_MAX_US);
  }
}

void stopSteering() {
  autoPending = false;
  if (steering.attached()) {
    steering.detach();
    digitalWrite(SERVO_PIN, LOW);
    pinMode(SERVO_PIN, INPUT);
  }
  angle = -1;
  mode = Mode::Idle;
}

void startFollowing(uint32_t now) {
  if (!usableCalibration(settings)) {
    Serial.println(F("ERR: calibrate with bg and line; each channel needs span >=35"));
    return;
  }
  mode = Mode::Follow;
  lastSeenAt = now - LOST_HOLD_MS;
  wasVisible = false;
  derivative = 0;
  steer(settings.center);
  Serial.println(F("OK follow"));
}

void startBench() {
  autoPending = false;
  mode = Mode::Bench;
  error = 0;
  filterReady = false;
  wasVisible = false;
  derivative = 0;
  steer(settings.center);
  Serial.println(F("OK bench"));
}

void updateSteering(uint32_t now, float seconds) {
  const bool hasSignal = mode == Mode::Bench || lineVisible;
  if (hasSignal) {
    // Reset the derivative when the line reappears to avoid a steering kick.
    const float slope = wasVisible ? (error - previousError) / seconds : 0.0f;
    derivative += 0.30f * (slope - derivative);
    previousError = error;
    lastSeenAt = now;
    const int gain = mode == Mode::Bench ? BENCH_GAIN : 1;
    const float correction = gain * settings.direction * (settings.kp * error + settings.kd * derivative);
    steer(settings.center + int(roundf(correction)));
  } else {
    derivative = 0;
    if (now - lastSeenAt >= LOST_HOLD_MS) {
      steer(settings.center);
    }
  }
  wasVisible = hasSignal;
}

void printTelemetry() {
  Serial.print(F("T mode="));
  if (mode == Mode::Follow) {
    Serial.print(F("FOLLOW"));
  } else if (mode == Mode::Bench) {
    Serial.print(F("BENCH"));
  } else if (mode == Mode::Manual) {
    Serial.print(F("MANUAL"));
  } else {
    Serial.print(F("IDLE"));
  }
  Serial.print(F(" rawL=")); Serial.print(raw.left);
  Serial.print(F(" rawR=")); Serial.print(raw.right);
  if (mode == Mode::Bench) {
    Serial.print(F(" e=")); Serial.print(error, 2);
  } else if (filterReady) {
    Serial.print(F(" L=")); Serial.print(leftLine, 2);
    Serial.print(F(" R=")); Serial.print(rightLine, 2);
    Serial.print(F(" e=")); Serial.print(error, 2);
    Serial.print(F(" line=")); Serial.print(lineVisible ? F("OK") : F("LOST"));
  } else {
    Serial.print(F(" line=NA"));
  }
  Serial.print(F(" angle=")); Serial.println(angle);
}

void printSettings() {
  Serial.print(F("CFG left=A")); Serial.print(LEFT_PIN - A0);
  Serial.print(F(" right=A")); Serial.print(RIGHT_PIN - A0);
  Serial.print(F(" servo=D")); Serial.print(SERVO_PIN);
  Serial.print(F(" kp=")); Serial.print(settings.kp, 2);
  Serial.print(F(" kd=")); Serial.print(settings.kd, 2);
  Serial.print(F(" threshold=")); Serial.print(settings.threshold, 2);
  Serial.print(F(" center=")); Serial.print(settings.center);
  Serial.print(F(" limit=")); Serial.print(settings.limit);
  Serial.print(F(" dir=")); Serial.print(settings.direction);
  Serial.print(F(" auto=")); Serial.print(settings.autoStart);
  Serial.print(F(" calibrated=")); Serial.println(usableCalibration(settings) ? 1 : 0);
  Serial.print(F("CAL bgL=")); Serial.print(settings.background.left);
  Serial.print(F(" bgR=")); Serial.print(settings.background.right);
  Serial.print(F(" lineL=")); Serial.print(settings.line.left);
  Serial.print(F(" lineR=")); Serial.print(settings.line.right);
  Serial.print(F(" captured=")); Serial.println(settings.captures);
}

void captureSurface(bool isLine) {
  constexpr uint8_t samples = 24;
  uint16_t leftSum = 0;
  uint16_t rightSum = 0;
  for (uint8_t sample = 0; sample < samples; ++sample) {
    leftSum += readLight(LEFT_PIN);
    rightSum += readLight(RIGHT_PIN);
    delay(8);
  }
  const LightPair reading = {uint16_t(leftSum / samples), uint16_t(rightSum / samples)};
  if (isLine) {
    settings.line = reading;
    settings.captures |= LINE_CAPTURED;
  } else {
    settings.background = reading;
    settings.captures |= BACKGROUND_CAPTURED;
  }
  filterReady = false;
  Serial.println(isLine ? F("OK line") : F("OK bg"));
  printSettings();
}

bool setParameter(const char *command, float value) {
  if (strcmp(command, "kp") == 0 && value >= 0 && value <= 300) {
    settings.kp = value;
  } else if (strcmp(command, "kd") == 0 && value >= 0 && value <= 3) {
    settings.kd = value;
  } else if (strcmp(command, "threshold") == 0 && value >= 0.05f && value <= 0.95f) {
    settings.threshold = value;
  } else if (strcmp(command, "center") == 0 && value == floorf(value) &&
             value >= SERVO_MIN_ANGLE + settings.limit && value <= SERVO_MAX_ANGLE - settings.limit) {
    settings.center = uint8_t(value);
  } else if (strcmp(command, "limit") == 0 && value == floorf(value) &&
             value >= 1 && value <= 70 &&
             value <= min(settings.center - SERVO_MIN_ANGLE, SERVO_MAX_ANGLE - settings.center)) {
    settings.limit = uint8_t(value);
  } else if (strcmp(command, "dir") == 0 && (value == 1 || value == -1)) {
    settings.direction = int8_t(value);
  } else if (strcmp(command, "auto") == 0 &&
             (value == AUTO_OFF || value == AUTO_FOLLOW || value == AUTO_BENCH)) {
    settings.autoStart = uint8_t(value);
    autoPending = false;
  } else {
    return false;
  }
  return true;
}

void handleCommand(char *input) {
  const char *command = strtok(input, " \t");
  if (!command) {
    return;
  }
  const char *argument = strtok(nullptr, " \t");
  if (strtok(nullptr, " \t")) {
    Serial.println(F("ERR: one argument maximum"));
    return;
  }

  if (!argument && strcmp(command, "help") == 0) {
    Serial.println(F("status | bg | line | go | bench | stop | servo ANGLE | save"));
    Serial.println(F("kp 0..300 | kd 0..3 | center ANGLE | limit 1..70 | dir -1/1 | threshold 0.05..0.95"));
    Serial.println(F("auto 0: off | auto 1: calibrated follow | auto 2: bench"));
    return;
  }
  if (!argument && strcmp(command, "status") == 0) {
    printSettings();
    printTelemetry();
    return;
  }
  if (!argument && strcmp(command, "stop") == 0) {
    stopSteering();
    Serial.println(F("OK stop"));
    return;
  }
  if (!argument && strcmp(command, "go") == 0) {
    autoPending = false;
    startFollowing(millis());
    return;
  }
  if (!argument && strcmp(command, "bench") == 0) {
    startBench();
    return;
  }
  if (mode == Mode::Follow || mode == Mode::Bench) {
    Serial.println(F("ERR: stop first"));
    return;
  }

  if (argument) {
    char *end;
    const float value = strtod(argument, &end);
    if (end != argument && *end == '\0' && isfinite(value)) {
      if (strcmp(command, "servo") == 0 && value == floorf(value) &&
          value >= SERVO_MIN_ANGLE && value <= SERVO_MAX_ANGLE &&
          value >= settings.center - settings.limit && value <= settings.center + settings.limit) {
        autoPending = false;
        mode = Mode::Manual;
        steer(int(value));
        Serial.println(F("OK servo"));
        return;
      }
      if (mode == Mode::Idle && setParameter(command, value)) {
        printSettings();
        return;
      }
    }
    Serial.println(F("ERR: invalid command or value; use stop and help"));
    return;
  }
  if (mode != Mode::Idle) {
    Serial.println(F("ERR: stop first"));
    return;
  }
  if (strcmp(command, "bg") == 0 || strcmp(command, "line") == 0) {
    autoPending = false;
    captureSurface(strcmp(command, "line") == 0);
  } else if (strcmp(command, "save") == 0) {
    if (settings.autoStart == AUTO_FOLLOW && !usableCalibration(settings)) {
      Serial.println(F("ERR: calibrate before saving auto 1"));
      return;
    }
    SavedSettings saved = {SETTINGS_VERSION, settings, 0};
    saved.checksum = checksum(saved);
    EEPROM.put(0, saved);
    Serial.println(F("OK saved"));
  } else {
    Serial.println(F("ERR: unknown command; use help"));
  }
}

void readSerial() {
  static char input[40];
  static uint8_t length = 0;
  static bool overflow = false;
  for (uint8_t count = 0; count < 32 && Serial.available(); ++count) {
    const char character = Serial.read();
    if (character == '\r' || character == '\n') {
      if (overflow) {
        Serial.println(F("ERR: command too long"));
      } else if (length > 0) {
        input[length] = '\0';
        handleCommand(input);
      }
      length = 0;
      overflow = false;
    } else if (length < sizeof(input) - 1) {
      input[length++] = character;
    } else {
      overflow = true;
    }
  }
}

void setup() {
  Serial.begin(115200);
  const bool loaded = loadSettings();
  autoPending = settings.autoStart == AUTO_FOLLOW && usableCalibration(settings);
  sampleLine();
  bootAt = lastControlAt = lastReportAt = millis();
  Serial.println(loaded ? F("LINEFOLLOWER 8 saved settings") : F("LINEFOLLOWER 8 defaults"));
  if (settings.autoStart == AUTO_BENCH) {
    startBench();
  } else if (autoPending) {
    Serial.println(F("AUTO follow in 2 s; send stop to cancel"));
  }
  printSettings();
}

void loop() {
  readSerial();
  const uint32_t now = millis();
  if (autoPending && now - bootAt >= AUTO_DELAY_MS) {
    autoPending = false;
    startFollowing(now);
  }
  const uint32_t elapsed = now - lastControlAt;
  if (elapsed >= CONTROL_MS) {
    lastControlAt = now;
    sampleLine();
    if (mode == Mode::Follow || mode == Mode::Bench) {
      updateSteering(now, elapsed * 0.001f);
    }
  }
  if (now - lastReportAt >= REPORT_MS) {
    lastReportAt = now;
    printTelemetry();
  }
}
