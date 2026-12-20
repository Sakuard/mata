# AGENTS-493：mata Dynamic Island 展開條件收斂＋收起時顯示 usage %

## 1. 結論（Summary）

1. **展開條件嚴格收斂至可見 Island 幾何**：移除 `IslandTrackingHostView` 在 `NSTrackingArea` 中使用整個 `720×380` panel bounds 與 `.inVisibleRect` 的做法，改為動態追蹤「目前可見 island 形狀」的 `hitRect`（收起時為 compact bar 實際尺寸、展開後為含 Rex 外框的實際尺寸）；游標位於 bar 外透明區（例如距 bar 100pt）絕不觸發展開，離開可見區後仍維持 `240ms` grace timer 收合。
2. **透明區點擊穿透到底下視窗**：`IslandTrackingHostView.hitTest(_:)` 在座標落於 `currentHitRect()` 之外時回傳 `nil`，並搭配 `NSPanel.ignoresMouseEvents` 隨游標是否位於可見 `hitRect` 內即時切換，確保透明區不攔截點擊與滑鼠事件，使用者可直接點擊底層視窗。
3. **收起態（Dormant）顯示 Compact Usage %（含實體瀏海自適應分邊）**：收起狀態沿用原 menu bar `TitleRule(snap)` 同一份 snapshot 資料，顯示各 provider logo（`ToolGlyph`，沿用 `menubar/assets`）與對應 5h usage `%`（套用各 provider 配色）及狀態點；無瀏海螢幕置中排列（3 provider 為 `234×31pt`）；有實體瀏海螢幕（動態從 `NSScreen.auxiliaryTopLeftArea` / `auxiliaryTopRightArea` 與 `safeAreaInsets.top` 讀取寬高，絕不寫死）時，將資訊平均分置於瀏海兩側（例：左側狀態點＋cc、右側 cx＋gm），中間留出瀏海寬度、高度對齊瀏海高度、黑底與瀏海融為一體，hit 區涵蓋整條（含瀏海段）。
4. **Proximity 光暈與展開解耦**：游標距離瀏海 `<155pt` 時仍可觸發 `proximityGlow`（`0.38`）作為視覺微光提示，但絕不觸發 `mouseEntered()` 或任何展開狀態轉換。

---

## 2. 設計細節

### 2.1 可見區域（Hit Rect）計算
- Panel 維持 `720 × 380 pt` 置中於螢幕頂部瀏海（`centerX`, `screen.frame.maxY`），AppKit 座標原點在左下角，因此可見 island 頂緣對齊 `y = bounds.height`（`380`），水平置中於 `x = (bounds.width - visibleSize.width) / 2`。
- `IslandGeometry.hitSize(state:mode:tab:activeCount:dormantPartCount:)`:
  - `.dormant`：`IslandGeometry.dormantSize(partCount: dormantPartCount)`（`partCount == 0` 為 `154×31`；`partCount > 0` 為 `max(154, 52 + partCount * 54 + max(0, partCount - 1) * 10) × 31`，例如 3 個 provider 為 `234×31`）。
  - `.peek`：`344 × 36`。
  - `.expanded`：`IslandGeometry.size(...)` 加上 Rex 外框 padding（寬 `+10`、高 `+5`）。

### 2.2 滑鼠事件與點擊穿透
- `IslandTrackingHostView.hitTest(_:)`: 將座標轉入自身座標系後檢查 `currentHitRect().contains(local)`，若為 `false` 直接回傳 `nil`。
- `IslandTrackingHostView.updateTrackingAreas()`: 以 `rect: currentHitRect()` 建立 `NSTrackingArea`（選項 `[.mouseEnteredAndExited, .mouseMoved, .activeAlways]`，**不使用 `.inVisibleRect`**），並在狀態或資料改變時更新。
- `DynamicIslandPanelController`: 監聽游標移動，依 `currentHitRect().contains(ptInPanel)` 即時設定 `panel.ignoresMouseEvents = !inside` 並呼叫 `host.handlePointerMove(pointInView:)`，確保游標位於透明區時點擊 100% 穿透底層視窗，進入可見區時立即接手互動並觸發展開。

### 2.3 收起態（Dormant）Compact 資訊
- 資料來源：與原 menu bar `titleImage` 完全一致，使用 `TitleRule(model.snap)`（過濾 `3p-*`，優先取 `window_minutes == 300` 的 `used_percent`，其次 `10080` 並附 `w`）。
- 視覺元素：狀態圓點（`5.5pt`，`rule.dot`）＋ 各 provider 的 `ToolGlyph(agent:size: 12)` ＋ tabular 等寬數字 `%`（`agentColor(agent)`），底緣保留 `28×2pt` 呼吸虹彩細條。

---

## 3. BDD 驗收情境

- AGENTS-493-S1：收起時游標位於 bar 外 100pt 不展開（光暈不觸發展開）
  GIVEN: `IslandTrackingHostView`（`720×380`）與 `IslandStateMachine` 處於 `.dormant` 且載入 `menubar/fixture-snapshot.json`
  WHEN: 游標移動至收起 bar 下方 `100pt` 或左側 `100pt` 的透明區域
  THEN: `IslandStateMachine.state` 維持 `.dormant`，不會切換為 `.expanded` 或 `.peek`
  AND: 若游標距離瀏海中心 `<155pt`，`proximityGlow` 可維持 `0.38`，但仍不得觸發展開

