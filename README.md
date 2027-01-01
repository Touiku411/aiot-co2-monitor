
# AIoT CO₂ Monitor

基於 Raspberry Pi 5 的智慧室內 CO₂ 監控與自動換氣系統，整合 SCD40 感測器、L9110 風扇模組、Ollama 本地大語言模型及 Discord Webhook 通知。

## 系統功能

- 即時監測 CO₂ 濃度、溫度及濕度
- GPIO 自動控制風扇
- 統一居家設備管理（風扇已連接，冷氣、暖氣、除濕機預留擴充）
- 雙門檻遲滯控制
- 歷史濃度趨勢查詢與換氣成效偵測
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
| 800～1000 ppm 之間 | 不限 | 維持原本狀態 |

控制參數可於 `src/config.py` 修改。

### 歷史趨勢查詢

Discord `/trend` 使用最近 180 秒的實測歷史，至少 150 秒、20 筆資料，以線性迴歸描述濃度變化速率。此統計不控制風扇，也不外推啟動時間。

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

## Web 即時監控介面

支援即時 CO₂、溫度、濕度、風扇狀態、最近 30 分鐘曲線、換氣成效、最近 20 筆控制事件及 Ollama 分析。Web 服務使用 Python 標準函式庫，不需要額外安裝套件；原本 `uv run main.py` 的行為不變。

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

網頁每 2 秒向 Pi 的 JSON API 讀取狀態，感測資料仍由 SCD40 原本的更新頻率提供。最近 30 分鐘資料保存在本次程序的記憶體，重啟後清空；歷史 CSV 仍保存於 logs/。風扇運轉狀態表示 GPIO 控制指令，而非實際轉速回授。風扇運轉期間以換氣成效偵測評估下降趨勢與停止門檻估計時間。感測或網路中斷時頁面顯示最後已知資料及警告，不會偽裝為即時值。

## 智慧換氣成效偵測

本功能在既有控制邏輯之外獨立運作，不更改雙門檻與 30 秒確認規則。SCD40 每次回傳有效 CO₂ 時，記錄風扇控制狀態，分別計算啟動前與啟動後的濃度趨勢。

- 啟動前後各使用最近最多 120 秒資料進行線性迴歸（至少 60 秒、8 筆），啟動後先等待 15 秒再收集資料。
- 可靠的下降趨勢（速率 ≤ -10 ppm/min、R² ≥ 0.7）顯示改善中，並依目前濃度與下降速率預估到達停止門檻的時間；這不是預估風扇關閉時間。
- 可靠的上升趨勢（速率 ≥ 10 ppm/min、R² ≥ 0.7），或變化量很小的持平趨勢（速率絕對值 < 10 ppm/min、窗口內最大最小濃度差 ≤ 25 ppm），若尚未達低門檻且持續判定 30 秒，記錄一次 `VENTILATION_INEFFECTIVE` 並排入背景 Discord Webhook 通知。每輪風扇啟動最多一次提醒；通知不需要 Ollama 推理，但可能等待原本的背景任務，實際傳送仍依網路與 Webhook 設定。
- 資料不足、波動大或資料中斷時，不強行判定下降或異常；中斷後重建趨勢，停止後保留最後一次評估。
- 即時 Web 顯示前後速率、起始濃度變化、估計時間、告警；新 CSV 紀錄換氣成效與環境基準，既有歷史 CSV 不修改。Discord Bot 新增 `/ventilation`（唯讀查詢，啟動新版 Web API 後重啟 Bot 即可同步）。

以上是原型實驗判定參數，集中在 `src/config.py`，並非健康標準或風扇故障診斷；SCD40 量到的是感測位置的 CO₂，不能量測風量。即使濃度下降，也不能單憑此結果證明因果關係或全室換氣效率。

### 無硬體對照 Demo

使用同一套控制和換氣成效模組，分別展示正常換氣與濃度持續上升。兩個模式請分開執行（先 Ctrl+C 停止上一個）：

```bash
# 正常：啟動後每 5 秒模擬下降 5 ppm
uv run python -m src.web_dashboard --demo --scenario normal

# 成效不足：啟動後仍每 5 秒模擬上升 5 ppm
uv run python -m src.web_dashboard --demo --scenario ineffective
```

Demo 初始化會預填 4 分鐘模擬歷史；約一分鐘內可觀察到一般下降或成效不足提醒（以有效取樣時間為準）。此模式不會送出 Webhook、不寫正式 CSV，也不操作實體硬體；另一個終端機執行 `uv run python -m src.discord_bot` 仍可透過 `/ventilation` 查詢模擬資料。

## 居家設備管理

`src/device_manager.py` 提供統一的設備介面與設備清單。目前僅排風扇有實體硬體，其餘設備尚未接入，不會被假裝已開啟或操控。

| 設備 ID | 設備 | 實際狀態 |
|---|---|---|
| `fan` | 排風扇 | L9110，由原本雙門檻控制器操作 |
| `air_conditioner` | 冷氣 | 未連接 |
| `heater` | 暖氣 | 未連接 |
| `dehumidifier` | 除濕機 | 未連接 |

現有 Web API `/api/status` 新增 `devices` 清單，Web 顯示設備狀態；Discord 新增 `/devices` 唯讀指令。模擬模式只模擬原有排風扇，其餘設備仍未連接。開關值為設備控制狀態，不是實際風量或電器運轉回授。

未來可為其他設備接入符合 `BinaryDevice`（`on()`、`off()`、`is_on`）的通訊轉接器。此版本沒有遠端操作端點、任務排程或 LLM 寫入權限；設備資源仍由主程式管理。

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

# 雙門檻控制、歷史趨勢、換氣成效及 Web API（不需要硬體）
uv run python -m unittest discover -s tests -p "test_*.py"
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
│   ├── device_manager.py # 統一設備管理
│   ├── controller.py
│   ├── trend.py         # 歷史趨勢統計（唯讀）
│   ├── ventilation.py     # 換氣前後趨勢、成效及提醒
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

