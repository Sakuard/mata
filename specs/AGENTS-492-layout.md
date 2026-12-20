# AGENTS-492：mata（WatchdogBar）Dynamic Island Liquid Glass Layout Redesign

## 1. 結論（Summary）

1. **權威來源與範圍**：依 `specs/AGENTS-492/mata-ui-motion-spec.md` 重構 `menubar/WatchdogBar.swift`（Dynamic Island `NSPanel`、Liquid Glass 材質、$C(3, n)$ 自適應版面、可捲動 Tickets 元件、游標驅動 Pop-out / Retract 狀態機）；`watchdog.py` 不修改（現有 `snapshot --json` 欄位已足夠，票券主 agent 由 `tickets` 依最高金額推導）。
2. **嚴守 Anti-Slop 規則**：完全移除所有 pill badge（`Active`、`Anthropic`、`OpenAI`、`Google`、`API eq.`）、票券外框膠囊、分段豎條進度條（`SegmentBar`）、多餘時鐘圖示（`clock`）、重複票券圖示（`ticket`）與面板內 `✕` 關閉鈕；啟動預設為 **Dormant**（不常駐展開）；展開／收合過程維持持久視圖層，不重建階層。
3. **Liquid Glass 雙層外框與 $C(3, n)$ 幾何**：採用 Dark Tinted 配色（`#E57A55` / `#EAB154` / `#34C3A4` / `#5B8CFF` / `#34D399` / `#9B87FF` / `#FFBFA0`）、Rex 雙層玻璃外框（macOS 26+ 以 `GlassEffectContainer` + `.glassEffect` 實作，macOS 13–25 提供等價暗色玻璃降級層）與同心雙環儀表（外環 `7d`、內環 `5h`），支援 `n = 3, 2, 1, 0` 與 `Quotas` / `Tickets` / `Cockpit Split` 精確尺寸。
4. **可捲動 Tickets 元件與動態遮罩**：無邊框列（`6×9pt`，圓角 `7pt`）、比例底條（`max(8%, usd / maxUsd)`）、`5pt` provider 色點、等寬截斷 ID、右側 tabular 金額，並以 `ScrollView` + 頂／底動態漸層淡出遮罩呈現，且隨啟用之 $C(3, n)$ 子集過濾並重算總額與 3 色花費條。
5. **非搶焦點原生 HUD 與相容性**：以 borderless non-activating `NSPanel`（`.statusBar + 1`、`NSTrackingArea`、`240ms` grace timer、Pin 鎖定）貼齊螢幕頂部瀏海；同時保留 `MenuBarExtra` 入口與 `--render-preview` 離屏渲染（輸出新舊對照截圖）及既有 `test_watchdog.py` 全部測試通過。

---

## 2. 設計指引整理

### 2.1 版面區塊與順序
1. **Dormant（Bare，預設）**：`154 × 31 pt` 實體瀏海區 + 底緣 `28 × 2 pt` 呼吸虹彩細條。
2. **Peek / Ambient Pill**：`344 × 36 pt`，左側 `● mata` + `14pt` max-load 迷你環 + `%`，右側 7 日總花費 `$`。
3. **Expanded（展開態）**：
   - **Header**：狀態綠點 + `mata` 標題 + Tab / 模式切換（`Quotas` / `Tickets` / `Split`）+ 操作圖示（Pin、Refresh / Top 視窗，**無 `✕` 關閉鈕**）。
   - **Body（依模式與 active 數量 $n$ 變化）**：
     - Radial · `Quotas`（`n = 3`：`640 × 312`；`n = 2`：`506 × 312`）：等寬欄卡片，每張含 `84pt` 同心雙環（外 `7d`、內 `5h`）與 `5h`/`7d` 數值、倒數、估算滿額。
     - Radial · `Quotas`（`n = 1`：`444 × 256`）：單張水平 Hero 分欄卡（左側 `98pt` 雙環，右側 `5h`/`7d` 水平條與細節）。
     - Radial · `Quotas`（`n = 0`：`420 × 210`）：極簡空狀態 + 恢復／連線動作鈕。
     - Radial · `Tickets`（`n = 1..3`：`540 × 318`）：全寬可捲動 `Tickets (7d)` 清單面板。
     - Cockpit Split（`n = 3/2/1`：`676×298` / `628×268` / `588×248`）：左側 `1.28fr` 緊湊 provider 水平條，右側 `1fr` 可捲動 `Tickets (7d)`。
   - **Spend Ribbon**：7 日總花費標題、總金額與 3 色比例花費條（依 active $C(3, n)$ 子集重算）。
   - **Footer**：更新時間（無時鐘圖示）+ Swipe-to-Sync 滑動同步膠囊（向右滑動 `106pt` 觸發同步與掃描動效）。