- AGENTS-493-S2：游標進入可見 bar 內才展開，離開後走 240ms grace 收合
  GIVEN: `IslandTrackingHostView` 與 `IslandStateMachine` 處於 `.dormant`（`hoverMode == .hoverAuto`）
  WHEN: 游標移入 `currentHitRect()`（收起 bar 實際範圍內）
  THEN: `IslandStateMachine.state` 立即轉換為 `.expanded`，且 `currentHitRect()` 同步擴大為展開後的 island 尺寸
  AND: 游標移出展開後 `currentHitRect()` 時，於 `240ms` grace 期間維持 `.expanded`，逾時後收合回 `.dormant`

- AGENTS-493-S3：透明區不攔截滑鼠事件，點擊可穿透到底下視窗
  GIVEN: `IslandTrackingHostView`（`720×380`）處於 `.dormant` 或 `.expanded` 狀態
  WHEN: 對可見 `currentHitRect()` 外的透明區域呼叫 `hitTest(_:)`
  THEN: `hitTest(_:)` 回傳 `nil`，且可見 `currentHitRect()` 內呼叫 `hitTest(_:)` 回傳非 `nil`
  AND: `NSTrackingArea` 不使用 `.inVisibleRect`，且 `DynamicIslandPanelController` 於游標在透明區時將 `panel.ignoresMouseEvents` 設為 `true`

- AGENTS-493-S4：收起畫面顯示各 provider logo 與 5h usage %
  GIVEN: 載入 `menubar/fixture-snapshot.json`（含 `cc 21%`、`cx 1%`、`gm 5%`）
  WHEN: 檢視收起態（`.dormant`）資料模型與預覽截圖 `island-dormant.png`
  THEN: 收起畫面包含三個 `%` 文字（`21%`、`1%`、`5%`）、對應 provider 顏色與 `ToolGlyph` logo
  AND: 無瀏海螢幕時收起 bar 寬度依內容自適應（3 個 provider 大於 `154pt`）並水平置中於頂部

- AGENTS-493-S5：有實體瀏海螢幕時收起資訊分置兩側、不與瀏海重疊
  GIVEN: 螢幕具實體瀏海（由 `NSScreen` 動態取得 `auxiliaryTopLeftArea` / `auxiliaryTopRightArea` 寬度與 `safeAreaInsets.top` 高度，例如寬 `208pt`、高 `37.5pt`）且載入 `menubar/fixture-snapshot.json`
  WHEN: 計算收起態 bar 幾何、hit 區與各 provider `%` 文字的 frame
  THEN: 所有 `%` 文字的 frame 皆不與瀏海 rect 重疊（左側為狀態點＋`cc`，右側為 `cx`、`gm`）
  AND: bar 高度對齊瀏海高度（`37.5pt`）、寬度涵蓋雙翼＋瀏海段，hit 區等於整條（含瀏海段）且透明區 `hitTest` 仍為 `nil`

---

## 4. 測試策略
- 在 `test_watchdog.py` 新增 `AGENTS-493` 測試，呼叫編譯後的 `WatchdogBar --self-test island_hover --fixture menubar/fixture-snapshot.json` 驗證 S1～S4，並檢查 `WatchdogBar.swift` 移除 `.inVisibleRect`、實作 `hitTest` 與 `ignoresMouseEvents`，同時確認 `--render-preview` 成功產出 `island-dormant.png` 等截圖。
- 維持 `test_watchdog.py` 全部既有測試與 `menubar/build.sh` 通過。

---

## 7. ASCII Flow：游標位置 → 狀態

```
Screen Cursor (x, y)
       │
       ▼
Convert to Panel / Host View coords (ptInPanel)
       │
       ├──► ptInPanel OUTSIDE currentHitRect()
       │          │
       │          ├──► hitTest(pt) == nil
       │          ├──► panel.ignoresMouseEvents = true  (clicks pass through to underlying window)
       │          │
       │          ├──► if was inside hitRect:
       │          │        └─► mouseExited() ─► 240ms grace timer ─► DORMANT (unless pinned)
       │          │
       │          └──► if state == DORMANT:
       │                   ├─ dist < 155pt ─► proximityGlow = 0.38  (NO expand)
       │                   └─ dist >= 155pt ─► proximityGlow = 0.0  (NO expand)
       │
       └──► ptInPanel INSIDE currentHitRect()
                  │
                  ├──► hitTest(pt) != nil
                  ├──► panel.ignoresMouseEvents = false (interactive HUD)
                  ├──► cancelRetract() + update pointerNorm
                  └──► if newly entered:
                           ├─ hoverAuto ─► EXPANDED  (hitRect grows to expanded island)
                           └─ hoverPeek ─► PEEK      (hitRect = 344×36; click ─► EXPANDED)
```

### Dormant Compact Bar Layout (3 providers: 234 × 31 pt, centered on notch)
```
        ┌──────────────────────────────────────┐
        │ ● [C] 21%   [O] 1%   [A] 5%          │   234 × 31 pt
        └─────────────── ═══ ──────────────────┘   <- 28×2pt breathing iridescent sliver
```
