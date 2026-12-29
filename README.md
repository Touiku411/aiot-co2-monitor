
# AIoT CO₂ Monitor

基於 Raspberry Pi 5 的智慧室內 CO₂ 監控與自動換氣系統，整合 SCD40 感測器、L9110 風扇模組、Ollama 本地大語言模型及 Discord Webhook 通知。

## 系統功能

- 即時監測 CO₂ 濃度、溫度及濕度
- GPIO 自動控制風扇
- 雙門檻遲滯控制
- CSV 歷史數據紀錄
- Ollama 本地 LLM 環境分析
- 多執行緒非同步推理
- Discord 即時通知

## 硬體設備

- Raspberry Pi 5 (8GB RAM)
- Raspberry Pi 官方 27W 電源供應器
- SCD40 CO₂ 感測器
- L9110 風扇模組
- 母對母杜邦線 × 8

## 硬體接線

### SCD40

使用 I²C 通訊介面，裝置位址為 `0x62`。

| SCD40 | Raspberry Pi 功能 | 實體腳位 |
|---|---|---|
| GND | GND | Pin 9 |
| VDD | 3.3V | Pin 1 |
| SCL | GPIO3 (SCL) | Pin 5 |
| SDA | GPIO2 (SDA) | Pin 3 |

### L9110 風扇模組

使用 Raspberry Pi 的 5V 電源腳供電，透過 GPIO 控制風扇啟停。

| L9110 | Raspberry Pi 功能 | 實體腳位 |
|---|---|---|
| GND | GND | Pin 6 |
| VCC | 5V | Pin 2 |
| INA | GPIO17 | Pin 11 |
| INB | GPIO27 | Pin 13 |

### Raspberry Pi GPIO 接線總覽

| 奇數腳位功能 | Pin | Pin | 偶數腳位功能 |
|---|---|---|---|
| 3.3V → SCD40 VDD | 1 | 2 | 5V → L9110 VCC |
| SDA → SCD40 SDA | 3 | 4 | 5V |
| SCL → SCD40 SCL | 5 | 6 | GND → L9110 GND |
| GPIO4 | 7 | 8 | GPIO14 |
| GND → SCD40 GND | 9 | 10 | GPIO15 |
| GPIO17 → L9110 INA | 11 | 12 | GPIO18 |
| GPIO27 → L9110 INB | 13 | 14 | GND |


## 風扇控制邏輯

| CO₂ 濃度 | 持續時間 | 動作 |
|---|---|---|
| ≥ 1000 ppm | 30 秒 | 啟動風扇 |
| ≤ 800 ppm | 30 秒 | 停止風扇 |
| 800～1000 ppm 之間 | 不限 | 維持原本狀態 |

控制參數可於 `src/config.py` 修改。

## 系統架構

```mermaid
flowchart TD
    A[SCD40] --> B[main.py]
    B --> C[CO2 Controller]
    C --> D[L9110 Fan]
    B --> E[CSV Logger]
    E --> F[logs/]
    B -->|Fan Event| G[Task Queue]
    G --> H[LLM Worker]
    H --> I[Ollama]
    I --> J[Discord Webhook]
```

LLM 於背景執行緒進行推理，不直接參與硬體控制決策。

## 環境安裝

```bash
git clone https://github.com/Touiku411/aiot-co2-monitor.git
cd aiot-co2-monitor
uv sync
```

### Ollama

安裝 Ollama 後下載模型：

```bash
ollama pull qwen2.5:1.5b
```

### Discord Webhook

```bash
cp .env.example .env
```

於 `.env` 填入：

```env
DISCORD_WEBHOOK_URL=你的Webhook網址
```

## 執行主程式

```bash
uv run main.py
```

## 獨立模組測試

```bash
# SCD40 感測器
uv run python -m tests.scd40_test

# L9110 風扇
uv run python -m tests.fan_test

# Ollama
uv run python -m tests.llm_test

# Discord Webhook
uv run python -m tests.notifier_test
```

## 專案結構

```text
aiot-co2-monitor/
├── main.py
├── src/
│   ├── __init__.py
│   ├── config.py
│   ├── sensor.py
│   ├── fan.py
│   ├── controller.py
│   ├── data_logger.py
│   ├── llm.py
│   ├── worker.py
│   └── notifier.py
├── tests/
├── logs/
├── .env.example
├── .gitignore
├── pyproject.toml
├── uv.lock
└── README.md
```

## 使用技術

- Python 3.13
- uv
- Raspberry Pi GPIO
- I²C
- Adafruit Blinka
- GPIO Zero
- Ollama / Qwen2.5 1.5B
- Threading / Queue
- Discord Webhook

