/*
 * gestobot_v2.ino
 * ================
 * GestoBot V2 — Arduino Uno R3 (CH340G) firmware
 *
 * Hardware connected:
 *   MPU6050 (I2C)       SDA=A4, SCL=A5
 *   TTP223 Touch #1     Digital Pin 7
 *   TTP223 Touch #2     Digital Pin 8
 *   SG90 Servo Base     Digital Pin 3
 *   SG90 Servo Shoulder Digital Pin 5
 *   SG90 Servo Elbow    Digital Pin 6
 *   SG90 Servo Wrist    Digital Pin 9
 *   SG90 Servo Gripper  Digital Pin 10
 *   1000uF Cap across 5V rail to smooth servo spikes
 *
 * Serial Protocol:
 *   Arduino → PC  every 50ms:  "P,<pitch>,<roll>,<yaw>,<t1>,<t2>\n"
 *   PC → Arduino  on demand:   "<S1,S2,S3,S4,S5>\n"
 *
 * Install these Arduino libraries before uploading:
 *   • MPU6050 by Electronic Cats (Library Manager)
 *   • Servo (built-in)
 *
 * Wiring tips:
 *   • Power the servos from the MB102 5V rail (NOT Arduino 5V pin)
 *   • Connect MB102 GND to Arduino GND
 *   • 10kΩ pull-ups on SDA/SCL are recommended (MPU6050 module usually has them)
 *   • Optional: 10kΩ pull-down on TTP223 OUT pins
 */

#include <Wire.h>
#include <MPU6050.h>
#include <Servo.h>

// ── Servo setup ───────────────────────────────────────────────────────────────
Servo sBase, sShoulder, sElbow, sWrist, sGripper;

const int PIN_BASE     = 3;
const int PIN_SHOULDER = 5;
const int PIN_ELBOW    = 6;
const int PIN_WRIST    = 9;
const int PIN_GRIPPER  = 10;

// ── Touch sensors ─────────────────────────────────────────────────────────────
const int PIN_TOUCH1 = 7;
const int PIN_TOUCH2 = 8;

// ── MPU6050 ───────────────────────────────────────────────────────────────────
MPU6050 mpu;
int16_t ax, ay, az, gx, gy, gz;

// Complementary filter state
float pitch = 0.0, roll = 0.0, yaw = 0.0;
unsigned long lastTime = 0;

// ── Serial receive buffer ─────────────────────────────────────────────────────
const byte MAX_BUF = 32;
char recvBuf[MAX_BUF];
byte recvIdx = 0;
bool inPacket = false;

// ── Servo targets (default center) ───────────────────────────────────────────
int srvAngles[5] = {90, 90, 90, 90, 0};

// ── Setup ─────────────────────────────────────────────────────────────────────
void setup() {
    Serial.begin(115200);

    // Attach servos
    sBase.attach(PIN_BASE);
    sShoulder.attach(PIN_SHOULDER);
    sElbow.attach(PIN_ELBOW);
    sWrist.attach(PIN_WRIST);
    sGripper.attach(PIN_GRIPPER);
    writeServos();

    // Touch sensors
    pinMode(PIN_TOUCH1, INPUT);
    pinMode(PIN_TOUCH2, INPUT);

    // MPU6050 init
    Wire.begin();
    mpu.initialize();
    if (!mpu.testConnection()) {
        Serial.println("MPU6050 NOT found — check wiring!");
    }
    mpu.setDLPFMode(3);         // 44Hz low-pass — smoother data

    lastTime = millis();
    Serial.println("GestoBot V2 — Ready");
}

// ── Main loop ─────────────────────────────────────────────────────────────────
void loop() {
    unsigned long now  = millis();
    float dt = (now - lastTime) / 1000.0;
    lastTime = now;

    // Read MPU6050
    mpu.getMotion6(&ax, &ay, &az, &gx, &gy, &gz);

    // Accelerometer angles (degrees)
    float accPitch = atan2((float)ay, (float)az) * 180.0 / PI;
    float accRoll  = atan2(-(float)ax,
                           sqrt((float)ay * ay + (float)az * az)) * 180.0 / PI;

    // Gyro rates (deg/s, scale factor 131 LSB/°/s for ±250°/s range)
    float gyroX = (float)gx / 131.0;
    float gyroY = (float)gy / 131.0;
    float gyroZ = (float)gz / 131.0;

    // Complementary filter: 98% gyro + 2% accelerometer
    pitch = 0.98 * (pitch + gyroX * dt) + 0.02 * accPitch;
    roll  = 0.98 * (roll  + gyroY * dt) + 0.02 * accRoll;
    yaw  += gyroZ * dt;   // yaw has no accelerometer correction (drifts slowly)

    // Read touch sensors
    int t1 = digitalRead(PIN_TOUCH1);
    int t2 = digitalRead(PIN_TOUCH2);

    // Transmit telemetry packet every loop (~20ms loop → ~50Hz)
    Serial.print("P,");
    Serial.print(pitch, 1);
    Serial.print(",");
    Serial.print(roll, 1);
    Serial.print(",");
    Serial.print(yaw, 1);
    Serial.print(",");
    Serial.print(t1);
    Serial.print(",");
    Serial.println(t2);

    // Handle incoming servo commands
    receiveServoCommand();

    delay(20);   // ~50Hz loop rate
}

// ── Servo writer ──────────────────────────────────────────────────────────────
void writeServos() {
    sBase.write(constrain(srvAngles[0], 0, 180));
    sShoulder.write(constrain(srvAngles[1], 0, 180));
    sElbow.write(constrain(srvAngles[2], 0, 180));
    sWrist.write(constrain(srvAngles[3], 0, 180));
    sGripper.write(constrain(srvAngles[4], 0, 90));   // gripper: 0=closed, 90=open
}

// ── Serial receiver: parse "<S1,S2,S3,S4,S5>\n" ──────────────────────────────
void receiveServoCommand() {
    while (Serial.available() > 0) {
        char c = Serial.read();
        if (c == '<') {
            inPacket = true;
            recvIdx = 0;
        } else if (c == '>' && inPacket) {
            recvBuf[recvIdx] = '\0';
            parseServos(recvBuf);
            inPacket = false;
        } else if (inPacket && recvIdx < MAX_BUF - 1) {
            recvBuf[recvIdx++] = c;
        }
    }
}

void parseServos(char* buf) {
    // buf looks like: "90,90,90,90,0"
    int idx = 0;
    char* tok = strtok(buf, ",");
    while (tok != NULL && idx < 5) {
        srvAngles[idx++] = atoi(tok);
        tok = strtok(NULL, ",");
    }
    writeServos();
}
