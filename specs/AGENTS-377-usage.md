# AGENTS-377 watchdog: local CLI-agent usage, cost and quota estimate

## Conclusion
1. `collect` reads cc (`~/.claude/projects`), cx (`~/.codex/sessions`), gm (`~/.gemini/antigravity-cli/conversations/*.db`, `immutable=1&mode=ro`) incrementally.
2. Cost = API-equivalent USD (`pricing.json`); no price → `unknown`, excluded from totals.
3. Capacity = consumed ÷ Δused% × 100 per window instance. Sources: cx logs; cc `statusline-tap`; gm `statusline-tap --agent gm` (`quota` = {key: {remaining_fraction, reset_time?, reset_in_seconds?}}, keys `gemini-*`, `3p-*`). used% = (1 − fraction) × 100; window minutes per BDD S34; label = key; no `reset_time` → no `resets_at`. `3p-*` hidden by default; `top --show-3p` shows them.
4. Ticket = `record-dispatch` of same agent + cwd, session start ≥ dispatch start, latest wins.
5. Python stdlib only.
6. cx: `session_meta`/`turn_context`; cc: anthropic + dispatch `--effort`; gm: google, display-name effort.
7. Only `quota` windows shown; passed `resets_at` → 0%. `snapshot --json` feeds `top`, dropdown, window.
8. UI tag `[tool] Provider`, never cc/cx/gm keys: cc `[Claude-Code] Anthropic` #D97757; cx `[Codex] OpenAI` #3FB8AF; gm `[Antigravity] Google` #4285F4 (no % without buckets); strata purple; TICKETS AGENT `[tool]`. Bars: agent colour, yellow > 50 %, red > 80 %.
9. Menu bar title: icon + dot (highest 5h %: green ≤ 50, yellow ≤ 80, red) + each agent's 5h % (else week % + `w`) in its colour; mirror `title_rule`.
10. `top --once --width W --height H [--snapshot F] [--show-3p]`: one frame; `WatchdogBar --render-preview DIR [--fixture F]`: two PNGs.
11. `build.sh` signs with first valid "Apple Development" identity (by SHA-1, name never printed); none → ad-hoc.

## Flow
```
cc/cx jsonl, tap log, agy *.db, title stores -> collect -> usage.db (+titles); record-dispatch -> dispatch
usage.db + pricing.json -> report / snapshot --json -> top | WatchdogBar.app
window instance -> split where used% drops -> newest segment Δ ≥ 1 (gm ≥ 0.25) -> est_full | —
```

## Files
`watchdog.py` (CLI), `pricing.json`, `test_watchdog.py` (S1-S46), `menubar/` (Swift, fixture, build.sh), this spec. State: `~/.local/share/watchdog/`.

## DB tables
`files`; `gm_state`; `cx_state`; `cx_base`; `titles`; `usage`; `sessions`; `quota` (+`bucket`); `dispatch`.

## Snapshot JSON
```
{generated_at, generated_at_display, timezone: "Asia/Taipei", usd_7d, usd_today,
 agents: [{agent, display: {name, short, tag}, windows: [{window_minutes, label: 5h|week|gm key,
  bucket, used_percent, expired, resets_at, resets_at_epoch, resets_in_minutes, snapshot_at,
  est_full_usd|null, history: [[epoch, used_percent]]}]}],
 models_7d | models_today: [{agent, model, provider, tokens, output, usd|null, unknown_tokens}],
 tickets: [{ticket, agent, provider, model, effort, tokens, output, usd|null, unknown_tokens,
  week_pct|null}],
 ticket_totals | ticket_totals_7d: [{ticket, tokens, usd, week_pct|null}], // 7d: ts ≥ now − 7 d
 sessions_7d_unassigned: [{agent, session_id, title, usd, tokens}], // usd desc
 usd_by_agent_7d: {cc, cx, gm, other}, // Σ = usd_7d
 unassigned_usd_7d} // Σ sessions_7d_unassigned.usd
```
Title: cc `agent-name` > `ai-title`; cx `thread_name`; gm `conversation_summaries.title`; else `<tool> <id8>`.
Dropdown: tool cards (`5h`/`7d`, %, reset, `≈ $`|`—`), `7-Day Spend` bar, `Tickets (7d)` (5 rows, scrolls).

