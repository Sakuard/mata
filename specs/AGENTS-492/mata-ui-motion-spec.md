# `mata` — macOS Dynamic Island Liquid Glass UI & Motion Specification

> **Purpose:** Authoritative implementation handoff for **Antigravity** (or any coding agent) to reproduce the exact `mata` macOS Dynamic Island layout, Liquid Glass material optics, $C(3, n)$ responsive geometry, scrollable Tickets list, and cursor-driven Pop-out / Retract motion choreography.
>
> **Golden Reference Prototype:** Pair this spec with `mata-simulator.html` in the same folder (e.g., `docs/design/mata-simulator.html`) so the agent can inspect every exact CSS rule, SVG path, and keyframe directly.

---

## 1. Non-Negotiable Anti-Slop Rules

Do **NOT** introduce any of the following:

* No pill badges (`Active`, `Anthropic`, `OpenAI`, `Google`, `API eq.`) and no rounded pill outlines around ticket names.
* No segmented vertical tick-mark progress bars (`||||||||||`), no redundant clock icons (`🕒`), and no repetitive ticket icons (`🎫`).
* No `✕` close button inside a menu-bar/notch HUD (retract on cursor leave or click outside, unless pinned).
* No always-on expanded panel at launch: default state is **Dormant** (bare physical notch + subtle breathing sliver, or optional compact ambient pill).
* Never tear down / remount the expanded DOM/View hierarchy on hover enter/leave — keep persistent layers so morphing, blur-to-sharp, and radial arc animations run uninterrupted at 60/120fps.

---

## 2. Design Tokens & Liquid Glass Optics

### Typography

* **UI Sans:** `-apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", system-ui` (SwiftUI: `.system(.body, design: .default)`).
* **Monospace (labels & ticket IDs):** `"SF Mono", ui-monospace` (SwiftUI: `.system(.caption, design: .monospaced)`).
* **Numerals:** Always enable `font-variant-numeric: tabular-nums` (SwiftUI: `.monospacedDigit()`).

### Palette (Dark Tinted Liquid Glass Polarity)

| Token | Hex / Value | Usage |
| :--- | :--- | :--- |
| `--coral` | `#e57a55` | Claude Code primary / 5h arc / spend share |
| `--amber` | `#eab154` | Claude Code 7d arc |
| `--teal` | `#34c3a4` | Codex primary / arcs / spend share |
| `--blue` | `#5b8cff` | Antigravity primary / arcs / spend share |
| `--emerald` | `#34d399` | Live status dot (`6.5px`, soft glow `rgba(52,211,153,0.8)`) |
| `--violet` | `#9b87ff` | Horizon bloom & blueprint scan accent |
| `--peach` | `#ffbfa0` | Horizon crest highlight & pinned icon tint |
| Primary text | `#f4f5f8` | Titles, hero percentages, dollar totals |
| Secondary text | `rgba(244, 245, 248, 0.50–0.75)` | `5h`/`7d` labels, countdowns, captions |

### Liquid Glass Material Layers

1. **Rex Outer Double Glass Frame** (when expanded):
   * Padding: `0 5px 5px 5px` (seamless at top edge against bezel), `border-radius: 0 0 28px 28px`.
   * Surface: `rgba(255, 255, 255, 0.055)`, `backdrop-filter: blur(22px) saturate(185%)`.
   * Specular edges: `inset 0 -1px 0 rgba(255,255,255,0.22)`, `inset ±1px 0 0 rgba(255,255,255,0.14)`.
   * Shadow: `0 34px 90px rgba(0,0,0,0.62)`.
2. **Inner Morphing Island Shell**:
   * `border-radius`: `0 0 14px 14px` (dormant) → `0 0 18px 18px` (peek) → `0 0 23px 23px` (expanded).
   * Surface (Dark Tinted): `linear-gradient(160deg, rgba(20,23,34,0.74) 0%, rgba(11,13,20,0.84) 100%)` with `backdrop-filter: blur(42px) saturate(195%) brightness(1.06)`.
   * Specular hairline rim: `inset 0 1px 0 rgba(255,255,255,0.24)`, `inset 0 -0.8px 0 rgba(255,255,255,0.08)`.
   * **Iridescent Rim Overlay (`::before`)**: `1.2px` masked border gradient (`125deg`: white `0.42` → sky blue `rgba(130,195,255,0.48)` → violet `rgba(186,145,255,0.45)` → peach `rgba(255,192,155,0.50)` → white `0.32`).
   * **SwiftUI macOS 26 Mapping:** Wrap outer + inner surfaces in `GlassEffectContainer(spacing: 10)` and apply `.glassEffect(.regular.tint(.black.opacity(0.32)).interactive(), in: UnevenRoundedRectangle(...))` with `.glassEffectID("mata.island", in: namespace)`.