### 2.2 元件規範
- **同心雙環儀表（`ConcentricQuotaGauge`）**：外環 `7d`、內環 `5h`，起點旋轉 `-90°`，`lineCap: .round`，展開時從 `0%` 動畫填至目標值。
- **Recessed Inner Pane（`.glass-pane`）**：圓角 `15pt`、內距 `12×13pt`、底色 `white 4.5%`（hover `7.2%`）、頂部 `0.8pt` 高光線 `white 16%`。
- **Tickets 列**：無外框、`padding: 6×9pt`、圓角 `7pt`、底層比例填色條（`white 6.8%`，寬度 `max(8%, usd / maxUsd)`）、`5pt` provider 色點、左側等寬截斷票號／標題、右側 tabular 金額。
- **禁止元件（Anti-Slop）**：`TagPill`、`Active` badge、provider pill badge、`API eq.` pill、`SegmentBar`（豎條）、時鐘 icon、重複票券 icon、`✕` 關閉鈕。

### 2.3 狀態與動效（Motion State Machine）
- `DORMANT` ──(游標靠近 `<155pt`)──► proximity horizon glow（`opacity 0.38`）
- `DORMANT` ──(`mouseEntered`)──► `EXPANDED`（Hover Auto）或 `PEEK`（Hover Peek）
- `PEEK` ──(點擊)──► `EXPANDED`
- `EXPANDED` ──(`mouseExited` + `240ms` grace timer)──► `DORMANT`（若 `pinned == true` 則阻擋收合）
- 彈簧曲線：
  - Pop-out：`.spring(response: 0.52, dampingFraction: 0.78)`
  - Retract：`.spring(response: 0.38, dampingFraction: 0.94)`
  - Content Fade / Unblur：`.easeOut(duration: 0.34)`
- 進場編排：Shell 形變 + Horizon Glow（0ms）→ Wireframe Blueprint 2px 掃描線（0–515ms）→ 內容錯開浮現（Header 40ms、Tile 1/2/3 85/130/175ms、Spend Ribbon 170ms、Footer 200ms）→ 環／條資料填充（120–760ms）→ 游標鏡面聚光燈（`260pt` 徑向光暈）。

### 2.4 顏色與字體 Token
| Token | 色碼 / 值 | 用途 |
| :--- | :--- | :--- |
| `coral` | `#E57A55` | Claude Code 主色 / 5h 環 / 花費占比 |
| `amber` | `#EAB154` | Claude Code 7d 環 |
| `teal` | `#34C3A4` | Codex 主色 / 雙環 / 花費占比 |
| `blue` | `#5B8CFF` | Antigravity 主色 / 雙環 / 花費占比 |
| `emerald` | `#34D399` | Live 狀態點（`6.5pt`，柔光 `rgba(52,211,153,0.8)`） |
| `violet` | `#9B87FF` | Horizon 光暈與藍圖掃描線 |
| `peach` | `#FFBFA0` | Horizon 頂光與 Pin 啟用色 |
| Primary text | `#F4F5F8` | 標題、主要百分比、總金額 |
| Secondary text | `rgba(244,245,248,0.50–0.75)` | `5h`/`7d` 標籤、倒數、輔助文字 |

- 字體：UI 使用系統 SF Pro（`.default`）；標籤與票號使用 SF Mono（`.monospaced`）；所有數字必加 `.monospacedDigit()`。

