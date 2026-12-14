// WatchdogBar: macOS menu bar item + "watchdog top" window for watchdog.py. Apple frameworks only.
// Every 30 s it runs `python3 watchdog.py snapshot --json` and renders the JSON.
// It never opens SQLite itself.
//   WatchdogBar --window                         also open the window at launch
//   WatchdogBar --render-preview <dir> [--fixture <json>]
//                                                render dropdown.png + window.png (2x) and exit
import SwiftUI
import AppKit

// MARK: - Snapshot JSON (additive fields are optional)

struct QWindow: Decodable, Sendable {
    let window_minutes: Int?   // null: gm bucket of unclear length, shown by its key
    let label: String
    let bucket: String?   // gm agy key; 3p-* never drives the menu bar
    let used_percent: Double?
    let resets_at: String
    let resets_at_epoch: Double?
    let resets_in_minutes: Int?
    let est_full_usd: Double?
    let history: [[Double]]?
}
struct Display: Decodable, Sendable { let name: String; let short: String; let tag: String }
struct Agent: Decodable, Sendable { let agent: String; let display: Display?; let windows: [QWindow] }
struct ModelRow: Decodable, Sendable {
    let agent: String; let model: String; let tokens: Int; let usd: Double?; let provider: String?
}
struct Ticket: Decodable, Sendable {
    let ticket: String; let agent: String; let provider: String; let model: String
    let effort: String; let tokens: Int; let usd: Double?; let week_pct: Double?
}
struct TicketTotal: Decodable, Sendable {
    let ticket: String; let tokens: Int; let usd: Double; let week_pct: Double?
}
struct UnassignedSession: Decodable, Sendable {
    let agent: String; let session_id: String; let title: String; let usd: Double; let tokens: Int
}
struct Snapshot: Decodable, Sendable {
    let generated_at: String
    let generated_at_display: String?
    let agents: [Agent]
    let usd_7d: Double
    let usd_today: Double?
    let models_7d: [ModelRow]?
    let models_today: [ModelRow]?
    let tickets: [Ticket]?
    let ticket_totals: [TicketTotal]
    let ticket_totals_7d: [TicketTotal]?
    let unassigned_usd_7d: Double?
    let sessions_7d_unassigned: [UnassignedSession]?
    let usd_by_agent_7d: [String: Double]?
    var stamp: String { generated_at_display ?? generated_at }
}

let watchdogPy: String = (Bundle.main.object(forInfoDictionaryKey: "WatchdogPy") as? String)
    ?? "\(NSHomeDirectory())/Desktop/dev/harness/watchdog/watchdog.py"

func python() -> String {
    for p in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        where FileManager.default.isExecutableFile(atPath: p) { return p }
    return "/usr/bin/python3"
}

func loadSnapshot() throws -> Snapshot {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: python())
    p.arguments = [watchdogPy, "snapshot", "--json"]
    let out = Pipe()
    p.standardOutput = out
    p.standardError = FileHandle.nullDevice
    try p.run()
    let data = out.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return try JSONDecoder().decode(Snapshot.self, from: data)
}

// MARK: - Shared conventions

extension Color {
    init(hex: UInt32) {
        self.init(red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255)
    }
}
enum Palette {
    static let claude = Color(hex: 0xD97757)
    static let codex = Color(hex: 0x3FB8AF)
    static let google = Color(hex: 0x4285F4)
    static let strata = Color(hex: 0x9B7BEA)
    static let green = Color(hex: 0x4CC38A)
    static let yellow = Color(hex: 0xE5B94E)
    static let red = Color(hex: 0xE5534B)
    static let grey = Color(hex: 0x8B949E)
    static let bg = Color(hex: 0x16191E)
    static let panel = Color(hex: 0x1C2026)
    static let line = Color.white.opacity(0.10)
}