## Formulas
- gm: `gen_metadata.data` 1.4: input = 2, cache_read = 5, output = 9 + 10; 1.19 model; 1.21 `(…)` lower-cased, else `unknown`. ts = step `metadata` 1 whose `metadata` 9 = token bytes; unmatched → previous generation, else first step, else mtime. cwd: `history.jsonl`. Unchanged mtime+size skipped; `idx >` max; zero-token skipped.
- cx: Δ = cur − base per field+session; total < base → rebaseline (Δ = 0). input = Δinput − Δcached.
- cost = Σ_type tokens × price[type] / 1e6; non-zero unpriced type → unknown. Haiku 5.5 >100K-prompt rows: long tier.
- Window instance = (agent, window_minutes, resets_at), split where used% drops (agy's week rolls). Δ% = last − first; consumed = usage in t1 < ts ≤ t2; est full = consumed × 100 / Δ%, newest segment with Δ% ≥ 1 (gm ≥ 0.25), else `insufficient data`.
- week_pct: Σ USD × 100 / `est_full_usd` of the agent's week instance containing the event ts; none → newest estimate; unknown → null (`—`).

## BDD
- AGENTS-377-S1：cc 重複事件只算一次
  GIVEN: two cc lines,same ids,output 40 then 50
  WHEN: collect
  THEN: one row,output 50
- AGENTS-377-S2：cc synthetic 排除
  GIVEN: a cc `<synthetic>` line
  WHEN: collect
  THEN: no row
- AGENTS-377-S3：cx 用累計差值
  GIVEN: cx totals 100,250,250,400; each `last_token_usage` 100
  WHEN: collect
  THEN: stored total 400
- AGENTS-377-S4：cx 累計下降重建基準
  GIVEN: cx totals 100,300,50,80
  WHEN: collect
  THEN: stored total 330,no negative delta
- AGENTS-377-S5：增量不重複
  GIVEN: a file gains a full and a partial line
  WHEN: collect ×2,then after completion
  THEN: each line once
- AGENTS-377-S6：API 等值金額
  GIVEN: prices 3/3.75/6/0.3/15,1M each
  WHEN: cost computed
  THEN: 28.05 USD
- AGENTS-377-S7：沒有官方價格不猜
  GIVEN: a cx model absent from `pricing.json`
  WHEN: report
  THEN: tokens shown,cost `unknown`,excluded from totals
- AGENTS-377-S8：額度估算
  GIVEN: cx 300 m 10%→20%,5 USD between
  WHEN: report
  THEN: estimated full 50 USD
- AGENTS-377-S9：statusline tap 不破壞畫面
  GIVEN: original command echoing stdin
  WHEN: `statusline-tap` gets `rate_limits.five_hour.used_percentage` 42
  THEN: stdout = original; log gains 42,ts
  AND: no `rate_limits`/unwritable log: passes through
- AGENTS-377-S10：票號對照
  GIVEN: dispatch AGENTS-379 (cx,D,T),sessions before/after T
  WHEN: report
  THEN: only the later one is AGENTS-379
- AGENTS-377-S11：舊 DB 遷移
  GIVEN: an old DB,one row
  WHEN: `connect`×2,`record-dispatch --provider anthropic --effort low`
  THEN: columns added,row kept,dispatch stored
- AGENTS-377-S12：cx provider/effort 逐事件
  GIVEN: strata rollout: turn low,tokens,turn medium,tokens
  WHEN: collect
  THEN: rows (strata,low),(strata,medium)
- AGENTS-377-S13：回填舊 cx 資料
  GIVEN: two old cx rows,one rollout gone
  WHEN: collect
  THEN: one filled,other unknown/unknown
- AGENTS-377-S14：每票分組
  GIVEN: T-9 for cx and cc (`--effort high`); cx low→medium
  WHEN: report
  THEN: row per agent×provider×model×effort,then TOTAL
- AGENTS-377-S15：只有週額度的帳號
  GIVEN: cx snapshots only for 10080
  WHEN: snapshot,report
  THEN: one week window,no error
- AGENTS-377-S16：snapshot JSON 形狀
  GIVEN: a collected DB
  WHEN: `snapshot --json`
  THEN: keys per "Snapshot JSON"
- AGENTS-377-S17：top 顏色與截斷
  GIVEN: windows used 50,50.1,80,81%
  WHEN: top colours
  THEN: green,yellow,yellow,red
  AND: resets show as `1h 01m`
- AGENTS-377-S18：額度歷史
  GIVEN: cx 5h 90% (old reset),then 5%,8% (new)
  WHEN: snapshot
  THEN: `history` [[t,5],[t,8]],time `+08:00`
- AGENTS-377-S19：top --once 版面
  GIVEN: `menubar/fixture-snapshot.json`
  WHEN: `top --once` at 160×45,60×20
  THEN: ≤W×H,no ANSI,header,keys
  AND: 160 cols: QUOTA pairs side by side,`total $199.16`,`5 tickets`,bars
- AGENTS-377-S20：EFFORT 顏色
  GIVEN: efforts low,medium,high,unknown
  WHEN: styled
  THEN: green,yellow,red,grey; bars agent ≤ 50,yellow > 50,red > 80
- AGENTS-377-S21：選單列標題規則
  GIVEN: cc 5h 21.4%,cx 5h 1%
  WHEN: `title_rule`
  THEN: `21%`,`1%`,green dot; cx week-only 64.6%→`65%w`
  AND: highest 5h 50/50.5/80/80.2→green/yellow/yellow/red
- AGENTS-377-S22：週額度反推
  GIVEN: cx week 10%→20% around 5 USD of a ticket
  WHEN: snapshot
  THEN: row and total `week_pct` 10,report `10.0%`
- AGENTS-377-S23：退回最新估算
  GIVEN: old week instance Δ% < 1,0.5 USD
  WHEN: snapshot
  THEN: newest estimate (50),`week_pct` 11
- AGENTS-377-S24：未知金額為 —
  GIVEN: no price or no week estimate
  WHEN: snapshot
  THEN: `week_pct` null,shown `—`
- AGENTS-377-S25：WEEK% 格式
  GIVEN: 3.0,0.66,0.05
  WHEN: formatted
  THEN: `3.0%`,`0.7%`,`<0.1%`
  AND: top `WEEK%` before TOKENS,qwen `—`
- AGENTS-377-S26：strata 紫色
  GIVEN: fixture qwen4 (strata)
  WHEN: top renders
  THEN: tag,bar,provider style `strata`
- AGENTS-377-S27：gm protobuf 解析
  GIVEN: synthetic agy DB,2 generations with matching steps
  WHEN: collect
  THEN: rows `gm|c1|0`,`gm|c1|1`: gm,google,model/effort from 1.19/1.21
  AND: output = output + thinking,cwd from `history.jsonl`
- AGENTS-377-S28：gm 增量
  GIVEN: a collected agy DB
  WHEN: `collect_gm` unchanged,then after 1 more generation
  THEN: adds 0,then 1 row; `max_idx` 1
- AGENTS-377-S29：gm effort 解析
  GIVEN: `(Low)`,`(MEDIUM)`,none,empty,missing
  WHEN: parsed
  THEN: low,medium,unknown×3
- AGENTS-377-S30：gm 時間對應
  GIVEN: g0,g1,g2; only g0,g2 have a step with equal token bytes
  WHEN: collect
  THEN: g0,g2 get their step ts,g1 g0's
- AGENTS-377-S31：gm 無額度顯示
  GIVEN: fixture gm,windows cleared,gm model row,ticket AGENTS-383
  WHEN: `top`,`title_rule`,`record-dispatch --agent gm`
  THEN: no gm QUOTA/menu part; `[Antigravity]` rows style gm; ticket google,`—`; dispatch stored
- AGENTS-377-S32：gm tap 解析
  GIVEN: `gemini-5h` 0.75,`gemini-weekly` 0.4,`3p-*` 1 no reset,unclear key,no fraction
  WHEN: `tap(...,agent="gm")` then `collect`
  THEN: 5 rows: (300,25),(10080,60),`3p-*` resets_at null,unclear window null
- AGENTS-377-S33：gm tap 不破壞 agy
  GIVEN: the gm tap,no original command
  WHEN: valid JSON,garbage,unwritable log
  THEN: empty stdout,exit 0,no stderr
  AND: with an original command,stdout equals its output
- AGENTS-377-S34：remaining_fraction 轉 used%
  GIVEN: fractions 0.123,0,missing
  WHEN: parsed
  THEN: 87.7,100,skipped; `gemini-5h`/`3p-weekly`→300/10080,`gemini-4-pro`/`15h`→null
- AGENTS-377-S35：gm 額度卡
  GIVEN: logged gm buckets
  WHEN: `snapshot`,`title_rule`,`top`
  THEN: with `show_3p` labels=keys,gemini first; menu gm `25%` (gemini,not 3p); QUOTA lists `3p-weekly`
  AND: fixture gm has the 4 live keys
- AGENTS-377-S36：3p 預設隱藏
  GIVEN: gm buckets `gemini-*` and `3p-*`
  WHEN: `snapshot`,`top --once` without flags
  THEN: QUOTA shows `gemini-5h`,no `3p-`
  AND: `3p-*` rows stay in `quota`
- AGENTS-377-S37：--show-3p 顯示 3p
  GIVEN: the fixture with `3p-5h`,`3p-weekly`
  WHEN: `top --once --show-3p` runs
  THEN: QUOTA shows `gemini-5h`,`3p-5h`,`3p-weekly`
- AGENTS-377-S38：工具名標籤
  GIVEN: agents cc,gm,cx
  WHEN: `display`,`top --once` at 120 columns
  THEN: tags `[Claude-Code] Anthropic`,`[Antigravity] Google`,`[Codex] OpenAI`
  AND: no `[cc]`/`[gm]`/`[cx]`; TICKETS AGENT `[Antigravity]`; lines ≤120
- AGENTS-377-S39：ticket_totals_7d 只含近 7 天
  GIVEN: T-OLD usage 8 days ago,T-NEW 1 day ago
  WHEN: snapshot
  THEN: `ticket_totals_7d` only T-NEW; `ticket_totals` has both
- AGENTS-377-S40：未歸票 + 票 = usd_7d
  GIVEN: T-NEW 10 USD,undispatched session 5 USD,within 7 d
  WHEN: snapshot
  THEN: `unassigned_usd_7d` 5; plus tickets = `usd_7d` 15
- AGENTS-377-S41：下拉清單可捲動
  GIVEN: fixture with ≥ 8 `ticket_totals_7d`
  WHEN: dropdown renders
  THEN: `Tickets (7d)`,rows usd desc,max 5 rows tall,ScrollView
- AGENTS-377-S42：session 標題
  GIVEN: cc `ai-title`+`agent-name`,cx `thread_name`,gm `title`,untitled cc
  WHEN: snapshot
  THEN: user-set cc wins; each tool's title; untitled `cc <id8>`
- AGENTS-377-S43：session 列加總
  GIVEN: unassigned cc,cx,gm sessions
  WHEN: snapshot
  THEN: usd desc; `unassigned_usd_7d`=Σ session usd
- AGENTS-377-S44：usd_by_agent_7d
  GIVEN: cc 11,cx 5 USD
  WHEN: snapshot
  THEN: cc,cx,gm,other; Σ=`usd_7d`
- AGENTS-377-S45：gm 滾動週額度分段
  GIVEN: used% 5.0→0.3→0.6
  WHEN: snapshot
  THEN: gm Δ 0.3 ≥ 0.25→estimate; Δ 0.2,or cx Δ 0.3→null
- AGENTS-377-S46：簽章
  GIVEN: `build.sh`,stub `security` with a hash,or none
  WHEN: it runs
  THEN: signs by hash,name unprinted; none→ad-hoc

## External calls
None at runtime. Pricing from official pages only. Session-title stores read locally (title/id fields), no credentials.

## Known limits
- Estimates are upper bounds (other devices unlogged).
- No price: `codex-auto-review`, `mimo-v2.6-64k`, `lfm3-vl`, old cx, `gemini-3.8-flash-n`, `gemini-4-argon-trial`, `claude-*`.
- gm quota only while agy runs; `3p-*`/null window: no estimate.
