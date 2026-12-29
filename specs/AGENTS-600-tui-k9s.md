# `mata` K9s-Style TUI Implementation Spec

This specification defines the exact character-cell layout, 24-bit ANSI TrueColor palette, responsive breakpoints, K9s navigation state machine, command prefix/Tab autocomplete, and Help system for the `mata` terminal UI (renamed from `watchdog`, with `quota` renamed to `usage`).

---

## 1. Core Rendering Contract

The TUI **must** render strictly within a standard monospace character-cell grid so it works identically across Ghostty, iTerm2, Alacritty, Kitty, tmux, and mobile SSH clients (e.g. Termius on iOS portrait).

| Rule | Requirement |
| :--- | :--- |
| **Cell Purity** | Every border, progress bar, badge, and divider uses pure Unicode glyphs (`╭─╮│╰─╯`, `█▉▊▋▌▍▎▏░`, `●`, `✦`, `›`, `↓`). Zero custom graphical protocols or sub-pixel assumptions. |
| **Zero Line Wrap / Clipping** | Every rendered row must have exact visible display width `<= cols`. Never allow terminal soft-wrapping to corrupt box borders. |
| **Display Width Math** | Measure visible width using Unicode East Asian Width (`runewidth` in Go, `unicode-width` in Rust, `wcwidth` in Python), stripping ANSI escape sequences before padding/truncation. |
| **Truncation** | `trunc(s, w)`: if `width(s) <= w`, return `s`; if `w == 1`, return `…`; otherwise return prefix fitting `w - 1` cells + `…`. |
| **Selection Highlight** | Row selection (`▌` marker + subtle background, see `AGENTS-627-tui-selected-row.md`) highlights **only** the `cols - 2` inner cells between `│` and `│`. Never color the left/right box-drawing border glyphs. |
| **Window Normalization** | Normalize all provider window labels (`5h`, `gemini-5h` → `5h`; `week`, `gemini-weekly` → `7d`) to fixed 2-char labels so progress bars align vertically across all providers. |

---

## 2. Responsive Column Breakpoints

Re-compute layout dynamically on every `SIGWINCH` / terminal resize event.

| Breakpoint | Condition | Target Environment | Header Lines | Progress Bar Width |
| :--- | :--- | :--- | :--- | :--- |
| **Compact** | `cols <= 58` | Mobile portrait SSH (e.g. `54 cols`) | 3 lines (wrapped) | `10` cells |
| **Standard** | `59 <= cols <= 109` | Mobile landscape SSH / split tmux pane (e.g. `94 cols`) | 3 lines (2-column split) | `16` cells |
| **Wide** | `cols >= 110` | Desktop terminal (e.g. `118+ cols`) | 3 lines (2-column split) | `24` cells |

---

## 3. Color Palette & Semantic Tokens (24-bit TrueColor ANSI)

Use 24-bit TrueColor SGR sequences (`\x1b[38;2;R;G;Bm` for foreground, `\x1b[48;2;R;G;Bm` for background) with 256-color fallback for older `TERM` profiles.

### 3.1 Base Surface & Chrome Tokens

| Token | Hex | RGB | 256-Color Fallback | Usage |
| :--- | :--- | :--- | :--- | :--- |
| `term-bg` | `#0b0e14` | `11, 14, 20` | `233` (or terminal default) | Primary PTY background canvas |
| `fg` | `#d9e0ee` | `217, 224, 238` | `253` | Default body text |
| `white` | `#ffffff` | `255, 255, 255` | `231` | Bold titles, active numbers, cost figures |
| `dim` | `#6c768d` | `108, 118, 141` | `243` | Header labels (`Context:`, `Window:`, `Usage:`), vendor names, reset timers, keybinding labels, ghost autocomplete suffix |
| `muted` | `#434c5e` | `67, 76, 94` | `239` | Unfilled bar track (`░`), `$0.00` zero-cost cells, `@HH:MM:SS` timestamp, breadcrumb separator (`›`), footer hint boilerplate |
| `border` | `#2e374a` | `46, 55, 74` | `237` | Inactive frame borders (if multi-pane in future) |
| `border-active` | `#56b6c2` | `86, 182, 194` | `73` | Active K9s view frame (`╭─╮│╰─╯`) |