func agentColor(_ a: String) -> Color {
    a == "cc" ? Palette.claude : (a == "cx" ? Palette.codex : (a == "gm" ? Palette.google : Palette.grey))
}
/// Agents without quota windows (gm before its agy statusline-tap logs): no card, row or menu %.
func hasQuota(_ a: Agent) -> Bool { !visibleWindows(a).isEmpty }
func agentName(_ a: Agent) -> String {
    a.display?.tag ?? (a.agent == "cc" ? "[Claude-Code] Anthropic" : a.agent == "cx" ? "[Codex] OpenAI" : a.agent == "gm" ? "[Antigravity] Google" : a.agent)
}
/// agy `3p-*` buckets stay in the DB but are hidden everywhere in the app.
func visibleWindows(_ a: Agent) -> [QWindow] { a.windows.filter { !($0.bucket ?? "").hasPrefix("3p-") } }
func agentShort(_ a: String) -> String { a == "cc" ? "Claude-Code" : a == "cx" ? "Codex" : a == "gm" ? "Antigravity" : a }
func providerColor(_ p: String) -> Color {
    switch p.lowercased() {
    case "anthropic": return Palette.claude
    case "openai": return Palette.codex
    case "strata": return Palette.strata
    case "google": return Palette.google
    default: return Palette.grey
    }
}
func providerName(_ p: String) -> String {
    switch p.lowercased() {
    case "anthropic": return "Anthropic"
    case "openai": return "OpenAI"
    case "google": return "Google"
    default: return p.prefix(1).uppercased() + p.dropFirst()
    }
}
/// Bar colour: agent colour, yellow above 50 %, red above 80 %.
func barColor(_ agent: String, _ pct: Double) -> Color {
    pct > 80 ? Palette.red : (pct > 50 ? Palette.yellow : agentColor(agent))
}
func effortColor(_ e: String) -> Color {
    switch e.lowercased() {
    case "low": return Palette.green
    case "medium": return Palette.yellow
    case "high": return Palette.red
    default: return Palette.grey
    }
}
func usd(_ v: Double?) -> String { v.map { String(format: "$%.2f", $0) } ?? "unknown" }
/// WEEK % cell: 3.0%, <0.1%, or — when unknown (mirrors pct_text).
func weekPct(_ p: Double?) -> String {
    guard let p else { return "—" }
    return p > 0 && p < 0.1 ? "<0.1%" : String(format: "%.1f%%", p)
}
func tokens(_ n: Int) -> String {
    let f = NumberFormatter(); f.numberStyle = .decimal; f.locale = Locale(identifier: "en_US")
    return f.string(from: NSNumber(value: n)) ?? "\(n)"
}
/// top / window: 3h 45m, 150h 05m.
func hoursText(_ m: Int?) -> String {
    guard let m else { return "-" }
    return "\(m / 60)h \(String(format: "%02d", m % 60))m"
}
/// dropdown: 3h45m (21:40) or 6d6h (12-20 00:00).
func dropdownResets(_ w: QWindow) -> String {
    guard let m = w.resets_in_minutes else { return "-" }
    let f = DateFormatter()
    f.timeZone = TimeZone(identifier: "Asia/Taipei")
    var at = ""
    if let e = w.resets_at_epoch {
        f.dateFormat = m >= 1440 ? "MM-dd HH:mm" : "HH:mm"
        at = " (" + f.string(from: Date(timeIntervalSince1970: e)) + ")"
    }
    return (m >= 1440 ? "\(m / 1440)d\((m % 1440) / 60)h" : "\(m / 60)h\(String(format: "%02d", m % 60))m") + at
}

/// Menu bar title rule (mirrored by watchdog.title_rule in Python).
struct TitleRule {
    var dot: Color
    var parts: [(agent: String, text: String)]
    init(_ s: Snapshot?) {
        var parts: [(String, String)] = [], fives: [Double] = []
        for a in s?.agents ?? [] {
            if let w = a.windows.first(where: { $0.window_minutes == 300 && !($0.bucket ?? "").hasPrefix("3p-") }) {
                let p = w.used_percent ?? 0; fives.append(p)
                parts.append((a.agent, "\(Int(p.rounded()))%"))
            } else if let w = a.windows.first(where: { $0.window_minutes == 10080 && !($0.bucket ?? "").hasPrefix("3p-") }) {
                parts.append((a.agent, "\(Int((w.used_percent ?? 0).rounded()))%w"))
            }
        }
        let hi = fives.max() ?? 0
        dot = hi <= 50 ? Palette.green : (hi <= 80 ? Palette.yellow : Palette.red)
        self.parts = parts
    }
}

let iconName: String = NSImage(systemSymbolName: "dog.fill", accessibilityDescription: nil) != nil
    ? "dog.fill" : "pawprint.fill"

// MARK: - Model

@MainActor
final class Model: ObservableObject {
    @Published var snap: Snapshot?
    @Published var error: String?
    @Published var titleImage: NSImage = NSImage(size: NSSize(width: 18, height: 18))
    private var timer: Timer?

