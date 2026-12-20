# AGENTS-494：mata Island 瀏海呼吸燈＋Horizon Glow，拔掉綠燈

## 1. 結論（Summary）

1. **兩層光效架構（依 `specs/AGENTS-494/island.md`）**：
   - **Layer 1 — Dormant Breathing Sliver（`NotchBreathingSliver`）**：寬 `22 ↔ 38pt`、高 `2pt` 全圓角膠囊、底部離瀏海底 `3pt`、水平置中於瀏海中心，漸層為 `rgba(130,170,255,0) → rgba(185,170,255,0.80) → rgba(255,195,165,0.85) → rgba(130,170,255,0)`，週期 `3.4s` ease-in-out（`opacity 0.32 ↔ 0.85`）。**有瀏海與無瀏海螢幕皆顯示**（移除先前僅 `!notch.hasNotch` 顯示的限制）。非 dormant 狀態下於 `250ms` 內平滑淡出並**暫停呼吸動畫**（`TimelineView(.animation(paused: !isDormant || previewMode))`）以避免耗電。
   - **Layer 2 — Horizon Glow（`HorizonGlowView`）**：`420 × 120pt` 橢圓、`top: -12pt` 水平置中、`blur(22)`、放射漸層（`ellipse at 50% 20%`：`rgba(255,198,165,0.48) 0% → rgba(148,130,255,0.38) 32% → rgba(75,118,255,0.16) 58% → transparent 78%`），依狀態切換 `opacity` 與 `scale`（Dormant `0 / 0.70` → Proximity `0.38 / 0.70` → Peek `0.55 / 0.95` → Expanded `0.92 / 1.48`）。
2. **拔掉綠燈（避免誤認相機指示燈）**：移除 `dormantLayer`（有瀏海左翼與無瀏海版）、`peekLayer`、`expandedLayer` 標頭在正常狀態下的 emerald / 狀態綠點。正常狀態（`model.error == nil`）**完全不顯示狀態圓點**；僅於 `model.error != nil` 時顯示紅點（`Palette.red`）。
3. **保留 AGENTS-493 互動與動態瀏海約束**：
   - 瀏海尺寸一律由 `NSScreen` 動態讀取（`machine.notch`，本機 `208 × 37.5pt`），不寫死 `154 × 31pt`。
   - 只有游標進入可見 `hitRect` 才觸發展開或 Peek；Proximity 只亮光暈，絕不展開；`hitRect` 之外透明區 `hitTest` 回傳 `nil` 且 `panel.ignoresMouseEvents = true`。
   - 所有光效皆設 `.allowsHitTesting(false)`。
   - 收起態 logo + 5h `%`（AGENTS-493）保留不動。
4. **免系統授權的游標距離追蹤**：沿用 `NSEvent.addGlobalMonitorForEvents(matching: .mouseMoved)`（搭配 local `.mouseMoved` monitor 與 `NSEvent.mouseLocation`），理由：
   - `.mouseMoved` 事件監聽在 macOS 不觸發輔助使用（Accessibility）、輸入監控（Input Monitoring）或螢幕錄製（Screen Recording）權限請求；
   - 相較於高頻 `Timer` 輪詢 `NSEvent.mouseLocation`，事件驅動在游標靜止時為零喚醒、零額外耗電。

---

## 2. 設計細節

### 2.1 Layer 1：NotchBreathingSliver
- 幾何常數（`IslandGeometry`）：
  - `sliverMinWidth = 22`, `sliverMaxWidth = 38`, `sliverHeight = 2`, `sliverBottomInset = 3`
  - `sliverPeriodSeconds = 3.4`, `sliverMinOpacity = 0.32`, `sliverMaxOpacity = 0.85`, `sliverFadeOutSeconds = 0.25`
- 呼吸函數（`IslandGlowMetrics.sliverState(phase:isDormant:)`）：
  - `phase ∈ [0, 1)`，半週期折返 `h = phase <= 0.5 ? phase * 2 : (1 - phase) * 2`，餘弦緩動 `eased = 0.5 - 0.5 * cos(h * .pi)`。
  - `width = 22 + 16 * eased`，`opacity = isDormant ? (0.32 + 0.53 * eased) : 0`。
- 動畫暫停：使用 `TimelineView(.animation(paused: !isDormant || previewMode))`，當 `!isDormant`（Peek / Expanded）時停止重繪，並以 `.animation(.easeInOut(duration: 0.25), value: isDormant)` 淡出至 `opacity = 0`。
- 座標對齊：於 `dormantLayer`（高度等於 `notch.hasNotch ? notch.height : notchSize.height`、水平置中於 `bounds.midX`）內以 `ZStack(alignment: .bottom)` 搭配 `.padding(.bottom, 3)` 呈現，確保有瀏海時 sliver 中心 `x == notchRect.midX`、底緣 `y == notchRect.minY + 3`。