### 3.2 Semantic Accent & Provider Tokens

| Token | Hex | RGB | 256-Color Fallback | Semantic Role |
| :--- | :--- | :--- | :--- | :--- |
| `cyan` | `#56b6c2` | `86, 182, 194` | `73` | Keybinding tokens (`<1-3>`, `<:>`, `<?>`), frame title, `:` prompt prefix, ticket run counts, `describe` keys, `help` command keys |
| `coral` | `#e57a55` | `229, 122, 85` | `173` | **Claude-Code / Anthropic** primary accent (`claude:` header stat, `5h` bar, `claude-opus` / `claude-haiku`), unknown-command error banner (`!`) |
| `amber` | `#eab154` | `234, 177, 84` | `215` | **Claude-Code 7d bar** (elevated usage), `claude-sonnet`, active window badge (`7d`/`today`), ticket cost column, `/` filter prefix, `help` section headers |
| `teal` | `#38c9a8` | `56, 201, 168` | `43` | **Codex / OpenAI** accent (`codex:` header stat, `5h` & `7d` bars, `gpt-*` models) |
| `blue` | `#61afef` | `97, 175, 239` | `75` | **Antigravity / Google** accent (`gemini:` header stat, `5h` & `7d` bars, `gemini-*` models) |
| `violet` | `#c678dd` | `198, 120, 221` | `176` | **Local / Strata cluster** provider accent (e.g., `strata` / `qwen4-local`) |
| `green` | `#98c379` | `152, 195, 121` | `114` | Live daemon status dot (`●`), reset credit notice (`✦ reset credit: ...`), `help` bottom tip |

### 3.3 Interactive Surface & Reverse-Video Tokens

| Component | Background Hex | Foreground Hex | Style | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Selected Table Row** | `#161d2b` (`22, 29, 43`), 256-color `234` | Unchanged | Preserve bold on bold cells | Applied strictly to the `inner` (`cols - 2`) region; cell `0` becomes `▌` in the row accent color. See `AGENTS-627-tui-selected-row.md` |
| **Breadcrumb (Inactive)** | `#1b3a4b` (`27, 58, 75`) | `#7ee3f2` (`126, 227, 242`) | Bold | Format: `<name>` (1 leading + 1 trailing space) |
| **Breadcrumb (Active / Tail)** | `#56b6c2` (`86, 182, 194`) | `#0b0e14` (`11, 14, 20`) | Bold | Last item in navigation stack |
| **Prompt Bar (`:` / `/`)** | `#121826` (`18, 24, 38`) | `#ffffff` (`255, 255, 255`) | Regular (prefix Bold) | Full width of terminal row; ghost suggestion in `#6c768d` |

---

## 4. Vertical Screen Anatomy

Every frame renders four vertical zones from top to bottom:

1. **Zone 1 — Top K9s Header** (3 rows in both Compact and Standard/Wide modes)
2. **Zone 2 — Prompt / Filter / Status Line** (1 row)
3. **Zone 3 — Active Framed View** (`╭── title ──╮` + header row + body rows + `╰───╯`)
4. **Zone 4 — Bottom Breadcrumb & Hint Bar** (1 row, 1-line or `4px` visual separation below bottom border)

### 4.1 Zone 1: Top K9s Header

#### Standard & Wide (`cols > 58`) — Exact Column Alignment

Compute `leftW = max(43, floor(cols * 0.48))`. Pad the left side of each row to `leftW` so `<1-3>`, `<:>`, and `<t>` align on the exact same vertical column.