    init(fixed: Snapshot? = nil) {
        if let fixed { snap = fixed; return }
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { _ in
            Task { @MainActor in self.refresh() }
        }
        renderTitle()
    }

    func refresh() {
        Task.detached {
            var snap: Snapshot?, err: String?
            do { snap = try loadSnapshot() } catch { err = "\(error)" }
            let result = snap, message = err
            await MainActor.run {
                if let result { self.snap = result; self.error = nil } else { self.error = message }
                self.renderTitle()
            }
        }
    }

    func renderTitle() {
        let dark = NSApp?.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) != .aqua
        let r = ImageRenderer(content: TitleView(rule: TitleRule(snap), failed: snap == nil && error != nil)
            .environment(\.colorScheme, dark ? .dark : .light))
        r.scale = NSScreen.main?.backingScaleFactor ?? 2
        if let img = r.nsImage { img.isTemplate = false; titleImage = img }
    }
}

struct TitleView: View {
    let rule: TitleRule
    let failed: Bool
    var body: some View {
        HStack(spacing: 4) {
            ZStack(alignment: .bottomTrailing) {
                Image(systemName: iconName).font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.primary).frame(width: 18, height: 16)
                Circle().fill(failed ? Palette.grey : rule.dot).frame(width: 6, height: 6)
                    .overlay(Circle().stroke(Color.black.opacity(0.4), lineWidth: 0.5))
            }
            ForEach(Array(rule.parts.enumerated()), id: \.offset) { _, p in
                Text(p.text).font(.system(size: 12, weight: .semibold).monospacedDigit())
                    .foregroundStyle(agentColor(p.agent))
            }
        }
        .padding(.horizontal, 2).frame(height: 18)
    }
}

// MARK: - Dropdown (menu bar panel)

/// Reset countdown for the dropdown: 3m, 3h 52m, 5d 14h.
func countdown(_ m: Int?) -> String {
    guard let m else { return "—" }
    if m >= 1440 { return "\(m / 1440)d \((m % 1440) / 60)h" }
    return m >= 60 ? "\(m / 60)h \(String(format: "%02d", m % 60))m" : "\(m)m"
}
func windowLabel(_ w: QWindow) -> String {
    w.window_minutes == 300 ? "5h" : (w.window_minutes == 10080 ? "7d" : w.label)
}
func toolTitle(_ a: String) -> String { a == "cc" ? "Claude Code" : agentShort(a) }
func agentProvider(_ a: String) -> String { a == "cc" ? "Anthropic" : a == "cx" ? "OpenAI" : a == "gm" ? "Google" : "Other" }

/// Tool glyph: owner's logo PNG from the app bundle (assets/), falling back to the drawn glyph if missing.
func toolLogo(_ agent: String) -> NSImage? {
    let name = agent == "cc" ? "claude" : agent == "cx" ? "openai" : agent == "gm" ? "antigravity" : nil
    guard let n = name, let url = Bundle.main.url(forResource: n, withExtension: "png") else { return nil }
    return NSImage(contentsOf: url)
}

struct ToolGlyph: View {
    let agent: String; var size: CGFloat = 20
    var body: some View {
        let c = agentColor(agent)
        if let img = toolLogo(agent) {
            Image(nsImage: img).resizable().interpolation(.high).scaledToFit()
                .frame(width: size * 1.2, height: size)
        } else {
        Group {
            if agent == "cc" {
                Text("A\\").font(.system(size: size * 0.8, weight: .heavy, design: .rounded))
            } else if agent == "cx" {
                Image(systemName: "hurricane").font(.system(size: size * 0.9, weight: .semibold))
            } else if agent == "gm" {
                Image(systemName: "sparkle").font(.system(size: size * 0.95, weight: .bold))
            } else { Image(systemName: "circle.grid.2x2").font(.system(size: size * 0.8)) }
        }.foregroundStyle(c).frame(width: size * 1.2, height: size)
        }
    }
}

struct TagPill: View {
    let text: String; let color: Color; var size: CGFloat = 12
    var body: some View {
        Text(text).font(.system(size: size)).foregroundStyle(color).lineLimit(1)
            .padding(.horizontal, 8).padding(.vertical, 2)
            .background(Capsule().fill(color.opacity(0.14)))
            .overlay(Capsule().stroke(color.opacity(0.5), lineWidth: 1))
    }
}

