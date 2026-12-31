
# AIoT CO₂ Monitor

基於 Raspberry Pi 5 的智慧室內 CO₂ 監控與自動換氣系統，整合 SCD40 感測器、L9110 風扇模組、Ollama 本地大語言模型及 Discord Webhook 通知。

## 系統功能

- 即時監測 CO₂ 濃度、溫度及濕度
- GPIO 自動控制風扇
- 雙門檻遲滯控制
- CO₂ 線性迴歸趨勢預測與提前換氣
- CSV 歷史數據紀錄
- Ollama 本地 LLM 環境分析
- 多執行緒非同步推理
- Discord 即時通知
- 可選的 Web 即時監控介面（本機／可信任區網，唯讀）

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
| 800～1000 ppm 之間 | 不限 | 原則上維持原本狀態，符合預測條件時可提前啟動 |

控制參數可於 `src/config.py` 修改。

### CO₂ 趨勢預測

`src/predictor.py` 使用風扇關閉時最近 180 秒的連續取樣，
以實際取樣時間和 CO₂ 濃度進行最小平方法線性迴歸，
計算每分鐘變化量（ppm/min）及趨勢擬合程度 R²。
資料至少需涵蓋 150 秒、20 筆有效取樣，感測間隔超過 15 秒或風扇狀態切換時重新收集。

預估時間 =（啟動門檻 − 最新實測 CO₂）/ 迴歸上升速率。

範例：過去 3 分鐘從 780 ppm 上升到 900 ppm，平均上升 40 ppm/min，
在趨勢持續不變的假設下，預計 2.5 分鐘後到達 1000 ppm。

預設提前排風條件（全部符合才啟動）：

| 參數 | 預設值 |
|---|---|
| 啟用預測控制 `PREDICTION_ENABLED` | True |
| 目前 CO₂（未到正常啟動門檻） | ≥ 900 且 < 1000 ppm |
| 上升速率 | ≥ 10 ppm/min |
| R² | ≥ 0.7 |
| 預估到達 1000 ppm 的時間 | 0～3 分鐘（須大於 0） |

提前啟動時產生 `FAN_PREDICTED_ON` 事件，背景執行緒將啟動前的預測數據交給 Ollama，並發送 Discord 趨勢預警。
LLM 不參與預測計算或控制決策。正常啟動及停止仍保留原本的 1000/800 ppm、30 秒遲滯控制。

CSV 在原有欄位之後額外紀錄事件、CO₂ 變化速率、預估到達門檻時間、R²、取樣數和時間跨度；資料不足時留空。
將 `PREDICTION_ENABLED` 設為 `False` 可保留趨勢紀錄，但關閉提前排風，方便在相同條件下比較兩種控制策略。

預測假設短期趨勢持續，並非保證未來濃度；風扇啟動後的實際換氣效果須透過實驗驗證。

## 系統架構

```mermaid
flowchart TD
    A[SCD40] --> B[main.py]
    B --> P[CO2 Predictor]
    P --> C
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

## Web 即時監控介面

支援即時 CO₂、溫度、濕度、風扇狀態、最近 30 分鐘曲線、預測資訊、最近 20 筆控制事件及 Ollama 分析。Web 服務使用 Python 標準函式庫，不需要額外安裝套件；原本 `uv run main.py` 的行為不變。

### 透過 SSH 安全查看（建議）

在 Raspberry Pi 上執行：

```bash
uv run main.py --web
```

預設只監聽本機 `127.0.0.1:8765`。從筆電另外開啟終端機，將下列 `raspberrypi` 替換成可 SSH 連線的主機名稱或 IP：

```bash
ssh -N -L 8765:127.0.0.1:8765 touiku@raspberrypi
```

維持 SSH 連線並在筆電瀏覽器開啟 `http://127.0.0.1:8765`。

### Demo：同區域網路的裝置直接查看

在可信任的區域網路（例如私人手機熱點）中，可明確允許其他裝置連線：

```bash
uv run main.py --web --web-host 0.0.0.0
hostname -I
```

於同網路的手機或筆電開啟 `http://<Pi的IP>:8765`。

注意：此 Web 介面唯讀、未設帳號密碼及 HTTPS；請勿轉送至公網、部署到公開伺服器或在不可信任的學校公用網路開放所有介面。遇到隔離網段可使用 SSH 通道；若 8765 被占用，可用 `--web-port 8766` 修改，並同步調整瀏覽器網址及 SSH 轉送埠。若 Web 啟動失敗，系統會提示錯誤並繼續本機監控。

### 不接硬體的模擬展示

```bash
uv run python -m src.web_dashboard --demo
```

在同台電腦開啟 `http://127.0.0.1:8765`。此模式明確標示模擬資料，不存取實體 GPIO、感測器、Ollama 或 Discord，也不會寫入正式 CSV。

網頁每 2 秒向 Pi 的 JSON API 讀取狀態，感測資料仍由 SCD40 原本的更新頻率提供。最近 30 分鐘資料保存在本次程序的記憶體，重啟後清空；歷史 CSV 仍保存於 logs/。風扇運轉狀態表示 GPIO 控制指令，而非實際轉速回授。風扇運轉期間的不適用預測會留空；提前啟動事件顯示的是啟動前的估計。感測或網路中斷時頁面顯示最後已知資料及警告，不會偽裝為即時值。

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

# CO2 趨勢預測、控制邏輯及 Web API（不需要硬體）
uv run python -m unittest tests.test_predictor tests.test_web_dashboard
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
│   ├── predictor.py
│   ├── data_logger.py
│   ├── llm.py
│   ├── worker.py
│   ├── notifier.py
│   ├── web_dashboard.py
│   └── web/              # HTML、CSS、JavaScript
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

