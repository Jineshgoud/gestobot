# GestoBot Configuration - Hardware + AI Stack
# All constants in one place

import os

# === MODE TOGGLE ===
SIMULATION_MODE = True  # True = virtual arm, False = physical Arduino

# === DISPLAY ===
SCREEN_WIDTH = 1200
SCREEN_HEIGHT = 700
BG_COLOR = (15, 15, 25)
TARGET_FPS = 30

# === CAMERA ===
CAM_WIDTH = 640
CAM_HEIGHT = 480
CAM_INDEX = 0  # Local webcam (fallback)
FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# IP Webcam (Phone Camera)
USE_IP_CAMERA = False  # Disabled - using local webcam for hand tracking
IP_CAMERA_URL = "http://192.168.1.100:8080"  # Change to your phone's IP

# === HAND TRACKING ===
MAX_HANDS = 1
DETECTION_CONFIDENCE = 0.3  # Lower = more sensitive (0.3 is good for detection)
TRACKING_CONFIDENCE = 0.3   # Lower = more sensitive

# Kalman Filter (for smoothing hand tracking)
KALMAN_PROCESS_NOISE = 0.01
KALMAN_MEASUREMENT_NOISE = 0.1

# Gesture Recognition Thresholds
GRAB_THRESHOLD = 40  # pixels - distance for grab gesture
RELEASE_THRESHOLD = 80  # pixels - distance for release gesture

# Arm Control Smoothing
ARM_SMOOTH_ALPHA = 0.15  # 0.1=smooth/laggy, 0.9=responsive/jittery

# === ARDUINO SERIAL ===
ARDUINO_PORT = "COM3"  # Change to your port (COM3, COM4, /dev/ttyUSB0, etc.)
ARDUINO_BAUD = 115200
SERIAL_TIMEOUT = 0.1

# === MPU6050 GLOVE ===
MPU_CALIBRATION_SAMPLES = 100
MPU_SMOOTHING_ALPHA = 0.3  # 0.1=smooth/laggy, 0.9=responsive/jittery

# === SERVO LIMITS (degrees) ===
SERVO_BASE_MIN = 0
SERVO_BASE_MAX = 180
SERVO_SHOULDER_MIN = 15
SERVO_SHOULDER_MAX = 165
SERVO_ELBOW_MIN = 0
SERVO_ELBOW_MAX = 180
SERVO_WRIST_MIN = 0
SERVO_WRIST_MAX = 180
SERVO_GRIPPER_MIN = 10  # 10 = open
SERVO_GRIPPER_MAX = 73  # 73 = closed

# === TOUCH SENSORS ===
TOUCH_DEBOUNCE_MS = 200

# === GROQ API ===
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")  # Set via environment variable
GROQ_BASE_URL = "https://api.groq.com/openai/v1"  # OpenAI-compatible endpoint
GROQ_WHISPER_MODEL = "whisper-large-v3-turbo"
GROQ_VISION_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"  # Latest Scout
GROQ_MAX_RETRIES = 3
GROQ_TIMEOUT = 10

# === KIMI API (via OpenRouter - Free 60 RPM) ===
KIMI_API_KEY = os.getenv("KIMI_API_KEY", "")  # Set via environment variable
KIMI_BASE_URL = "https://openrouter.ai/api/v1"
KIMI_MODEL = "moonshotai/kimi-k2:free"  # K2 Instruct via OpenRouter
KIMI_MAX_TOKENS = 500
KIMI_TEMPERATURE = 0.7

# === KITTEN TTS ===
TTS_MODEL_PATH = "assets/models/kitten_tts.onnx"  # 25MB model
TTS_SAMPLE_RATE = 22050
TTS_ENABLED = False  # Set True after downloading model (prevents crashes)

# === VISION PROCESSING ===
VISION_INTERVAL = 2.0  # seconds between vision API calls (every 2 seconds)
VISION_CONFIDENCE_THRESHOLD = 0.6

# === VIRTUAL ARM (Simulation) ===
ARM_BASE_X = 400   # Arm base X position on screen (pixels from left)
ARM_BASE_Y = 550   # Arm base Y position on screen (pixels from top)

# === SAFETY ===
SAFETY_PAUSE_ON_HUMAN = True
SAFETY_WORKSPACE_BOUNDS = (100, 100, 540, 380)  # x1, y1, x2, y2 in pixels

# === RECORDING ===
RECORDING_DIR = "GestoBot/record_playback/recordings"
MAX_RECORDINGS = 50

# === DEBUG ===
DEBUG_MODE = False
SHOW_WEBCAM = True
SHOW_SERIAL_DEBUG = False
SHOW_AI_RESPONSES = True