struct SegmentBar: View {
    let pct: Double; let agent: String; var segments = 24
    var body: some View {
        let on = pct <= 0 ? 0 : max(1, Int((pct / 100 * Double(segments)).rounded()))
        HStack(spacing: 1.6) {
            ForEach(0..<segments, id: \.self) { i in
                RoundedRectangle(cornerRadius: 1)
                    .fill(i < on ? barColor(agent, pct) : Color.white.opacity(0.14))
                    .frame(width: 2.8, height: 15)
            }
        }
    }
}

struct SpendBar: View {
    let parts: [(Color, Double)]
    var body: some View {
        GeometryReader { g in
            let total = max(0.0001, parts.reduce(0) { $0 + $1.1 })
            let gap: CGFloat = 1.5
            let live = parts.filter { $1 > 0 }
            let avail = g.size.width - gap * CGFloat(max(0, live.count - 1))
            HStack(spacing: gap) {
                ForEach(Array(live.enumerated()), id: \.offset) { _, p in
                    Capsule().fill(p.0).frame(width: max(3, avail * p.1 / total))
                }
            }.frame(width: g.size.width, alignment: .leading)
        }.frame(height: 9)
    }
}

/// One row of the mixed list: a ticket or an unassigned session.
struct SpendRow: Identifiable {
    let id: String; let usd: Double; let ticket: Bool; let agent: String; let text: String
}

func spendRows(_ s: Snapshot) -> [SpendRow] {
    var rows = (s.ticket_totals_7d ?? []).map { SpendRow(id: "t-\($0.ticket)", usd: $0.usd, ticket: true, agent: "", text: $0.ticket) }
    rows += (s.sessions_7d_unassigned ?? []).map {
        SpendRow(id: "s-\($0.agent)-\($0.session_id)", usd: $0.usd, ticket: false, agent: $0.agent, text: $0.title)
    }
    return rows.sorted { $0.usd > $1.usd }
}

