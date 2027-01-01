# 自然語言設備預約控制

延續已完成的 `/control`、`/ai_control` 和雙門檻自動換氣功能。
不需要新增套件或修改 .env。使用既有 CONTROL_API_TOKEN 與 DISCORD_CONTROL_USER_ID。

## 啟動與測試

先停止原監控程序及 Discord Bot。Demo 與實體監控擇一啟動：

```bash
uv run python -m src.web_dashboard --demo --host 0.0.0.0
# 或：實體硬體
uv run main.py --web --web-host 0.0.0.0
```

另開終端機：

```bash
uv run python -m src.discord_bot
```

測試（先以 Demo 進行）：

- /ai_control command:1分鐘後開風扇1分鐘
- 點擊「確認執行」；確認訊息應列出預約 ID 和執行時間。
- /schedule_list：查詢等待中的預約及近期紀錄。
- /ai_control command:明天早上八點開風扇十分鐘 ；確認後用 /schedule_cancel schedule_id:預約ID 測試取消。
- /ai_control command:三分鐘後恢復自動換氣
- /ai_control command:幫我開風扇5分鐘：原本的立即操作流程。

在 Pi 上執行純軟體測試（不需要 GPIO 或 Ollama 執行中）：

```bash
uv run python -m unittest tests.test_scheduler
```

## 語意與限制

- 時間採 Asia/Taipei，支援「十分鐘後」、「半小時後」、「晚上七點」、「明天08:30」、「2027-01-02 19:30」等明確格式。日期範例要替換成未來的日期。時間在接收文字時解析，而不是按確認時重新計時。
- 日期時間必須是未來 30 天內。相對時間與手動控制時長分開解析；時間不明確或已過、重複排程、多段指令不會變成立即控制。部分較自由的用語未支援，請改用明確格式。
- 每筆手動控制仍為1至30分鐘，期限後恢復自動模式；不是保證關閉時間。只有實體／模擬排風扇可操作。
- 仍須確認指令及通過原有使用者、API Token、localhost 驗證。預約執行時使用原有 ControlService，不能強制關閉濃度尚高的風扇。
- 每次監控迴圈最多送出一筆；感測資料無效、控制佇列忙碌時等待。超過預約時間60秒尚未送出的任務標成逾時，不補執行。任務在送交前可取消。
- 實體模式的 SQLite 資料庫位於 logs/schedules.sqlite3；未送出的未來預約可跨正常重啟保存。若送交過程中發生程式中斷而結果未知，標為 unknown，不自動重送。已送交僅表示已進入控制佇列，不表示硬體已響應；用 /devices 和實體觀察確認。
- Demo 使用記憶體資料庫，停止即清除；不讀寫實體預約。
- 監控程序必須運行才能執行預約；請確認 Pi 系統時鐘準確。預約功能本身不新增冷氣或其他家電。