| Row | Left Column Content (Exact Visible Width) | Padding Spaces | Right Column Content (40 cells fixed) |
| :--- | :--- | :--- | :--- |
| **Line 1** | `Context: mata (bold-creek)` (26 cells) | `max(2, leftW - 26)` | `<1-3> views   <enter> drill   <esc> back` |
| **Line 2** | `Window:  ` + `padR(period, 5)` + ` ` + `padR(total, 7)` + ` @` + `HH:MM:SS` (32 cells) | `max(2, leftW - 32)` | `<:>   cmd     </>     filter  <d>   desc` |
| **Line 3** | `Usage:   claude:<p>%  codex:<p>%  gemini:<p>%` (41 cells at 2-digit/2-digit/1-digit) | `max(2, leftW - visibleLen(left3))` | `<t>   7d/1d   <s>     sort    <?>   help` |

*Color mapping:*

* Labels `Context:`, `Window:`, `Usage:` → `dim`
* `mata` → `white bold`; `(bold-creek)` → `dim`
* `period` (`7d` / `today`) → `amber bold`; `total` (`$188.30`) → `white bold`; `@HH:MM:SS` → `muted`
* `claude:51%` → `coral`; `codex:24%` → `teal`; `gemini:1%` → `blue`
* All `<key>` tokens → `cyan`; all key descriptions → `dim`

#### Compact / Mobile SSH (`cols <= 58`) — Wrapped 3-Line Layout

To prevent `claude:` / `codex:` / `gemini:` from colliding or clipping at `54 cols` (even when percentages reach `100%`), wrap the provider usage summary onto its own dedicated line:

| Row | Exact Format | Max Visible Width |
| :--- | :--- | :--- |
| **Line 1** | `● mata  <period>  <total>  @<HH:MM:SS>` | \~34 cells |
| **Line 2** | `  claude:<p>%  codex:<p>%  gemini:<p>%` | \~36 cells (fits 100% on all 3) |
| **Line 3** | `<:>cmd </>flt <↵>open <d>desc <?>help` | 37 cells |

### 4.2 Zone 2: Prompt, Filter & Status Line (1 Row)

Render mutually exclusive states in priority order:

1. **Command Mode (`promptMode == "command"`)**:
   * Background: `prompt-bg` (`#121826`)
   * Left: ` :` (`cyan bold`) + `<typed>` (`white`) + `<ghostRest>` (`dim`)
   * Right-aligned hint (`dim`):
     * If `matchCommand(typed)` succeeds: `Tab 補全 · ↵ → :<matched>` (Wide) or `Tab/↵` (Compact)
     * If empty/unmatched: `u|m|t|h|7d|today (Tab 補全)` (Wide) or `u|m|t|h|7d (Tab)` (Compact)
2. **Filter Mode (`promptMode == "filter"`)**:
   * Background: `prompt-bg` (`#121826`)
   * Left: ` /` (`amber bold`) + `<query>` (`white`)
   * Right-aligned hint (`dim`): `live filter · ↵/Esc` (Wide) or `live filter` (Compact)
3. **Status / Error Message (`statusMsg != ""`)**:
   * ` ! <trunc(statusMsg, cols - 4)>` in `coral` (automatically clears on next keypress)
4. **Active Filter Indicator (`filterQuery != ""`)**:
   * ` /<filterQuery>` (`amber`) + ` (Esc to clear)` (`dim`)
5. **Idle**:
   * 1 blank line (preserves vertical stability so the main table never jumps when opening `:` or `/`).

### 4.3 Zone 3: Active Framed View

```text
╭── <title> ──────────────────────────────────────────────────────────────────────────╮
│ <table header or view body, exact inner = cols - 2 cells>                           │
╰─────────────────────────────────────────────────────────────────────────────────────╯
```

* **Top border**: `╭──` (`border-active`) + `<title>` (`cyan bold`) + `─` repeated `max(0, (cols - 2) - 2 - width(" " + title + " "))` + `╮` (`border-active`).
* **Bottom border**: `╰` + `─` repeated `max(0, cols - 2)` + `╯` (`border-active`).

### 4.4 Zone 4: Bottom Breadcrumb & Contextual Hint Bar

* Render every frame in `state.stack` left-to-right:
  * Name mapping: `ticket-detail` → `<ticketId>` (e.g. `AGENTS-377`), `ticket-runs` → `<model>`, `describe` → `desc:<title>`, otherwise `frame.view` (`usage`, `models`, `tickets`, `help`).
  * Separator between chips: `›` (`muted`).
  * Tail chip uses `crumb-active`; earlier chips use `crumb` (clickable if mouse support is enabled).