struct DropdownView: View {
    @ObservedObject var model: Model
    var openTop: () -> Void = {}
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text("watchdog").font(.system(size: 18, weight: .bold))
                let ok = model.error == nil, c = ok ? Palette.green : Palette.red
                HStack(spacing: 5) {
                    Circle().fill(c).frame(width: 6, height: 6)
                    Text(ok ? "Active" : "Error").font(.system(size: 12))
                }.foregroundStyle(c).padding(.horizontal, 8).padding(.vertical, 2)
                    .background(Capsule().fill(c.opacity(0.15)))
                    .overlay(Capsule().stroke(c.opacity(0.5), lineWidth: 1))
                Spacer()
                HStack(spacing: 14) {
                    HeaderIcon(icon: "arrow.clockwise", help: "Refresh") { model.refresh() }
                    HeaderIcon(icon: "terminal", help: "Open watchdog top") { openTop() }
                    HeaderIcon(icon: "xmark", help: "Quit (⌘Q)") { NSApplication.shared.terminate(nil) }
                        .keyboardShortcut("q")
                }
            }.padding(.bottom, 10)
            Divider().overlay(Palette.line).padding(.bottom, 12)
            if let s = model.snap { content(s) } else {
                Text(model.error.map { "Error: \($0)" } ?? "Loading…").padding(.vertical, 14)
            }
            Divider().overlay(Palette.line).padding(.top, 12).padding(.bottom, 8)
            HStack(spacing: 5) {
                Image(systemName: "clock").font(.system(size: 11))
                Text("Updated \(model.snap?.stamp ?? "—")").font(.system(size: 12))
            }.foregroundStyle(.secondary).frame(maxWidth: .infinity)
        }
        .padding(16)
        .frame(width: 480)
        .background(Palette.panel)
        .environment(\.colorScheme, .dark)
        .foregroundStyle(.white)
    }

    func card(_ a: Agent) -> some View {
        let c = agentColor(a.agent)
        return VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                ToolGlyph(agent: a.agent)
                Text(toolTitle(a.agent)).font(.system(size: 15, weight: .semibold))
                TagPill(text: agentProvider(a.agent), color: c)
            }.padding(.bottom, 2)
            ForEach(visibleWindows(a), id: \.label) { w in
                let p = w.used_percent ?? 0
                HStack(spacing: 8) {
                    Text(windowLabel(w)).foregroundStyle(.secondary).frame(width: 24, alignment: .leading)
                    SegmentBar(pct: p, agent: a.agent)
                    Text("\(Int(p.rounded()))%").fontWeight(.bold).foregroundStyle(barColor(a.agent, p))
                        .frame(width: 40, alignment: .trailing)
                    HStack(spacing: 4) {
                        Image(systemName: "clock").font(.system(size: 11))
                        Text(countdown(w.resets_in_minutes)).lineLimit(1).fixedSize()
                    }.foregroundStyle(.secondary)
                    Spacer(minLength: 2)
                    Text(w.est_full_usd.map { String(format: "≈ $%.0f", $0) } ?? "—")
                        .lineLimit(1).fixedSize()
                }.font(.system(size: 13).monospacedDigit())
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.white.opacity(0.04)))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(0.14), lineWidth: 1))
    }

    func listRow(_ r: SpendRow, top: Double) -> some View {
        HStack(spacing: 8) {
            Group {
                if r.ticket { Image(systemName: "ticket").font(.system(size: 14)).foregroundStyle(.secondary) }
                else { ToolGlyph(agent: r.agent, size: 14) }
            }.frame(width: 20)
            Group {
                if r.ticket {
                    Text(r.text).font(.system(size: 12.5, design: .monospaced)).lineLimit(1)
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.30)))
                } else {
                    Text(r.text).font(.system(size: 12.5)).lineLimit(1).truncationMode(.tail)
                        .foregroundStyle(Color.white.opacity(0.85))
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .background(RoundedRectangle(cornerRadius: 6).fill(Color.white.opacity(0.08)))
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.14)))
                }
            }.frame(width: 190, alignment: .leading)
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.07))
                    Capsule().fill(Color.white.opacity(0.42))
                        .frame(width: max(3, g.size.width * (top > 0 ? r.usd / top : 0)))
                }
            }.frame(height: 6)
            Text(String(format: "$%.2f", r.usd)).font(.system(size: 14, weight: .semibold).monospacedDigit())
                .frame(width: 68, alignment: .trailing)
        }.frame(height: 26)
    }

    @ViewBuilder func content(_ s: Snapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(s.agents.filter(hasQuota), id: \.agent) { a in card(a) }
            HStack(spacing: 8) {
                Image(systemName: "chart.bar").font(.system(size: 15)).foregroundStyle(.secondary)
                Text("7-Day Spend").font(.system(size: 16, weight: .semibold))
                TagPill(text: "API eq.", color: Palette.grey)
                Spacer()
                Text(String(format: "$%.2f", s.usd_7d)).font(.system(size: 18, weight: .bold).monospacedDigit())
            }.padding(.top, 8)
            let by = s.usd_by_agent_7d ?? [:]
            SpendBar(parts: [(Palette.claude, by["cc"] ?? 0), (Palette.codex, by["cx"] ?? 0),
                             (Palette.google, by["gm"] ?? 0), (Palette.grey, by["other"] ?? 0)])
            HStack(spacing: 6) {
                Image(systemName: "ticket").font(.system(size: 13))
                Text("Tickets (7d)").font(.system(size: 13))
            }.foregroundStyle(.secondary).padding(.top, 6)
            let rows = spendRows(s), top = rows.first?.usd ?? 0
            let rowsView = VStack(alignment: .leading, spacing: 4) {
                ForEach(rows) { listRow($0, top: top) }
            }.frame(maxWidth: .infinity, alignment: .leading)
            let listH = CGFloat(min(max(rows.count, 1), 5)) * 30 - 4
            if previewMode {   // ImageRenderer draws no ScrollView content: show the clipped top 5 rows
                rowsView.frame(height: listH, alignment: .top).clipped()
            } else {
                ScrollView(.vertical, showsIndicators: true) { rowsView }.frame(height: listH)
            }
        }
    }
}

/// Icon-only header button (SF Symbol at header text size, tooltip via .help).
struct HeaderIcon: View {
    let icon: String; let help: String; let action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: icon).font(.system(size: 16))
                .foregroundStyle(.secondary).frame(width: 18, height: 18).contentShape(Rectangle())
        }.buttonStyle(.plain).help(help)
    }
}

// MARK: - "watchdog top" window