### 2.5 間距與外框層級
- **Rex Outer Double Glass Frame**：padding `top: 0, leading: 5, bottom: 5, trailing: 5`，底圓角 `28pt`，底色 `white 5.5%`，陰影 `radius: 45, y: 17, black 62%`。
- **Inner Morphing Island Shell**：底圓角 `14pt`（dormant）→ `18pt`（peek）→ `23pt`（expanded），深色漸層 `rgba(20,23,34,0.74)` → `rgba(11,13,20,0.84)` + `1.2pt` 虹彩邊框。
- **Recessed Panes**：圓角 `15pt`，內距 `12pt` 垂直 / `13pt` 水平，欄位間距 `10pt`。

---

## 3. 資料來源（`watchdog.py`）
- **無須修改 `watchdog.py`**。現有 `snapshot --json` 提供：
  - `agents[].windows[]`（`5h`、`week`、`gemini-5h`、`gemini-weekly`，過濾 `3p-*`）
  - `usd_7d`、`usd_by_agent_7d`
  - `ticket_totals_7d`、`tickets`（供推導每張票券的主導 `agent` 色點與子集過濾）、`sessions_7d_unassigned`
- 固定測試資料使用 `menubar/fixture-snapshot.json`。

---

## 4. BDD 驗收情境

- AGENTS-492-S1：Anti-Slop 規則檢查
  GIVEN: `menubar/WatchdogBar.swift` 與 `menubar/fixture-snapshot.json`
  WHEN: 檢查 HUD／Dropdown 視圖實作
  THEN: 不得出現 `TagPill`、`"API eq."`、`SegmentBar`、`"Active"` 狀態膠囊、面板內關閉鈕（`xmark`）、時鐘圖示（`Image(systemName: "clock")`）與票券列表重複票券圖示（`Image(systemName: "ticket")`）
  AND: 啟動預設狀態為 `.dormant`，不會自動展開面板

- AGENTS-492-S2：Liquid Glass 配色與材質 Token
  GIVEN: `menubar/WatchdogBar.swift` 定義的 `Palette` 與玻璃層級
  WHEN: 檢查色彩與材質常數
  THEN: 具備規格色碼 `#E57A55`（coral）、`#EAB154`（amber）、`#34C3A4`（teal）、`#5B8CFF`（blue）、`#34D399`（emerald）、`#9B87FF`（violet）、`#FFBFA0`（peach）、`#F4F5F8`（primary text）
  AND: 實作 Rex 外層雙玻璃框（`0 5 5 5` padding、底圓角 `28`）、內層變形殼（底圓角 `14`/`18`/`23`）與 macOS 26 `GlassEffectContainer` / `.glassEffect` 條件分支

- AGENTS-492-S3：$C(3, n)$ 自適應幾何尺寸
  GIVEN: `IslandGeometry.size(state:mode:tab:activeCount:)`
  WHEN: 查詢各狀態與 `activeCount`（`n = 3, 2, 1, 0`）的寬高
  THEN: Dormant 為 `154×31`，Peek 為 `344×36`，Radial Quotas 為 `640×312`（n=3）、`506×312`（n=2）、`444×256`（n=1）、`420×210`（n=0）
  AND: Radial Tickets 為 `540×318`，Cockpit Split 為 `676×298`（n=3）、`628×268`（n=2）、`588×248`（n=1）

- AGENTS-492-S4：同心雙環儀表（外環 7d、內環 5h）
  GIVEN: `fixture-snapshot.json` 的 cc / cx / gm 額度資料
  WHEN: 渲染 `Quotas` 分頁（`n = 3, 2` 為 `84pt` 雙環，`n = 1` 為 `98pt` Hero 雙環）
  THEN: 外環綁定 `7d`（week / gemini-weekly）百分比、內環綁定 `5h`（5h / gemini-5h）百分比，起點皆旋轉 `-90°` 且端點為 `.round`
  AND: cc 外環使用 `amber`（`#EAB154`）、內環使用 `coral`（`#E57A55`）；cx 使用 `teal`；gm 使用 `blue`

