# `mata` TUI — Selected Row Rendering Spec (`▌` + Subtle Bg)

This focused handoff spec replaces the previous K9s high-saturation blue reverse-video selection (`#264f78` bg + forced `#ffffff` fg) with a **Lazygit / Helix-style left accent bar + subtle dark background** that preserves every ANSI foreground color and progress bar contrast inside the terminal.

## 補充決定

與後面章節衝突時，以本節為準。

1. 256 色終端機用 `▌`＋底色 `234`。只有設定 `NO_COLOR` 時才退成 `▸`（第 1 行）與 `│`（第 2 行），選取列沒有底色也沒有反白；麵包屑目前項目的反白保留。
2. `ticket-runs` 比照 `ticket-detail`：`▌` 用該列 model 的顏色。

---

## 1. Terminal Compatibility Confirmation

**Yes — 100% natively renderable in standard terminal UIs** (Ghostty, iTerm2, Alacritty, Kitty, tmux, and Termius on iOS SSH):

| Element | Encoding / Escape Sequence | Real-Terminal Support |
| :--- | :--- | :--- |
| Left bar glyph `▌` | `U+258C` (LEFT HALF BLOCK), width `1` cell | Built into Unicode Block Elements; supported by JetBrains Mono, SF Mono, Menlo, Fira Code, and Termius. |
| Subtle row bg `#161d2b` | `\x1b[48;2;22;29;43m` (24-bit TrueColor) | Supported in all modern terminals. **256-color fallback:** `\x1b[48;5;234m` (`#1c1c1c`). |
| Foreground colors | Standard `\x1b[38;2;R;G;Bm` | **Never overridden on selection** — provider, progress bar, and cost colors remain untouched. |
| Outer box borders `│` | Default terminal bg (unhighlighted) | Highlight strictly wraps the `inner` (`cols - 2`) region between `│` and `│`. |

> **Caveat (`NO_COLOR`):** If `COLORTERM` is not `truecolor|24bit`, use the 256-color fallback (`▌` + `234`). Only if `NO_COLOR` is set, omit the row background and degrade gracefully to the `▸` / `│` pure-indicator gutter (`U+25B8` on line 1, `U+2502` on line 2).

---

## 2. Replacement Rule (Exact Character-Cell Math)

Previously, every row started with **1 leading space** (`" "`) inside `│ ... │`.

**Replace that exact 1-cell leading space** with the selection marker so **total visible column width stays 100% identical** at `54`, `94`, and `118+` cols:

| Row State | Cell `0` (inside `│`) | Inner Bg (`cols - 2` cells) | Inner Fg Colors |
| :--- | :--- | :--- | :--- |
| **Unselected** | `" "` (1 space) | Default (`#0b0e14` / terminal default) | Normal semantic colors |
| **Selected (`usage` line 1: `5h`)** | `▌` (`U+258C`) in provider accent color | `#161d2b` (`48;2;22;29;43`) | **Preserved** (do not force white) |
| **Selected (`usage` line 2: `7d`)** | `▌` (`U+258C`) in provider accent color | `#161d2b` (`48;2;22;29;43`) | **Preserved** (do not force white) |
| **Selected (`models` / `tickets` / `ticket-detail`)** | `▌` (`U+258C`) in row accent color | `#161d2b` (`48;2;22;29;43`) | **Preserved** (do not force white) |
| **Non-selectable (`✦ reset credit`, spacer, header)** | `" "` (1 space) | Default | Normal semantic colors |

### Accent Color Mapping for `▌`

| View | `▌` Foreground Token | Hex | RGB |
| :--- | :--- | :--- | :--- |
| `usage` — Claude-Code | `coral` | `#e57a55` | `229, 122, 85` |
| `usage` — Codex | `teal` | `#38c9a8` | `56, 201, 168` |
| `usage` — Antigravity | `blue` | `#61afef` | `97, 175, 239` |
| `models` | Model's provider accent | varies | Same as `MODEL`/`AGENT` column color |
| `tickets` | `cyan` | `#56b6c2` | `86, 182, 194` |
| `ticket-detail` (`runs`) | Run's provider accent | varies | Same as `AGENT`/`MODEL` column color |