struct Ring: View {
    let pct: Double; let color: Color
    var body: some View {
        ZStack {
            Circle().stroke(color.opacity(0.18), lineWidth: 6)
            Circle().trim(from: 0, to: max(0.005, min(1, pct / 100)))
                .stroke(color, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                .rotationEffect(.degrees(-90))
            Text(String(format: "%.1f%%", pct)).font(.system(size: 15, weight: .semibold).monospacedDigit())
                .foregroundStyle(color)
        }.frame(width: 72, height: 72)
    }
}

struct Sparkline: View {
    let points: [[Double]]; let color: Color
    var body: some View {
        GeometryReader { g in
            let pts = normalized(g.size)
            if pts.count >= 2 {
                ZStack {
                    Path { p in
                        p.move(to: CGPoint(x: pts[0].x, y: g.size.height))
                        pts.forEach { p.addLine(to: $0) }
                        p.addLine(to: CGPoint(x: pts.last!.x, y: g.size.height))
                        p.closeSubpath()
                    }.fill(LinearGradient(colors: [color.opacity(0.35), color.opacity(0)],
                                          startPoint: .top, endPoint: .bottom))
                    Path { p in p.addLines(pts) }.stroke(color, lineWidth: 1.6)
                }
            } else {
                Text("no history").font(.system(size: 10)).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }
    func normalized(_ size: CGSize) -> [CGPoint] {
        guard points.count >= 2, let t0 = points.first?[0], let t1 = points.last?[0] else { return [] }
        let maxY = max(1, points.map { $0[1] }.max() ?? 1)
        let span = max(1, t1 - t0)
        return points.map { CGPoint(x: ($0[0] - t0) / span * size.width,
                                    y: size.height - $0[1] / maxY * (size.height - 2) - 1) }
    }
}

struct QuotaCard: View {
    let agent: Agent; let w: QWindow
    var body: some View {
        let c = agentColor(agent.agent), p = w.used_percent ?? 0
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(agentName(agent)).font(.system(size: 14, weight: .semibold)).foregroundStyle(c)
                    .lineLimit(1).fixedSize()
                Text(w.label == "week" ? "Week" : w.label).font(.system(size: 12, weight: .medium))
                    .foregroundStyle(c.opacity(0.8)).lineLimit(1)
            }
            HStack(alignment: .center, spacing: 14) {
                Ring(pct: p, color: barColor(agent.agent, p))
                VStack(alignment: .leading, spacing: 6) {
                    HStack { Text("Resets in").foregroundStyle(.secondary); Spacer()
                        Text(hoursText(w.resets_in_minutes)).fontWeight(.semibold) }
                    HStack { Text("Est. Full").foregroundStyle(.secondary); Spacer()
                        Text(w.est_full_usd.map { String(format: "$%.2f", $0) } ?? "-").fontWeight(.semibold) }
                    Sparkline(points: w.history ?? [], color: c).frame(height: 28)
                }.font(.system(size: 12).monospacedDigit())
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(c.opacity(0.10)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(c.opacity(0.35)))
    }
}

struct Pill: View {
    let text: String; let color: Color; var mono = false
    var body: some View {
        Text(text).font(.system(size: 11, weight: .medium, design: mono ? .monospaced : .default))
            .foregroundStyle(color).padding(.horizontal, 6).padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: 4).fill(color.opacity(0.14)))
            .overlay(RoundedRectangle(cornerRadius: 4).stroke(color.opacity(0.45)))
    }
}

struct Glyph: View {
    let provider: String
    var body: some View {
        let c = providerColor(provider)
        Text(String(providerName(provider).prefix(1))).font(.system(size: 10, weight: .bold))
            .foregroundStyle(c).frame(width: 18, height: 18)
            .background(Circle().fill(c.opacity(0.18)))
    }
}

struct Section<Content: View, Trailing: View>: View {
    let title: String
    @ViewBuilder var trailing: Trailing
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack { Text(title).font(.system(size: 13, weight: .semibold)); Spacer(); trailing }
            content
        }
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.white.opacity(0.03)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(Palette.line))
    }
}

struct KeyButton: View {
    let icon: String; let key: String; let title: String; let action: () -> Void
    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: icon).foregroundStyle(.secondary)
                Text(key).foregroundStyle(.secondary)
                Text(title)
            }.font(.system(size: 12.5)).padding(.horizontal, 10).padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color.white.opacity(0.05)))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.15)))
        }.buttonStyle(.plain)
    }
}