- AGENTS-492-S5：可捲動 Tickets 元件、比例底條與子集過濾
  GIVEN: `fixture-snapshot.json`（含 ≥8 筆 `ticket_totals_7d` 與未歸票 sessions）
  WHEN: 計算 Tickets 清單與套用啟用 agent 子集過濾
  THEN: 每列無膠囊外框、具備比例底條寬度 `max(0.08, usd / maxUsd)`、`5pt` provider 色點、等寬截斷 ID 與 tabular 金額
  AND: 使用 `ScrollView(.vertical, showsIndicators: true)` 搭配動態邊緣淡出遮罩；過濾子集時自動重算顯示列、總額與 3 色花費條

- AGENTS-492-S6：Dynamic Island 狀態機與 240ms Grace Timer
  GIVEN: `IslandStateMachine` 初始處於 `.dormant` 且 `pinned == false`
  WHEN: 依序觸發游標靠近（`<155pt`）、`mouseEntered`、`mouseExited`、以及 `pinned == true` 後的 `mouseExited`
  THEN: 游標靠近時 proximity glow 為 `0.38`；`mouseEntered` 依模式進入 `.expanded`（Hover Auto）或 `.peek`（Hover Peek）；`peek` 點擊進入 `.expanded`
  AND: `mouseExited` 需等待 `240ms` 才收合回 `.dormant`，期間重新進入會取消收合；`pinned == true` 時阻擋自動收合

- AGENTS-492-S7：原生 NSPanel 與離屏預覽截圖
  GIVEN: 編譯完成的 `menubar/WatchdogBar.app`
  WHEN: 執行 `WatchdogBar --render-preview <dir> --fixture menubar/fixture-snapshot.json`
  THEN: 成功輸出 `dropdown.png`、`window.png` 及各 $C(3,n)$ / 模式預覽圖且 exit code 為 0
  AND: 視窗託管使用非搶焦點 `NSPanel`（`.borderless`、`.nonactivatingPanel`、`.statusBar + 1`）與 `NSTrackingArea`

---

## 5. 待確認項目（因缺少 `mata-simulator.html` 而保留不猜測）

1. **Header 控制項精確排列與文案**：`Quotas` / `Tickets` 分頁、Radial / Cockpit Split 切換、Pin 按鈕、開啟 `watchdog top` 按鈕與 Hover Auto / Hover Peek 切換的精確圖示與順序，待補回 `mata-simulator.html` 後校準。
2. **Swipe-to-Sync 膠囊細節**：規格載明向右滑動 `106pt` 與 shimmer／藍圖掃描回饋，但未載明軌道總寬、高度與預設提示文案；目前採簡潔比例實作（寬 `136pt`、高 `24pt`），待確認。
3. **同心雙環細部尺寸**：`84pt` 與 `98pt` 雙環的精確線寬（stroke width）、內外環半徑間距與圓心字級，以及 `28×2pt` 呼吸細條的週期秒數，目前採視覺協調值（線寬 `6pt`/`5pt`、呼吸 `2.8s`），待 simulator 校準。
4. **Empty State（`n = 0`）文案與動作**：規格載明「Minimal empty state + restore/connect action button」，但未定義按鈕具體動作；目前實作為恢復所有已偵測 provider 顯示並重新整理 snapshot。
5. **Wireframe Blueprint SVG 路徑座標**：規格描述依 $C(3,n)$ 欄數繪製 hairline 線框並以 `2px` 掃描線由上往下掃過；目前以程式依欄數生成對應比例矩形／圓環線框，待 simulator 校準精確節點。
6. **`ticket_totals_7d` 缺 `agent` 欄位時的子集歸屬**：當 `ticket_totals_7d` 某票號未出現在 `tickets` 明細時（如 fixture 中的 `AGENTS-384`～`389`），無法精確歸屬單一 provider；目前在全選時顯示（灰點）並在篩選單一子集時排除未歸屬票券，或待確認是否改由 `watchdog.py` 補上 `agent` 欄位。

---

## 6. 測試策略
- 在 `test_watchdog.py` 新增 `AGENTS-492` BDD 測試（S1～S7），涵蓋靜態規範檢查（Anti-Slop、Palette、NSPanel/NSTrackingArea）、執行 `WatchdogBar --self-test` 驗證 Swift 側幾何／狀態機／雙環資料／Tickets 底條與子集過濾邏輯，以及驗證 `--render-preview` 產出有效 PNG。
- 既有 `test_watchdog.py` 全部 49 個測試維持全過。

