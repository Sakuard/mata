# AGENTS-567：mata 主動向 codex 查帳號即時額度

## 結論
1. mata 透過 `codex app-server` 的 stdio JSON-RPC（`initialize` → `initialized` → `account/rateLimits/read`，逾時 15 秒）主動查詢整個帳號的即時 5 小時與每週額度，不讀取 `~/.codex/auth.json` 或任何 token，也不消耗模型額度。
2. 查詢結果寫入現有 `quota` 表（`agent='cx'`），並對 `resets_at` 允許小幅誤差（±5 秒內視為同一個 window instance），避免不同來源差 1 秒而被拆成新 window。
3. 查詢頻率以 DB `cx_poll_state` 表控管（最多每 5 分鐘一次，搭配 SQLite `BEGIN IMMEDIATE` 原子搶鎖避免多程序重複查），且由 `snapshot` / `top` 在背景非同步觸發，絕不卡住畫面更新；結束或逾時一律終止並回收 `codex app-server` 程序。
4. 查詢失敗時寫入一行不含敏感資訊的錯誤原因，沿用最後一筆資料，並在 terminal（`watchdog top`）與 menu bar（`WatchdogBar`）顯示資料時間；若帳號有可用免費重置（`rateLimitResetCredits`），僅顯示可用次數與到期時間，絕不儲存 `accountId` / credit `id` 或自動使用。

## Flow

```
每 5 分鐘（由 snapshot / top 非同步觸發，或 poll-cx 直接執行）
  ▼
檢查 DB cx_poll_state（BEGIN IMMEDIATE 搶鎖；< 5 分鐘或進行中則略過）
  ▼
尋找 codex（PATH + /opt/homebrew/bin 等常見路徑）
  ▼
啟動 codex app-server（獨立 process group，逾時 15 秒）
  ├─ initialize → initialized → account/rateLimits/read
  ├─ 成功 → 寫入 quota 表（agent='cx'，resets_at ±5s 歸併）
  │         更新 cx_poll_state（last_success_at、reset_credits_count/expires_at）
  │         畫面（terminal + menu bar）讀最新一筆 + 資料時間 + 免費重置提醒
  └─ 失敗 → 記一行無敏感內容的錯誤原因，保留舊 quota 資料
            畫面沿用最後一筆並標示它的資料時間，其餘功能不受影響
  ▼
finally：關閉 stdin、SIGTERM → SIGKILL 結束 process group 並 wait()，不留程序
```

## 資料與介面設計

### 1. DB 變更（`usage.db`，idempotent）
新增 `cx_poll_state` 表：
- `agent TEXT PRIMARY KEY`（固定 `'cx'`）
- `last_attempt_at REAL`：上次開始嘗試查詢的時間（epoch 秒）
- `last_success_at REAL`：上次查詢成功的時間（epoch 秒）
- `in_progress_until REAL`：執行中租約到期時間（避免多程序重複查）
- `last_error TEXT`：最近一次失敗原因（單行、不含敏感資料）
- `reset_credits_count INTEGER`：可用免費重置次數（`rateLimitResetCredits.availableCount`）
- `reset_credits_expires_at INTEGER`：最早到期時間（epoch 秒，或 `NULL`）

寫入 `quota` 欄位對應（`agent='cx'`，`bucket=NULL`，`ts` 為查詢當下 epoch 秒）：
- `usedPercent` → `used_percent`
- `windowDurationMins` → `window_minutes`
- `resetsAt` → `resets_at`（若已有同 window 且 `|resets_at - new| ≤ 5` 秒，對齊舊值；讀取時 `windows()` / `week_estimates()` / `report()` 亦以 ±5 秒歸併）
- `planType` → `plan_type`

### 2. Snapshot JSON（向後相容新增欄位）
每個 `agents[]` 項目新增可選欄位：
- `quota_updated_at`: `string | null`（該 agent 最新一筆 quota 的資料時間，Asia/Taipei `YYYY-MM-DD HH:MM`）
- `reset_credits`: `{"available_count": int, "expires_at": string | null, "expires_at_epoch": int | null} | null`（僅於 `available_count > 0` 時提供，絕不含 `id`）

### 3. 顯示規則
- **Terminal (`watchdog top`)**：
  - agent 標題行顯示資料時間（`as of YYYY-MM-DD HH:MM`）。
  - 若有可用免費重置，在該 agent 的 window 下方顯示一行：`reset credits: N available (expires YYYY-MM-DD HH:MM)`（無到期日則略過括號）。
- **Menu Bar (`WatchdogBar.swift`)**：
  - Dynamic Island（Radial 與 Cockpit Split）及 `watchdog top` 視窗的 provider 卡片顯示資料時間（`MM-DD HH:MM`）。
  - 若有可用免費重置，顯示可用次數與到期時間。

### 4. 安全與隱私
- 絕不讀取、印出或記錄 `~/.codex/auth.json` 與任何 token。
- `accountId` 與 `rateLimitResetCredits.credits[].id` 絕不寫入 DB、snapshot JSON 或 log。
- 絕不呼叫 `account/rateLimitResetCredit/consume` 或任何會消耗免費重置的 RPC method。
- 失敗原因僅記錄精簡單行訊息（如 `codex not found`、`timeout after 15s`、`rpc error`、`invalid response format`）。

## BDD

- S01：其他電腦用掉的額度看得到
  GIVEN: 這台一段時間沒跑 codex
  WHEN: 定時查詢成功
  THEN: mata 顯示帳號目前的 5 小時與每週用量
  AND: 顯示資料時間

- S02：查詢失敗
  GIVEN: codex 沒登入、逾時或回覆格式改變
  WHEN: 定時查詢執行
  THEN: 沿用最後一筆資料並標示它的時間
  AND: mata 其他功能不受影響

- S03：不留下程序
  GIVEN: 查詢結束或逾時
  WHEN: 檢查程序
  THEN: 這次啟動的 codex app-server 已結束

- S04：免費重置提醒
  GIVEN: 帳號有可用的免費重置
  WHEN: 顯示 codex 額度
  THEN: 顯示可用次數與到期時間
  AND: mata 不會自動使用它
