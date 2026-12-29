from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]

# CO2 控制參數
CO2_HIGH = 1000
CO2_LOW = 800
CONTROL_DELAY = 30

# GPIO BCM 編號
FAN_INA = 17
FAN_INB = 27

# 感測器
POLL_INTERVAL = 1
SENSOR_TIMEOUT = 15

# CSV
LOG_DIR = BASE_DIR / "logs"

# Ollama（預留）
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen2.5:1.5b"
OLLAMA_TIMEOUT = 120
OLLAMA_MAX_TOKENS = 150