### 2.2 Layer 2：HorizonGlowView
- 幾何：`Ellipse()` 搭配 `EllipticalGradient`（`center: UnitPoint(x: 0.5, y: 0.2)`），`frame(width: 420, height: 120)`、`.offset(y: -12)`、`.blur(radius: 22)`、`.allowsHitTesting(false)`。
- 漸層色標：
  - `0.00`: `rgba(255, 198, 165, 0.48)`
  - `0.32`: `rgba(148, 130, 255, 0.38)`
  - `0.58`: `rgba(75, 118, 255, 0.16)`
  - `0.78`: `transparent`
- 狀態對應參數（`IslandStateMachine.horizonGlowOpacity` / `horizonGlowScale`）：
  - `Dormant`（距瀏海中心 `≥ 155pt`）：`opacity = 0.0`, `scale = 0.70`
  - `Proximity`（距瀏海中心 `< 155pt` 且仍在 `hitRect` 外）：`opacity = 0.38`, `scale = 0.70`
  - `Peek`（`hoverPeek` 進入 `hitRect`）：`opacity = 0.55`, `scale = 0.95`
  - `Expanded`（`hoverAuto` 進入 `hitRect` 或點擊展開）：`opacity = 0.92`, `scale = 1.48`
- 動畫曲線：opacity `0.48s cubic-bezier(0.22, 1, 0.36, 1)`、scale `0.60s cubic-bezier(0.22, 1.18, 0.36, 1)`。
- 瀏海中心計算修正：`IslandTrackingHostView.handlePointerMove` 使用 `machine.notch.hasNotch ? machine.notch.height : IslandGeometry.notchSize.height` 計算 `notchCenter.y`，不再寫死 `31pt`。

### 2.3 狀態點移除規則
- 共用單一規則 `IslandStatusIndicator.showsDot(error:)` / `statusDotHex(error:)`：
  - `model.error == nil` → 不渲染任何狀態點（`showsDot == false`）
  - `model.error != nil` → 僅渲染 `Palette.red`（`#F87171`）紅點
- 套用於 `dormantLayer`（有瀏海左翼與無瀏海版）、`peekLayer`、`expandedLayer` 標頭。

---

## 3. BDD 驗收情境

- S1：游標距離 200 / 100 / 30pt 對應 Dormant / Proximity / Peek-or-Expanded 光暈參數
  GIVEN: `IslandStateMachine` 與 `IslandTrackingHostView`（`720 × 380`）處於 `.dormant` 並載入 `menubar/fixture-snapshot.json`
  WHEN: 游標分別位於距瀏海中心 `200pt`（bar 外）、`100pt`（bar 外）、`30pt`（bar 內，`hoverPeek` 與 `hoverAuto` 兩種模式）
  THEN: `200pt` 時為 Dormant（glow `opacity == 0.0`、`scale == 0.70`、sliver 呼吸）；`100pt` 時為 Proximity（glow `opacity == 0.38`、`scale == 0.70`、sliver 呼吸）
  AND: `30pt` 進入 `hitRect` 時，`hoverPeek` 切為 Peek（glow `opacity == 0.55`、`scale == 0.95`、sliver 淡出 `opacity == 0`），`hoverAuto` 切為 Expanded（glow `opacity == 0.92`、`scale == 1.48`、sliver 隱藏 `opacity == 0`）

- S2：Proximity 區間僅亮光暈，不觸發展開且維持透明穿透
  GIVEN: `IslandTrackingHostView` 與 `IslandStateMachine` 處於 `.dormant`（`hoverMode == .hoverAuto`）
  WHEN: 游標移動至距瀏海中心 `100pt`（位於 `60–155pt` Proximity 區間且在 `currentHitRect()` 外）
  THEN: `IslandStateMachine.state` 維持 `.dormant`（不會切換為 `.peek` 或 `.expanded`），`horizonGlowOpacity == 0.38`
  AND: 該位置 `hitTest(_:)` 回傳 `nil`，且光效層皆具 `.allowsHitTesting(false)`

- S3：正常狀態拔掉綠燈，僅 error 時顯示紅點
  GIVEN: `DynamicIslandView` 的 `dormantLayer`、`peekLayer`、`expandedLayer` 載入正常 snapshot（`model.error == nil`）
  WHEN: 檢視狀態點顯示規則與視圖實作
  THEN: 正常狀態（`model.error == nil`）下 `dormantLayer`、`peekLayer`、`expandedLayer` 皆不顯示 emerald / 狀態點（`showsDot == false`）
  AND: 當 `model.error != nil` 時，才顯示 `Palette.red` 紅點（`showsDot == true`, `dotHex == "F87171"`）