3. **Recessed Inner Panes (`.glass-pane`)**:
   * `border-radius: 15px`, `padding: 12px 13px`.
   * Surface: `rgba(255, 255, 255, 0.045)` (hover `0.072`), `inset 0 0.8px 0 rgba(255,255,255,0.16)`.

---

Physical camera notch footprint: `154 × 31 pt`, `bottom-radius: 14 pt`, `#020203`, centered at `top: 0`.

| State / Mode | Active Count $n$ | Width | Height | Content Layout |
| :--- | :---: | :---: | :---: | :--- |
| **Dormant (Bare)** | any | `154 pt` | `31 pt` | Hardware notch + `28×2 pt` breathing iridescent sliver at bottom edge |
| **Dormant (Ambient Pill) / Peek** | any | `344 pt` | `36 pt` | Left: `● mata` + `14pt` max-load mini ring + `%` \| Right: 7d total `$` |
| **Expanded · Radial (`Quotas` tab)** | `3` | `640 pt` | `312 pt` | 3 equal columns (`repeat(3, 1fr)`), `84pt` concentric dual-ring gauges |
| **Expanded · Radial (`Quotas` tab)** | `2` | `506 pt` | `312 pt` | 2 equal columns (`repeat(2, 1fr)`), `84pt` concentric dual-ring gauges |
| **Expanded · Radial (`Quotas` tab)** | `1` | `444 pt` | `256 pt` | Single hero horizontal split card (`98pt` large dual-ring left + `5h`/`7d` bars right) |
| **Expanded · Radial (`Quotas` tab)** | `0` | `420 pt` | `210 pt` | Minimal empty state + restore/connect action button |
| **Expanded · Radial (`Tickets` tab)** | `1–3` | `540 pt` | `318 pt` | Full-width scrollable Tickets pane (`ScrollView`) |
| **Expanded · Cockpit Split** | `3` / `2` / `1` | `676` / `628` / `588 pt` | `298` / `268` / `248 pt` | Left (`1.28fr`): compact provider bars \| Right (`1fr`): scrollable Tickets |

---

## 4. Scrollable Tickets Component

* **Row design:** Borderless `6px 9px` row (`border-radius: 7px`) with an **underlay proportional fill bar** (`rgba(255,255,255,0.068)`, width = `max(8%, amount / maxAmount * 100%)`), a `5px` provider color dot, truncated monospace ticket ID on the left, and right-aligned tabular dollar amount.
* **Scrolling behavior:**
  * `overflow-y: auto; overscroll-behavior: contain` (SwiftUI: `ScrollView(.vertical, showsIndicators: true)`).
  * Thin translucent scrollbar (`4px`, `rgba(255,255,255,0.22)`).
  * **Dynamic edge-fade mask:** Fade bottom edge when at top (`#000 0%..88% → transparent 100%`), fade both edges mid-scroll (`6%..90%`), fade top edge only at bottom (`10%..100%`).
* **Filtering:** Automatically filters visible tickets and recalculates header total + 3-color spend ribbon proportionally to the active $C(3, n)$ subset.

---

## 5. Motion State Machine & Choreography Spec

### State Machine

```
DORMANT ──(cursor approaches <155px)──► proximity horizon glow (opacity 0.38)
DORMANT ──(mouseenter on notch zone)──► EXPANDED (Hover Auto)  OR  PEEK (Hover Peek)
PEEK    ──(click on island)───────────► EXPANDED
EXPANDED ─(mouseleave + 240ms grace)──► DORMANT  (blocked if pinned == true)
```

### Easing & Durations

| Motion Phase | CSS Curve & Duration | SwiftUI Spring Equivalent |
| :--- | :--- | :--- |
| **Pop-out (Expand)** | `560ms` `cubic-bezier(0.22, 1.18, 0.36, 1)` (subtle elastic overshoot) | `.spring(response: 0.52, dampingFraction: 0.78)` |
| **Retract (Collapse)** | `420ms` `cubic-bezier(0.32, 0.08, 0.24, 1)` (crisp damped close, no bounce) | `.spring(response: 0.38, dampingFraction: 0.94)` |
| **Content Fade / Unblur** | `380ms` `cubic-bezier(0.22, 1, 0.36, 1)` | `.easeOut(duration: 0.34)` |
| **Snappy Preset (optional)** | `320ms` expand / `240ms` retract | `.spring(response: 0.30, dampingFraction: 0.84)` |

### Choreographed Pop-out Sequence (0ms → 640ms)