struct TopWindowView: View {
    @ObservedObject var model: Model
    @State var period = "7d"
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider().overlay(Palette.line)
            if let s = model.snap {
                VStack(alignment: .leading, spacing: 16) { quota(s); models(s); tickets(s) }.padding(18)
            } else {
                Text(model.error.map { "Error: \($0)" } ?? "Loading…").padding(18)
            }
            Spacer(minLength: 0)
        }
        .frame(minWidth: 1100, idealWidth: 1280)
        .background(Palette.bg)
        .foregroundStyle(.white)
        .environment(\.colorScheme, .dark)
    }

    var header: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    Text("watchdog top").font(.system(size: 15, weight: .bold))
                    HStack(spacing: 4) {
                        Circle().fill(Palette.green).frame(width: 6, height: 6)
                        Text("Live Monitor").font(.system(size: 11, weight: .medium))
                    }.foregroundStyle(Palette.green).padding(.horizontal, 8).padding(.vertical, 2)
                        .background(Capsule().fill(Palette.green.opacity(0.15)))
                }
                Text(model.snap?.stamp ?? "-").font(.system(size: 12).monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            Spacer()
            KeyButton(icon: "command", key: "Q", title: "Quit") { NSApplication.shared.terminate(nil) }
                .keyboardShortcut("q")
            KeyButton(icon: "arrow.clockwise", key: "R", title: "Refresh") { model.refresh() }
                .keyboardShortcut("r", modifiers: [])
            KeyButton(icon: "calendar", key: "T", title: period == "7d" ? "Today/7d" : "Today/7d · today") {
                period = period == "7d" ? "today" : "7d"
            }.keyboardShortcut("t", modifiers: [])
        }.padding(.horizontal, 18).padding(.vertical, 12)
        .background(Color.white.opacity(0.04))
    }

    func quota(_ s: Snapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("QUOTA").font(.system(size: 13, weight: .semibold))
            HStack(spacing: 14) {
                ForEach(s.agents.filter(hasQuota), id: \.agent) { a in
                    ForEach(visibleWindows(a), id: \.label) { w in QuotaCard(agent: a, w: w) }
                }
            }
        }
    }

    func models(_ s: Snapshot) -> some View {
        let rows = (period == "7d" ? s.models_7d : s.models_today) ?? []
        let total = period == "7d" ? s.usd_7d : (s.usd_today ?? 0)
        let top = rows.compactMap { $0.usd }.max() ?? 0
        return Section(title: period == "7d" ? "LAST 7 DAYS BY AGENT/MODEL" : "TODAY BY AGENT/MODEL") {
            Pill(text: String(format: "Total $%.2f", total), color: Palette.green)
        } content: {
            VStack(spacing: 9) {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, r in
                    let prov = r.provider ?? (r.agent == "cc" ? "anthropic" : "openai")
                    HStack(spacing: 10) {
                        Glyph(provider: prov)
                        Text(r.model).font(.system(size: 13)).frame(width: 230, alignment: .leading)
                        Pill(text: prov == "anthropic" ? "[Claude-Code] Anthropic" : prov == "openai"
                             ? "[Codex] OpenAI" : prov == "google" ? "[Antigravity] Google" : providerName(prov), color: providerColor(prov))
                            .frame(width: 190, alignment: .trailing)
                        Text("\(tokens(r.tokens)) tokens").font(.system(size: 12.5).monospacedDigit())
                            .frame(width: 170, alignment: .trailing)
                        GeometryReader { g in
                            ZStack(alignment: .leading) {
                                Capsule().fill(Color.white.opacity(0.08))
                                if let u = r.usd, top > 0 {
                                    Capsule().fill(agentColor(r.agent))
                                        .frame(width: max(6, g.size.width * u / top))
                                }
                            }
                        }.frame(height: 7)
                        Text(usd(r.usd)).font(.system(size: 13, weight: .semibold).monospacedDigit())
                            .frame(width: 80, alignment: .trailing)
                    }
                }
            }
        }
    }

    func tickets(_ s: Snapshot) -> some View {
        let ts = s.tickets ?? []
        let n = Set(ts.map { $0.ticket }).count
        let cols: [(String, CGFloat, Alignment)] = [("TICKET ID", 120, .leading), ("TYPE", 120, .leading),
            ("PROVIDER", 140, .leading), ("MODEL", 0, .leading), ("EFFORT", 110, .leading),
            ("WEEK %", 80, .trailing), ("TOKENS", 130, .trailing), ("COST", 100, .trailing)]
        func cell<V: View>(_ i: Int, _ v: V) -> some View {
            Group {
                if cols[i].1 == 0 { v.frame(maxWidth: .infinity, alignment: cols[i].2) }
                else { v.frame(width: cols[i].1, alignment: cols[i].2) }
            }
        }
        return Section(title: "TICKETS") {
            Text("\(n) tickets").font(.system(size: 12)).foregroundStyle(.secondary)
        } content: {
            VStack(spacing: 8) {
                HStack(spacing: 0) {
                    ForEach(0..<cols.count, id: \.self) { i in
                        cell(i, Text(cols[i].0).font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(.secondary))
                    }
                }
                ForEach(Array(ts.enumerated()), id: \.offset) { _, t in
                    HStack(spacing: 0) {
                        cell(0, Text(t.ticket))
                        cell(1, Pill(text: agentShort(t.agent), color: t.provider.lowercased() == "strata"
                            ? Palette.strata : agentColor(t.agent)))
                        cell(2, Text(providerName(t.provider)).foregroundStyle(
                            t.provider.lowercased() == "strata" ? Palette.strata : Color.primary))
                        cell(3, Text(t.model).lineLimit(1))
                        cell(4, Pill(text: t.effort.uppercased(), color: effortColor(t.effort)))
                        cell(5, Text(weekPct(t.week_pct)))
                        cell(6, Text(tokens(t.tokens)))
                        cell(7, Text(usd(t.usd)))
                    }.font(.system(size: 12.5, design: .monospaced))
                }
            }
        }
    }
}