* Append right-side contextual hint:
  * Wide (`cols > 58`): `   press ? help · :u/:m/:t (Tab) · / filter` (`?`, `:u`, `:m`, `:t`, `/` in `cyan`; connecting text in `muted`)
  * Compact (`cols <= 58`): `  ?:help  :u/m/t` (`muted`)

---

## 5. View-by-View Layout & Column Specifications

### 5.1 View: `usage` (Default Landing View)

* **Frame Title**:
  * Wide: `usage(<count>)[↵ models · d describe · ? help]`
  * Compact: `usage(<count>)[↵ models · ? help]`
* **Row Grouping**: Each provider renders as **2 linked selectable lines** (`5h` line + `7d` line) sharing the same cursor index `idx`. Moving `j`/`k` selects the entire provider block (highlighting both lines inside `│ ... │`).
* **Optional Credit Line**: If `provider.credit != null`, render a non-selectable green line directly below the `7d` row: ` ✦ reset credit: <credit>` (Wide) or ` ✦ credit: <credit>` (Compact), truncated to `inner`.
* **Provider Spacing**: Insert 1 empty framed row between providers.

#### Fractional Progress Bar Algorithm (`termBar`)

Use Unicode 1/8th-block glyphs for smooth sub-character resolution:

```text
blocks = [" ", "▏", "▎", "▍", "▌", "▋", "▊", "▉", "█"]
clamped = clamp(pct, 0, 100)
exact   = (clamped / 100.0) * barWidth
full    = floor(exact)
frac    = round((exact - full) * 8)
filled  = "█" * full + (blocks[frac] if frac > 0 and full < barWidth else "")
rem     = max(0, barWidth - runeCount(filled))
output  = color(filled, barColor) + color("░" * rem, muted)
```

#### Column Geometry (`usage`)

| Mode | Column Layout (1 leading space, 1 space between columns) | Total Visible Width |
| :--- | :--- | :--- |
| **Compact (`<= 58`)** | `AGENT(11,L)` · `WIN(2)` · `BAR(10)` · `PCT(4,R,0%)` · `RESET(7,R)` · `EST(6,R,$0/~$31)` | `46` cells (`<= 52` inner) |
| **Standard (`59..109`)** | `AGENT(13,L)` · `VENDOR(10,L)` · `WIN(4,L)` · `BAR(16)` · `PCT(6,R,0.0%)` · `RESET(8,R)` · `EST FULL(9,R,$0.00)` | `73` cells (`<= 92` inner) |
| **Wide (`>= 110`)** | Same as Standard with `BAR(24)` | `81` cells (`<= 116` inner) |

*Color rules:* `AGENT` uses provider primary color (`bold`); `VENDOR`, `WIN`, `RESET` use `dim`; `7d PCT` uses `bold`; `EST FULL == $0.00` uses `muted`, otherwise `white`.

### 5.2 View: `models`

* **Frame Title**: `models(<count>)[<filterAgent> · <period>]` when drilled from `usage`, else `models(<count>)[<period>]`.
* **Sort Indicator**: Append `↓` to the active sort column header (`MODEL↓`, `TOKENS↓`, or `COST↓`).

| Mode | Column Layout | Total Visible Width |
| :--- | :--- | :--- |
| **Compact (`<= 58`)** | `MODEL(22,L)` · `TOKENS(10,R)` · `COST(10,R)` | `45` cells |
| **Standard / Wide (`> 58`)** | `AGENT(13,L)` · `PROVIDER(11,L)` · `MODEL(18,L)` · `TOKENS(10,R)` · `COST(10,R)` · `SHARE(7,R)` | `75` cells |

*Token formatting:* `>= 1000` → `(n / 1000).toFixed(1) + "k"` (e.g. `405.7k`); `< 1000` → integer string.

### 5.3 View: `tickets` (Grouped by Ticket ID)