---

## 3. Progress Bar Interaction Rule (Fixes Washed-Out Track)

On the `usage` view, ensure the unfilled progress bar cells (`░` or spaces) **do not turn white or bright gray** when selected:

* Filled glyphs (`█▉▊▋▌▍▎▏`) keep their semantic bar color (`coral` / `amber` / `teal` / `blue`).
* Unfilled track glyphs (`░`) keep `muted` (`#434c5e`, `\x1b[38;2;67;76;94m`) on top of the `#161d2b` row background.
* **Important:** When applying `\x1b[48;2;22;29;43m` across the whole inner row, do **not** emit `\x1b[0m` (full SGR reset) between colored columns — emitting `\x1b[0m` clears the background mid-line and creates patchy gaps! Either:
  1. Re-emit the row background `\x1b[48;2;22;29;43m` on every styled segment inside the selected row, **or**
  2. Emit `\x1b[39m` (reset foreground only) instead of `\x1b[0m`, and only emit `\x1b[0m` right before the closing `│`.

---

## 4. Visual Reference (`94 cols`)

```text
╭── usage(3)[↵ models · d describe · ? help] ────────────────────────────────────────────────╮
│ AGENT         VENDOR     WIN  USAGE               PCT    RESET EST FULL                    │
│▌Claude-Code   anthropic  5h   ░░░░░░░░░░░░░░░░   0.0%    2h58m    $0.00   ← bg:#161d2b     │
│▌                         7d   ████████▏░░░░░░░  51.0%   35h18m    $0.00   ← bg:#161d2b     │
│                                                                                            │
│ Codex         openai     5h   ░░░░░░░░░░░░░░░░   0.0%    0h48m   $30.67                    │
│                          7d   ███▊░░░░░░░░░░░░  24.0%   41h18m  $108.70                    │
│ ✦ reset credit: 1 available (expires 2026-12-26 13:42)                                     │
╰────────────────────────────────────────────────────────────────────────────────────────────╯
```

---

## 5. Framework Implementation Hints

### Python (Textual / Rich)

Use `Style(bgcolor="#161d2b")` on each cell/segment instead of overwriting `color`, or in Rich build a `Text` object and call `row_text.stylize("on #161d2b")` after adding all foreground spans (Rich preserves existing foregrounds while setting the background across the full padded width).

### Go (Bubble Tea + Lip Gloss)

* Set `lipgloss.NewStyle().Background(lipgloss.Color("#161d2b"))` on the padded inner row container.
* For every inner cell style, avoid chaining `.Render()` with a naked `\x1b[0m` that drops the parent background — pass the background color into the active cell style helper when `isSelected == true`.

### Rust (Ratatui + Crossterm)

* On the selected `Row` / `ListItem`, set `.style(Style::default().bg(Color::Rgb(22, 29, 43)))` without setting `.fg(...)`. Ratatui automatically inherits `bg` across child `Span`s while preserving each `Span`'s individual `fg` color.

---

## 6. CLI Agent Acceptance Checklist

* \[ \] Old `#264f78` reverse-video blue background and forced `#ffffff` foreground override are completely removed from selectable rows (`usage`, `models`, `tickets`, `ticket-detail`).
* \[ \] Selected row shows `▌` (`U+258C`) in cell `0` (right inside `│`) colored with the row's accent color, and fills the inner `cols - 2` width with `#161d2b` (256-color fallback: `234`).
* \[ \] On `usage`, both `5h` and `7d` lines of the selected provider show `▌` and `#161d2b` continuously from `│` to `│` with **no background gaps** between columns.
* \[ \] Provider name, progress bar fill, unfilled track (`░`), and cost colors remain fully readable and distinct when selected.
* \[ \] Optional `✦ reset credit` line is NOT highlighted when its parent provider is selected.
* \[ \] Right box border `│` aligns identically at `54 cols`, `94 cols`, and `118 cols` (leading marker occupies exactly 1 cell, replacing the previous leading space).