---

## 7. ASCII Layout 圖

### 7.1 Dormant (Bare: 154 × 31 pt) & Peek (344 × 36 pt)
```
          ┌──────────────────────┐
          │    (camera notch)    │   154 × 31 pt
          └──────── ═══ ─────────┘   <- 28×2pt breathing iridescent sliver

  ┌──────────────────────────────────────────┐
  │ ● mata  ◔ 21%                    $199.16 │   344 × 36 pt
  └──────────────────────────────────────────┘
```

### 7.2 Expanded · Radial · Quotas (`n = 3`: 640 × 312 pt)
```
╔══════════════════════════════════════════════════════════════════════╗  Rex Outer (pad 0 5 5 5, r=28)
║ ┌──────────────────────────────────────────────────────────────────┐ ║  Inner Shell (r=23, iridescent rim)
║ │ ● mata   [Quotas | Tickets]  [Split]              [📌] [⌘] [↻] │ ║  Header (no ✕ button)
║ │                                                                  │ ║
║ │ ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐  │ ║
║ │ │ Claude Code      │ │ Codex            │ │ Antigravity      │  │ ║
║ │ │     ╭────╮       │ │     ╭────╮       │ │     ╭────╮       │  │ ║  84pt concentric dual-ring
║ │ │    │ ╭──╮ │      │ │    │ ╭──╮ │      │ │    │ ╭──╮ │      │  │ ║  outer = 7d, inner = 5h
║ │ │    │ │21%│ │     │ │    │ │ 1%│ │     │ │    │ │ 5%│ │     │  │ ║
║ │ │    │ ╰──╯ │      │ │    │ ╰──╯ │      │ │    │ ╰──╯ │      │  │ ║
║ │ │     ╰────╯       │ │     ╰────╯       │ │     ╰────╯       │  │ ║
║ │ │ 5h 21% · 3h 45m  │ │ 5h  1% · 1h 05m  │ │ 5h  5% · 4h 35m  │  │ ║
║ │ │ 7d  4% · 6d 6h   │ │ 7d 10% · 5d 18h  │ │ 7d  5% · 6d 9h   │  │ ║
║ │ └──────────────────┘ └──────────────────┘ └──────────────────┘  │ ║
║ │                                                                  │ ║
║ │ 7-Day Spend                                              $199.16 │ ║
║ │ ███████████████████████ ███████████ ██████ ░░                    │ ║  3-color spend ribbon
║ │                                                                  │ ║
║ │ Updated 17:54:52                              [ (●) swipe sync ] │ ║  Footer (no clock icon)
║ └──────────────────────────────────────────────────────────────────┘ ║
╚══════════════════════════════════════════════════════════════════════╝
```

### 7.3 Expanded · Radial · Quotas (`n = 1` Hero: 444 × 256 pt)
```
╔════════════════════════════════════════════════╗
║ ┌────────────────────────────────────────────┐ ║
║ │ ● mata   [Quotas | Tickets]       [📌] [⌘] │ ║
║ │ ┌────────────────────────────────────────┐ │ ║
║ │ │   ╭──────╮   Claude Code               │ │ ║
║ │ │  │ ╭────╮ │  5h  21%   3h 45m   ≈ $33  │ │ ║  98pt dual-ring left
║ │ │  │ │21% │ │  ████░░░░░░░░░░░░░░░░░░░░  │ │ ║  5h/7d bars right
║ │ │  │ ╰────╯ │  7d   4%   6d 6h   ≈ $304  │ │ ║
║ │ │   ╰──────╯   █░░░░░░░░░░░░░░░░░░░░░░░  │ │ ║
║ │ └────────────────────────────────────────┘ │ ║
║ │ 7-Day Spend                        $103.56 │ ║
║ │ Updated 17:54:52         [ (●) swipe sync ]│ ║
║ └────────────────────────────────────────────┘ ║
╚════════════════════════════════════════════════╝
```