1. **0ms — Shell Morph + Horizon Glow:**
   * Island shell springs from `154×31` → target `(W, H)` and outer Rex double frame pads out (`0 → 5px`).
   * Atmospheric horizon glow behind notch blooms (`scale(0.7) → scale(1.48)`, `opacity 0 → 0.92`, radial peach `#ffc6a5` → violet `#9482ff` → blue `#4b76ff`, `blur(22px)`).
2. **0ms → 515ms — Wireframe Blueprint Sweep:**
   * A `2px` luminous scanline (`blue → peach → violet` with glow) sweeps `top: 0% → 100%` over hairline SVG wireframe outlines matching the current $C(3,n)$ column count, clipped via `clip-path: inset(...)` so it reveals then dissolves cleanly.
3. **40ms → 200ms — Staggered Glass Content Materialize:**
   * Expanded container transitions `opacity: 0 → 1`, `translateY(-10px) scale(0.96) → 0, 1`, `blur(10px) → blur(0px)` (starts at `~78ms`).
   * Child stagger delays: Header `40ms`, Tile 1 `85ms`, Tile 2 `130ms`, Tile 3 `175ms`, Spend Ribbon `170ms`, Footer `200ms`.
4. **120ms → 760ms — Data Arc / Bar Fill:**
   * Concentric dual-ring gauges (`outer = 7d`, `inner = 5h`, rotated `-90deg`, `stroke-linecap: round`) animate `stroke-dashoffset` from full circumference (`0%`) to live value.
   * Ticket underlay fills & horizontal bars animate width `0% → target%`.
5. **Continuous (While Cursor Inside Expanded Island):**
   * **Cursor Specular Spotlight:** Radial highlight (`260px` circle, `rgba(255,224,200,0.13)` → `rgba(138,168,255,0.08)`) tracks normalized pointer `(mx%, my%)` across the glass surface.
   * **Swipe-to-Sync Pill:** Clicking/dragging thumb glides right (`translateX(106px)`), triggers shimmer gradient + blueprint sweep, and refreshes timestamp.

### Choreographed Retract Sequence (`mouseleave` after `240ms` grace)

1. **0ms:** Expanded content immediately starts fast exit (`opacity → 0`, `translateY(-10px) scale(0.96)`, `blur(10px)`, `~230ms`) while gauge arcs and bar fills reset cleanly.
2. **0ms → 420ms:** Shell and Rex outer bezel contract back to `154×31` with damped retract curve (`--ease-retract`), horizon glow fades to `0`, and dormant breathing sliver fades back in.

---

## 6. macOS Native Implementation Notes (AppKit + SwiftUI)

* **Window Hosting:** Borderless, non-activating `NSPanel` (`styleMask: [.borderless, .nonactivatingPanel]`, `level: .statusBar + 1`, `collectionBehavior: [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]`, `isOpaque = false`, `backgroundColor = .clear`).
* **Notch Positioning:** Read `NSScreen.main?.safeAreaInsets.top` (typically `32–38pt` on notched MacBooks) and compute notch rect from `auxiliaryTopLeftArea` / `auxiliaryTopRightArea`; center panel top edge at `screen.frame.maxY`.
* **Hover Detection Without Stealing Focus:** Attach `NSTrackingArea` (`.mouseEnteredAndExited`, `.mouseMoved`, `.activeAlways`, `.inVisibleRect`) to the notch hit-zone hosting view; implement the `240ms` cancellable `DispatchWorkItem` / `Task` grace timer on `mouseExited`.

---

## 7. Ready-to-Paste Prompt for Local Antigravity

```text
Please refactor the `mata` macOS UI and motion to match `docs/design/mata-ui-motion-spec.md` and `docs/design/mata-simulator.html` 1:1.

Requirements:
1. Reproduce the exact Liquid Glass Dark Tinted visual tokens, Rex-style double glass outer frame, iridescent rim, and concentric dual-ring radial gauges (outer = 7d, inner = 5h) — strictly follow the Anti-Slop Rules in Section 1.
2. Implement the cursor-driven Dynamic Island state machine (DORMANT -> PEEK -> EXPANDED with 240ms mouseleave grace timer and Pin toggle), including the spring pop-out/retract curves, horizon glow bloom, wireframe blueprint scanline sweep, staggered child reveal, live cursor specular tracking, and arc fill animations from Section 5.
3. Implement full C(3, n) adaptive layouts (n = 3, 2, 1, 0 active subscriptions) with the exact dimensions and single-provider hero card / empty state from Section 3.
4. Make the Tickets (7d) list smoothly scrollable with proportional row underlay fills, thin translucent scrollbar, and dynamic top/bottom edge fade masks (Section 4).
5. Keep all existing live data bindings (Claude Code, Codex, Antigravity quotas, 7-day API eq. spend, and Tickets) wired to the new view hierarchy without regressing backend polling.
```