* **Frame Title**: `tickets(<visible>/<total>)[<period> · ↵ drill]`
* **Aggregation Rule**: Group raw run records by `ticket.id` (e.g. `AGENTS-377`). Never repeat the same ticket ID across consecutive rows. Compute `RUNS = len(runs)`, `PROVIDERS = unique(runs.provider).join(",")`, `TOP MODEL = runs[0].model`, `TOKENS = sum(runs.tokens)`, `COST = period == "7d" ? cost7d : cost1d`.

| Mode | Column Layout | Total Visible Width |
| :--- | :--- | :--- |
| **Compact (`<= 58`)** | `TICKET(14,L)` · `RUNS(5,R)` · `PROV(13,L)` · `COST(9,R)` | `45` cells |
| **Standard / Wide (`> 58`)** | `TICKET(14,L)` · `RUNS(5,R)` · `PROVIDERS(24,L)` · `TOP MODEL(16,L)` · `TOKENS(9,R)` · `COST(9,R)` | `83` cells |

*Color rules:* `TICKET` → `white bold`; `RUNS` → `cyan`; `PROVIDERS` & `TOKENS` → `dim`; `TOP MODEL` → top run's model color; `COST` → `amber bold`.

### 5.4 View: `ticket-detail` (Models Inside Selected Ticket)

* **Frame Title**: `models(<count>)[<ticketId> · esc back]`
* **Aggregation Rule**: one row per (agent, provider, model, effort). `LAST` is the time of the newest run; `TOKENS` and `COST` are sums for the shown period; `COST` is `-` when no run has a price.

| Mode | Column Layout | Total Visible Width |
| :--- | :--- | :--- |
| **Compact (`<= 58`)** | `MODEL(22,L)` · `RUNS(5,R)` · `TOKENS(9,R)` · `COST(9,R)` | `49` cells |
| **Standard / Wide (`> 58`)** | `AGENT(13,L)` · `PROVIDER(11,L)` · `MODEL(18,L)` · `EFFORT(7,L)` · `RUNS(5,R)` · `LAST(5,L)` · `TOKENS(9,R)` · `COST(9,R)` | `85` cells |

### 5.4.1 View: `ticket-runs` (Runs of the Selected Row of `ticket-detail`)

* **Frame Title**: `runs(<count>)[<ticketId> · <model> · esc back]`

| Mode | Column Layout | Total Visible Width |
| :--- | :--- | :--- |
| **Compact (`<= 58`)** | `PROVIDER(10,L)` · `MODEL(14,L)` · `TOKENS(8,R)` · `COST(8,R)` | `44` cells |
| **Standard / Wide (`> 58`)** | `TIME(7,L)` · `AGENT(13,L)` · `PROVIDER(11,L)` · `MODEL(16,L)` · `TOKENS(10,R)` · `COST(9,R)` | `72` cells |

### 5.5 View: `describe` (K9s `d` Inspector)

* **Frame Title**: `describe(<title>)`
* **Layout**: Key-value pairs with `KEY(14,L)` in `cyan` + 1 space + `VALUE(trunc to inner - 16)` in semantic color (`white` default, `amber` for costs, `green` for active reset credits).
* **Fields by Parent View**:
  * From `usage`: `Agent`, `Provider`, `As Of`, `5h Usage`, `7d Usage`, `Reset Credits`
  * From `tickets`: `Ticket`, `Total Runs`, `7d Cost`, `Today Cost`, `Providers`, `Models`
  * From `ticket-detail`: `Model`, `Agent`, `Provider`, `Effort`, `Runs`, `Last`, `Tokens`, `Cost`
  * From `models` / `ticket-runs`: `Model`, `Agent`, `Provider`, `Tokens`, `Cost`

### 5.6 View: `help` (K9s `?` / `:h` / `:help` Cheat Sheet)

* **Frame Title**:
  * Wide: `help[k9s commands & keybindings · esc/? close]`
  * Compact: `help[esc/? close]`
