# `mata` 動態島下方呼吸燈實作指南（Breathing Light & Horizon Glow）

這份文件記錄 `mata` 待機狀態下，位於 MacBook 實體瀏海下緣的\*\*呼吸光條（Dormant Breathing Sliver）**與其聯動的**游標感應光暈（Horizon Glow）\*\*的完整視覺參數、狀態切換規則，以及 CSS / SwiftUI 兩套實作範本。

---

## 1. 視覺設計原則

呼吸燈要「有存在感但不搶眼」，關鍵在三個收斂點：

* **極細尺寸**：高度固定 `2pt`、全圓角膠囊（`999px`），藏在實體黑瀏海（`154 × 31pt`）內側底部往上 `3pt` 的位置，不超出瀏海邊界。
* **雙端透明漸層**：左右兩端完全淡出到 `alpha = 0`，避免出現生硬的發光線段邊界；中心使用「淡紫 → 暖蜜桃」低飽和色溫，與深黑瀏海融合得最自然。
* **慢節奏雙向呼吸**：同時微調**寬度（`22pt ↔ 38pt`）與**透明度（`0.32 ↔ 0.85`），週期拉長到 `3.4s`（`ease-in-out`），避免像警示燈那樣急促閃爍。

---

## 2. 兩層光效架構與數值

| 層級 | 元件 | 幾何與位置 | 色票 / 漸層 | 動態行為 |
| :--- | :--- | :--- | :--- | :--- |
| **Layer 1** | **Dormant Breathing Sliver**<br>（瀏海下緣呼吸燈） | `22–38pt × 2pt`<br>`bottom: 3pt`, 水平置中於 `154 × 31pt` 黑瀏海內 | `90deg` 線性漸層：<br>`rgba(130,170,255,0)` →<br>`rgba(185,170,255,0.80)` →<br>`rgba(255,195,165,0.85)` →<br>`rgba(130,170,255,0)` | `3.4s ease-in-out infinite`<br>`0%/100%`: `width: 22pt, opacity: 0.32`<br>`50%`: `width: 38pt, opacity: 0.85` |
| **Layer 2** | **Horizon Glow**<br>（游標靠近 / 展開地平線光暈） | `420 × 120pt` 橢圓<br>`top: -12pt`, 水平置中<br>`blur(22px)` | 放射漸層 (`ellipse at 50% 20%`)：<br>`rgba(255,198,165,0.48) 0%`<br>`rgba(148,130,255,0.38) 32%`<br>`rgba(75,118,255,0.16) 58%`<br>`transparent 78%` | 隨狀態切換 `opacity` 與 `scale`，作為呼吸燈過渡到展開態的橋樑 |

---

## 3. 狀態機行為（Dormant → Approach → Peek / Expanded）

| 動態島狀態 | 條件 | Breathing Sliver（呼吸燈） | Horizon Glow（光暈） |
| :--- | :--- | :--- | :--- |
| **Dormant（待機）** | 游標距離瀏海中心 `≥ 155pt` | 正常呼吸動畫（`0.32 ↔ 0.85`） | `opacity: 0`, `scale(0.70)` |
| **Proximity（接近感應）** | 游標距離瀏海中心 `60–155pt` | 維持呼吸 | 提前微微亮起：`opacity: 0.38` |
| **Peek / Event（微展開）** | 游標進入或播放事件提示 | 平滑淡出（`opacity: 0`, `250ms`） | `opacity: 0.55`, `scale(0.95)` |
| **Expanded（完整 Pop-out）** | 展開中 | 隱藏（`opacity: 0`） | `opacity: 0.92`, `scale(1.48)`（`480ms` / `600ms` spring） |

> **進階語意延伸（可選）**：可依目前狀態微調呼吸燈主色而不改變節奏——例如一般待機用「紫→暖橘」、Agent 運行中改為低飽和珊瑚橘並微幅加快到 `2.2s`、配額 >80% 轉為琥珀色。

---

## 4. CSS / Web 參考實作（Tauri / Electron）