### 7.4 Expanded · Cockpit Split (`n = 3`: 676 × 298 pt)
```
╔═════════════════════════════════════════════════════════════════════════╗
║ ┌─────────────────────────────────────────────────────────────────────┐ ║
║ │ ● mata   [Radial | Split]                             [📌] [⌘] [↻] │ ║
║ │ ┌───────────────────────────────┐ ┌───────────────────────────────┐ │ ║
║ │ │ Claude Code    5h 21%  7d  4% │ │ Tickets (7d)          $199.16 │ │ ║
║ │ │ ████░░░░░░░░░░ 3h 45m  ≈ $33  │ │ ▒● 重構 watchdog…     $74.31 │ │ ║  underlay fill bar
║ │ │                               │ │ ▒● Investigate flaky… $52.40 │ │ ║  5px provider dot
║ │ │ Codex          5h  1%  7d 10% │ │ ▒● cc c9d0e1f2        $31.20 │ │ ║  borderless row
║ │ │ ░█░░░░░░░░░░░░ 1h 05m  ≈ $2   │ │ ▒● Antigravity: sum…  $19.60 │ │ ║  dynamic edge fade
║ │ │                               │ │ ▒● AGENTS-377          $2.96 │ │ ║  ScrollView
║ │ │ Antigravity    5h  5%  7d  5% │ │ ░░░░░░░░░ (edge fade) ░░░░░░ │ │ ║
║ │ │ ██░░░░░░░░░░░░ 4h 35m     —   │ └───────────────────────────────┘ │ ║
║ │ └───────────────────────────────┘                                   │ ║
║ │ █████████████████████ ██████████ █████ ░░    Updated 17:54 [● sync] │ ║
║ └─────────────────────────────────────────────────────────────────────┘ ║
╚═════════════════════════════════════════════════════════════════════════╝
```

---

## 8. 新舊對照截圖說明（固定資料：`menubar/fixture-snapshot.json`）

| 項目 | 截圖檔 | 變更重點 |
| :--- | :--- | :--- |
| 舊版 Dropdown | `specs/AGENTS-492/before/dropdown.png` | 縱向 480pt 卡片，含 `Active` / `Anthropic` / `OpenAI` / `Google` / `API eq.` pill badge、分段豎條進度條、時鐘與票券圖示、右上角 `✕` 關閉鈕 |
| 新版 Dropdown / Radial (`n=3`) | `specs/AGENTS-492/after/dropdown.png`、`specs/AGENTS-492/after/island-radial-3.png` | 640×312pt Rex 雙層玻璃外框 + 虹彩邊框、3 欄 `84pt` 同心雙環儀表（外 `7d`、內 `5h`）、移除全部 Anti-Slop 元件、底部 3 色花費條與 Swipe-to-Sync 膠囊 |
| 新版 Radial (`n=2` / `n=1` / `n=0`) | `specs/AGENTS-492/after/island-radial-2.png`、`island-radial-1.png`、`island-radial-0.png` | 完整 $C(3,n)$ 尺寸（`506×312`、`444×256` Hero 橫向分欄卡配 `98pt` 雙環、`420×210` 空狀態 + Restore 按鈕），且總額與花費條依啟用子集即時重算 |
| 新版 Tickets 分頁與 Cockpit Split | `specs/AGENTS-492/after/island-tickets.png`、`specs/AGENTS-492/after/island-split-3.png` | 540×318pt 全寬可捲動 Tickets 與 676×298pt 雙欄 Cockpit Split；無框列 + 比例底條 + `5pt` provider 色點 + 底部動態淡出遮罩 |
| 新版 Dormant & Peek | `specs/AGENTS-492/after/island-dormant.png`、`specs/AGENTS-492/after/island-peek.png` | 預設啟動為 `154×31pt` Dormant 瀏海 + `28×2pt` 呼吸虹彩細條；Peek 為 `344×36pt` 精簡條（`● mata` + `14pt` 迷你環 + 7d 總額） |
| 舊／新版 Top Window | `specs/AGENTS-492/before/window.png`、`specs/AGENTS-492/after/window.png` | 同步套用 Dark Tinted Liquid Glass 配色與去膠囊樣式 |