* **Wide (`cols > 58`)**: Two-column layout split at `half = floor(inner / 2)`.
  * Left column header (`amber bold`): ` COMMANDS (: prefix + Tab 補全)`
  * Right column header (`amber bold`): ` KEYBINDINGS & NAVIGATION`
  * Each entry: `KEY(14,L)` in `cyan bold` + 1 space + `DESC(colW - 16,L)` in `dim`.
  * Bottom line (after 1 blank row): ` Tip: 輸入 :u 直接按 Enter 即可切換至 usage，或按 Tab 補全完整指令。` in `green`.
* **Compact (`cols <= 58`)**: Single-column stacked layout (`COMMANDS (: + Tab)` section, 1 blank line, `KEYBINDINGS` section).

---

## 6. K9s Interaction Model & Command Prefix Engine

### 6.1 Navigation Stack State

```ts
type ViewName = "usage" | "models" | "tickets" | "ticket-detail" | "ticket-runs" | "describe" | "help";

interface Frame {
  view: ViewName;
  filterAgent?: string; // when drilling from usage -> models
  ticketId?: string;    // when drilling from tickets -> ticket-detail -> ticket-runs
  group?: [string, string, string, string]; // ticket-runs: agent, provider, model, effort
  model?: string;       // ticket-runs: name in the title and breadcrumb
  title?: string;       // for describe
  lines?: Array<{ k: string; v: string; cls?: string }>;
}

interface AppState {
  cols: number;
  stack: Frame[];       // initialized to [{ view: "usage" }]
  selectedIdx: number;
  period: "7d" | "today";
  sortBy: "cost" | "tokens" | "name";
  filterQuery: string;
  promptMode: null | "command" | "filter";
  promptText: string;
  statusMsg: string;
  timestamp: string;
}
```

### 6.2 Command Registry & Prefix / Tab Resolution

Canonical command order:

```text
COMMANDS = ["usage", "models", "tickets", "help", "today", "7d"]
```

**`matchCommand(raw)` resolution order:**

1. Normalize `c = trim(raw).toLowerCase()`. If empty, return `null`.
2. Aliases:
   * `"1d"` → `"today"`
   * `"?"` → `"help"`
   * `"q"`, `"quota"`, `"quotas"` → `"usage"` (backward compatibility)
3. Exact match in `COMMANDS`.
4. First prefix match in `COMMANDS` where `cmd.startsWith(c)`:
   * `:u`, `:us`, `:usa`, `:usag`, `:usage` → `usage`
   * `:m`, `:mo`, `:mod` → `models`
   * `:t`, `:ti`, `:tic` → `tickets`
   * `:to`, `:tod` → `today`
   * `:h`, `:he`, `:hel` → `help`
   * `:7` → `7d`

**Prompt input key handling (`promptMode == "command"`):**

* **`Tab`**:
  * If input is empty → fill `COMMANDS[0]` (`usage`).
  * If input is already an exact command → cycle to `COMMANDS[(idx + 1) % COMMANDS.length]`.
  * Otherwise → complete input to `matchCommand(input)` if non-null.
* **`ArrowRight`** (when cursor is at end of input): Accept ghost suggestion (`matchCommand(input)`).
* **`Enter`**: Execute `matchCommand(input)` immediately (so `:u` + `Enter` switches straight to `usage` without requiring `Tab`). If unrecognized and non-empty, set `statusMsg = 'unknown cmd ":<raw>" — try :u :m :t :h :7d :today (Tab)'`.
* **`Esc`**: Cancel prompt, clear `promptText`, return focus to table.

### 6.3 Global Keybinding Matrix (when `promptMode == null`)

| Key | Action |
| :--- | :--- |
| `j` / `↓` | Move selection cursor down (stops at the last row) |
| `k` / `↑` | Move selection cursor up (stops at the first row) |
| `Enter` | Drill down: `usage` → `models(filterAgent)`, `tickets` → `ticket-detail(ticketId)` → `ticket-runs(group)`, `models`/`ticket-runs` → `describe` |
| `Esc` | Priority chain: (1) close active prompt → (2) clear active `/filter` → (3) pop `state.stack` (no-op if depth == 1) |
| `:` | Open command prompt with prefix/Tab ghost autocomplete |
| `/` | Open live fuzzy filter prompt (matches agent, provider, model, ticket ID) |
| `?` | Toggle `help` view (push if not open; pop if currently in `help`) |
| `d` | Open `describe` KV view for currently selected item (disabled inside `describe` and `help`) |
| `s` | Cycle sort order: `cost` → `tokens` → `name` |
| `t` | Toggle period between `7d` and `today` |
| `r` | Refresh data & update `@HH:MM:SS` timestamp |
| `1` / `2` / `3` | Quick-replace stack root with `usage` / `models` / `tickets` |
| `Ctrl+C` | Quit TUI cleanly (restore terminal alt-screen & cursor) |