// MARK: - Window + app wiring

@MainActor
final class TopWindow {
    static var window: NSWindow?
    static func show(_ model: Model) {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
                             styleMask: [.titled, .closable, .miniaturizable, .resizable,
                                         .fullSizeContentView],
                             backing: .buffered, defer: false)
            w.title = "watchdog top"
            w.titlebarAppearsTransparent = true
            w.appearance = NSAppearance(named: .darkAqua)
            w.isReleasedWhenClosed = false
            w.contentView = NSHostingView(rootView: TopWindowView(model: model)
                .padding(.top, 18).background(Palette.bg))
            w.center()
            window = w
        }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ n: Notification) {
        if CommandLine.arguments.contains("--window") {
            Task { @MainActor in TopWindow.show(SharedModel.model) }
        }
    }
}

@MainActor enum SharedModel { static let model = Model() }

struct WatchdogBarApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var model = SharedModel.model
    var body: some Scene {
        MenuBarExtra {
            DropdownView(model: model) {
                NSApp.keyWindow?.close()
                TopWindow.show(model)
            }
        } label: {
            Image(nsImage: model.titleImage)
        }
        .menuBarExtraStyle(.window)
    }
}

nonisolated(unsafe) var previewMode = false

// MARK: - Offscreen preview (no TCC: ImageRenderer only)

@MainActor
func renderPreview(dir: String, fixture: String?) -> Int32 {
    previewMode = true
    _ = NSApplication.shared
    let snap: Snapshot
    do {
        if let fixture {
            snap = try JSONDecoder().decode(Snapshot.self, from: Data(contentsOf: URL(fileURLWithPath: fixture)))
        } else { snap = try loadSnapshot() }
    } catch { FileHandle.standardError.write("snapshot: \(error)\n".data(using: .utf8)!); return 1 }
    try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let model = Model(fixed: snap)
    func save<V: View>(_ v: V, _ name: String) -> Bool {
        let r = ImageRenderer(content: v)
        r.scale = 2
        guard let cg = r.cgImage,
              let png = NSBitmapImageRep(cgImage: cg).representation(using: .png, properties: [:])
        else { return false }
        let path = (dir as NSString).appendingPathComponent(name)
        do { try png.write(to: URL(fileURLWithPath: path)); print(path); return true } catch { return false }
    }
    let title = TitleView(rule: TitleRule(snap), failed: false).padding(6)
        .background(Color(hex: 0x2B2F36)).environment(\.colorScheme, .dark)
    let ok = save(VStack(alignment: .trailing, spacing: 8) { title; DropdownView(model: model) }
                    .padding(10).background(Color(hex: 0x0F1115)), "dropdown.png")
        && save(TopWindowView(model: model).frame(width: 1280).fixedSize(horizontal: false, vertical: true),
                "window.png")
    return ok ? 0 : 1
}

@main
enum Main {
    static func main() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--render-preview"), i + 1 < args.count {
            var fixture: String?
            if let f = args.firstIndex(of: "--fixture"), f + 1 < args.count { fixture = args[f + 1] }
            let code = MainActor.assumeIsolated { renderPreview(dir: args[i + 1], fixture: fixture) }
            exit(code)
        }
        WatchdogBarApp.main()
    }
}