- S4：有瀏海與無瀏海螢幕皆顯示 Breathing Sliver，幾何對齊實際瀏海
  GIVEN: 螢幕具實體瀏海（由 `NSScreen` 動態取得 `208 × 37.5pt`）或無瀏海（`NotchMetrics.none`）
  WHEN: 計算 Layer 1 Breathing Sliver 在 `720 × 380` panel 內的幾何 frame 與呼吸參數
  THEN: 有瀏海時 sliver 中心 `x` 等於 `notchRect.midX`（`360.0`）、底緣 `minY` 距離 `notchRect.minY` 恰好 `3.0pt`、高度 `2.0pt`、寬度於 `22 ↔ 38pt` 之間、`opacity` 於 `0.32 ↔ 0.85` 之間、週期 `3.4s`
  AND: 非 dormant 狀態下呼吸動畫暫停（`TimelineView(.animation(paused: !isDormant || previewMode))`），且無瀏海螢幕同樣顯示 Breathing Sliver

- S5：Preview 截圖與既有回歸全綠
  GIVEN: 編譯完成之 `WatchdogBar.app`
  WHEN: 執行 `--render-preview` 與 `python3 -m unittest test_watchdog.py`
  THEN: 產出 `island-dormant.png`、`island-dormant-notch.png`、`island-proximity.png`、`island-radial-3.png` 等截圖且皆非空
  AND: AGENTS-492 / AGENTS-493 / AGENTS-494 全部測試通過，且未修改 `watchdog.py`

---

## 4. 測試策略
- 在 `menubar/WatchdogBar.swift` 新增 `--self-test island_glow` 套件，輸出 JSON 驗證 S1～S4（距離 200/100/30pt 的狀態與 glow 參數、Proximity 不展開、正常無點/error 紅點、有瀏海時 sliver `midX == notchRect.midX` 與 `minY - notchRect.minY == 3.0`、呼吸極值 `22↔38pt` / `0.32↔0.85`）。
- 在 `test_watchdog.py` 逐條對應 S1～S5 撰寫 `test_AGENTS_494_S1_*` ～ `test_AGENTS_494_S5_*` 測試，同時做靜態檢查（無 emerald 狀態點、`allowsHitTesting(false)`、`TimelineView` 暫停、無硬編碼 `154×31` 覆蓋真實瀏海）。

---

## 5. 待確認 / 與 `island.md` 之約束對齊說明

1. **實體瀏海尺寸**：`island.md` 範例寫 `154 × 31pt`，依約束改為一律使用 `NSScreen` 動態值（`machine.notch`，本機 `208 × 37.5pt`）；僅無瀏海螢幕回退至預設緊湊高度 `31pt`。
2. **距離 `< 60pt` 但位於 `hitRect` 外的邊界行為**：`island.md` §3 將 Proximity 標為 `60–155pt`、假設 `< 60pt` 即進入瀏海觸發 Peek；但依 AGENTS-493 約束「只有游標進到 `hitRect` 內才展開」，當實體瀏海高 `37.5pt`（半高 `18.75pt`）時，游標停在瀏海正下方 `30pt`（距 bar 底約 `11pt`）仍在 `hitRect` 之外，因此維持 `.dormant` 與 Proximity 光暈（`0.38`），必須真正進入 `hitRect`（例如橫向距中心 `30pt` 於 bar 內）才切換至 Peek / Expanded。
3. **選配語意變色（`island.md` §3 備註）**：Agent 運行中加快至 `2.2s` / 配額 >80% 轉琥珀色為可選進階項，本次不實作，維持標準紫→暖蜜桃 `3.4s` 呼吸燈。

---

## 7. ASCII Flow：狀態機與兩層光效

```
Cursor (x, y) via NSEvent .mouseMoved (no TCC permissions)
       │
       ▼
Convert to panel coords (ptInPanel)
dist = hypot(ptInPanel - notchCenter)   // notchCenter uses machine.notch.height
       │
       ├──► ptInPanel OUTSIDE currentHitRect()
       │          │
       │          ├──► hitTest == nil, panel.ignoresMouseEvents = true (click-through)
       │          ├──► if was inside: mouseExited() ─► 240ms grace ─► DORMANT
       │          │
       │          └──► while state == DORMANT:
       │                   ├─ dist >= 155pt ─► [DORMANT]
       │                   │                    Sliver: breathing (22↔38pt, 0.32↔0.85, 3.4s)
       │                   │                    Glow:   opacity 0.00, scale 0.70
       │                   │
       │                   └─ dist < 155pt  ─► [PROXIMITY] (state stays .dormant, NO expand)
       │                                        Sliver: breathing (22↔38pt, 0.32↔0.85, 3.4s)
       │                                        Glow:   opacity 0.38, scale 0.70
       │
       └──► ptInPanel INSIDE currentHitRect()
                  │
                  ├──► hitTest != nil, panel.ignoresMouseEvents = false
                  └──► mouseEntered():
                           ├─ hoverPeek ─► [PEEK]
                           │                Sliver: fade out (250ms ─► opacity 0, animation paused)
                           │                Glow:   opacity 0.55, scale 0.95
                           │                (click ─► EXPANDED)
                           │
                           └─ hoverAuto ─► [EXPANDED]
                                            Sliver: hidden (opacity 0, animation paused)
                                            Glow:   opacity 0.92, scale 1.48 (480ms / 600ms)
```