---

## 7. Implementation Notes & Acceptance Checklist

### Framework Mapping Hints (Go / Rust / Python)

* **Go (Bubble Tea + Lip Gloss)**: Use `tea.WithAltScreen()`, `lipgloss.RoundedBorder()`, `lipgloss.Width()` for ANSI-safe padding, and `bubbles/textinput` for `:` / `/` prompt mode with custom `Tab` handler.
* **Rust (Ratatui + Crossterm)**: Use `Block::default().borders(Borders::ALL).border_type(BorderType::Rounded)` with `Color::Rgb(r, g, b)` and `TableState` for row selection.
* **Python (Textual)**: Disable CSS rounded cards/shadows inside the main table widget or use a custom `Rich` / `Text` cell renderer to maintain strict character-cell fidelity.

### Local Agent Acceptance Checklist

* \[ \] App launches on `usage` view (never `quota`), with breadcrumb `<usage>` active.
* \[ \] Header shows `claude:<p>%  codex:<p>%  gemini:<p>%` (never `C:` / `X:` / `A:`).
* \[ \] At `54 cols` (mobile SSH), header wraps cleanly to 3 lines with zero horizontal overflow or broken `╭─╮│╰─╯` borders.
* \[ \] At `94 cols` and `118 cols`, all 3 header right-column keybinding groups align on the exact same column.
* \[ \] Selected row (`▌` marker + `#161d2b` bg, text colors unchanged; see `AGENTS-627-tui-selected-row.md`) stays strictly inside `│ ... │` borders.
* \[ \] `:u` + `Enter`, `:u` + `Tab` + `Enter`, and `:usage` + `Enter` all switch to `usage` (same prefix/Tab logic for `:m`, `:t`, `:h`, `:7d`, `:today`).
* \[ \] Pressing `?` or running `:h` opens the Help view; pressing `?` or `Esc` closes it back to the previous view.
* \[ \] `tickets` groups duplicate ticket IDs into 1 row with run counts; pressing `Enter` drills into its models, then into the runs of one model, and `Esc` pops back.

---

## 8. 補充決定

與前面章節衝突時，以本節為準。