```css
/* 實體瀏海容器（154 x 31） */
.camera-notch {
  position: absolute;
  top: 0;
  left: 50%;
  transform: translateX(-50%);
  width: 154px;
  height: 31px;
  background: #020203;
  border-bottom-left-radius: 14px;
  border-bottom-right-radius: 14px;
  z-index: 60;
  pointer-events: none;
}

/* Layer 1: 瀏海下緣極細呼吸燈 */
.dormant-sliver {
  position: absolute;
  bottom: 3px;
  left: 50%;
  transform: translateX(-50%);
  width: 28px;
  height: 2px;
  border-radius: 999px;
  background: linear-gradient(
    90deg,
    rgba(130, 170, 255, 0),
    rgba(185, 170, 255, 0.8),
    rgba(255, 195, 165, 0.85),
    rgba(130, 170, 255, 0)
  );
  transition: opacity 0.25s ease;
  animation: notchBreathe 3.4s ease-in-out infinite;
}

@keyframes notchBreathe {
  0%, 100% {
    opacity: 0.32;
    width: 22px;
  }
  50% {
    opacity: 0.85;
    width: 38px;
  }
}

/* 展開或微提示時自動讓位淡出 */
.notch-hit-zone[data-state="peek"] .dormant-sliver,
.notch-hit-zone[data-state="event"] .dormant-sliver,
.notch-hit-zone[data-state="expanded"] .dormant-sliver {
  opacity: 0;
}

/* Layer 2: 伴隨游標接近與 Pop-out 的地平線光暈 */
.notch-horizon-glow {
  position: absolute;
  top: -12px;
  left: 50%;
  transform: translateX(-50%) scale(0.7);
  width: 420px;
  height: 120px;
  border-radius: 50%;
  background: radial-gradient(
    ellipse at 50% 20%,
    rgba(255, 198, 165, 0.48) 0%,
    rgba(148, 130, 255, 0.38) 32%,
    rgba(75, 118, 255, 0.16) 58%,
    rgba(0, 0, 0, 0) 78%
  );
  filter: blur(22px);
  opacity: 0;
  pointer-events: none;
  transition:
    opacity 0.48s cubic-bezier(0.22, 1, 0.36, 1),
    transform 0.6s cubic-bezier(0.22, 1.18, 0.36, 1);
}
```

---

## 5. SwiftUI 原生實作對應（macOS `NSPanel`）

```swift
struct NotchBreathingSliver: View {
    let isDormant: Bool
    @State private var inhale = false

    private let sliverGradient = LinearGradient(
        colors: [
            Color(red: 130/255, green: 170/255, blue: 255/255, opacity: 0),
            Color(red: 185/255, green: 170/255, blue: 255/255, opacity: 0.80),
            Color(red: 255/255, green: 195/255, blue: 165/255, opacity: 0.85),
            Color(red: 130/255, green: 170/255, blue: 255/255, opacity: 0)
        ],
        startPoint: .leading,
        endPoint: .trailing
    )

    var body: some View {
        Capsule()
            .fill(sliverGradient)
            .frame(width: inhale ? 38 : 22, height: 2)
            .opacity(isDormant ? (inhale ? 0.85 : 0.32) : 0)
            .padding(.bottom, 3)
            .allowsHitTesting(false)
            .animation(.easeInOut(duration: 0.25), value: isDormant)
            .onAppear {
                withAnimation(.easeInOut(duration: 1.7).repeatForever(autoreverses: true)) {
                    inhale = true
                }
            }
    }
}
```

### 效能與防坑備忘

* **避免耗電**：在 macOS 原生實作中，當螢幕休眠或 `isDormant == false` 時可暫停 `repeatForever`（或改用 `TimelineView(.animation(paused: !isDormant))`），避免背景持續重繪。
* **不攔截點擊**：呼吸燈與地平線光暈都必須設定 `pointer-events: none` / `.allowsHitTesting(false)`，確保滑鼠 hover 偵測區域只由外層 `notch-hit-zone` 統一掌控。