1. 只用 Python 標準函式庫。TUI 在 `mata_tui.py`：純函式（按鍵 → 狀態、狀態＋資料＋尺寸 → 畫面列）與終端 I/O 分開，不用 curses。`COLORTERM` 是 truecolor/24bit 時用 24-bit，其他用 256 色；有 `NO_COLOR` 時不輸出顏色，選取列改用 `▸`／`│` 標記，不反白（見 `AGENTS-627-tui-selected-row.md`）。
2. `mata` 不加子命令即開啟 TUI；`mata top` 與原有參數保留。`top --once` 印出純文字畫面，可加 `--view usage|models|tickets|help`；`--snapshot` 也可用於互動模式。
3. `(bold-creek)` 是範例，實際顯示本機短主機名稱，過長則截斷。
4. Header 百分比取主要 bucket 的 7d window；沒有資料顯示 `--`。
5. Provider 順序：claude、codex、gemini、其他。沒有 5h/7d window 的 provider 不列入 usage；只有一個 window 就只有一行；過期 window 顯示 0%，重置時間顯示 `-`。
6. Run 是歸屬到 ticket 的一組（session, model）。snapshot 新增 `runs`：`id`（不透明雜湊）、`ticket`、`agent`、`provider`、`model`、`effort`、`last_at`、`tokens_7d`、`usd_7d`、`tokens_today`、`usd_today`；不含 session 標題或路徑。TIME 當日為 `HH:MM`，否則 `MM/DD`。`runs[0]` 是該期間成本最高的 run。價格未知顯示 `-`，不顯示 `$0.00`。
7. 標準欄位與兩欄 header 只在放得下時使用，否則用 compact；40..200 每個寬度都不超寬。小於 40 欄或 12 列只顯示一行「視窗太小」。
8. 內容超過畫面高度時只有內容區捲動，選取列保持可見。
9. 載入在背景執行緒；第一個畫面 0.3 秒內出現並顯示 loading；新資料到達前保留舊資料；載入錯誤顯示在狀態列。每 30 秒更新，`r` 立即更新。
10. 沒有開啟 prompt 時 `q` 離開；`:q` 等於 usage。Ctrl+C、SIGTERM 與例外都會還原終端。
11. `/` 在單一欄位內做不分大小寫的子序列比對。
12. 不支援滑鼠。
13. 篩選與選取位置屬於各層畫面：進入下一層時篩選是空的，`Esc` 返回後恢復上一層的篩選與選取列。
14. 從 `ticket-runs` 開啟的 describe 多一個 `Effort` 欄位。
15. `--show-3p` 時，agy `3p-*` 額度是獨立的一組，VENDOR 顯示 `3p`。
16. 顯示期間內有價格未知的 token 時，header 總額加上 `+`（`$12.34+`），models 內容區最後固定一行 `+ 1.2M tokens have no price, not in total`；沒有時畫面不變。

### BDD

- S1：開啟即為 usage
  GIVEN: 一份 snapshot
  WHEN: 執行 `mata`，不加子命令
  THEN: 顯示 usage 畫面
  AND: breadcrumb 只有 usage，且為作用中樣式

- S2：54 欄不超寬
  GIVEN: 終端寬度 54 欄
  WHEN: 依序顯示每個畫面
  THEN: 每一列寬度不超過 54
  AND: 框線完整，header 為 3 行

- S3：header 右側對齊
  GIVEN: 終端寬度 94 或 118 欄
  WHEN: 顯示 header
  THEN: `<1-3>`、`<:>`、`<t>` 從同一欄開始

- S4：指令前綴與 Tab
  GIVEN: 任一畫面
  WHEN: 輸入 `:u` 後按 Enter，或按 Tab 再按 Enter
  THEN: 切換到 usage；`:m`、`:t`、`:h`、`:7d`、`:today` 同理
  AND: 未知指令顯示狀態訊息，下一個按鍵清除

- S5：ticket 分組與進入
  GIVEN: 同一 ticket 有多個 run
  WHEN: 在 tickets 選取該 ticket 並按 Enter
  THEN: tickets 每個 ticket 只有一列並顯示 run 數，Enter 後依 model 分組列出，再按 Enter 列出該組的各個 run
  AND: Esc 返回同一個選取列

- S6：help 開關
  GIVEN: 任一畫面
  WHEN: 按 `?`
  THEN: 顯示 help
  AND: 再按 `?` 或 Esc 返回原畫面

- S7：還原終端
  GIVEN: TUI 在真實 pty 中執行
  WHEN: 按 Ctrl+C、收到 SIGTERM，或程式發生例外
  THEN: 離開 alt screen 並顯示游標
  AND: tty 模式與啟動前相同

- S8：選取色範圍
  GIVEN: 有選取列的畫面
  WHEN: 畫出選取列
  THEN: 選取底色涵蓋左右框線之間的 cols - 2 格
  AND: 左右框線沒有選取底色

- S9：所有寬度
  GIVEN: 含全形字與超長名稱的資料
  WHEN: 以 40..200 每個寬度畫出每個畫面
  THEN: 每一列寬度等於終端寬度，框線在兩端
  AND: 小於 40 欄或 12 列只顯示「視窗太小」

- S10：snapshot 相容
  GIVEN: 固定的資料庫與時間
  WHEN: 執行 snapshot
  THEN: 原有的每個 key 與值不變
  AND: 只新增 `runs`，且不含 session id、標題或路徑
