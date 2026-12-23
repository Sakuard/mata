// WatchdogBar: macOS Dynamic Island Liquid Glass HUD + menu bar + "watchdog top" window for watchdog.py.
// Apple frameworks only. Every 30 s it runs `python3 watchdog.py snapshot --json` and renders the JSON.
//   WatchdogBar --window                         also open the window at launch
//   WatchdogBar --render-preview <dir> [--fixture <json>]
//                                                render preview PNGs (2x) and exit
//   WatchdogBar --self-test <suite> [--fixture <json>]
//                                                run headless layout/state-machine checks and print JSON
import SwiftUI
import AppKit
import Combine

// MARK: - Snapshot JSON (additive fields are optional)

struct QWindow: Decodable, Sendable {
    let window_minutes: Int?
    let label: String
    let bucket: String?
    let used_percent: Double?
    let resets_at: String
    let resets_at_epoch: Double?
    let resets_in_minutes: Int?
    let snapshot_at: String?
    let est_full_usd: Double?
    let history: [[Double]]?
}
struct ResetCredits: Decodable, Sendable {
    let available_count: Int
    let expires_at: String?
    let expires_at_epoch: Int?
}
struct Display: Decodable, Sendable { let name: String; let short: String; let tag: String }
struct Agent: Decodable, Sendable {
    let agent: String
    let display: Display?
    let windows: [QWindow]
    let quota_updated_at: String?
    let reset_credits: ResetCredits?
}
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

// MARK: - Design Tokens & Liquid Glass Palette

extension Color {
    init(hex: UInt32, alpha: Double = 1.0) {
        self.init(.sRGB,
                  red: Double((hex >> 16) & 0xFF) / 255,
                  green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255,
                  opacity: alpha)
    }
}

enum Palette {
    // Spec Section 2 tokens (Dark Tinted Liquid Glass Polarity)
    static let coral = Color(hex: 0xE57A55)
    static let amber = Color(hex: 0xEAB154)
    static let teal = Color(hex: 0x34C3A4)
    static let blue = Color(hex: 0x5B8CFF)
    static let emerald = Color(hex: 0x34D399)
    static let violet = Color(hex: 0x9B87FF)
    static let peach = Color(hex: 0xFFBFA0)
    static let textPrimary = Color(hex: 0xF4F5F8)
    static let textSecondary = Color(hex: 0xF4F5F8, alpha: 0.68)
    static let textMuted = Color(hex: 0xF4F5F8, alpha: 0.50)

    // Semantic aliases
    static let claude = coral
    static let codex = teal
    static let google = blue
    static let strata = Color(hex: 0x9B7BEA)
    static let green = emerald
    static let yellow = amber
    static let red = Color(hex: 0xE5534B)
    static let grey = Color(hex: 0x8B949E)
    static let bg = Color(hex: 0x0B0D14)
    static let panel = Color(hex: 0x141722)
    static let notchBlack = Color(hex: 0x020203)
    static let line = Color.white.opacity(0.10)
}

func agentColor(_ a: String) -> Color {
    a == "cc" ? Palette.coral : (a == "cx" ? Palette.teal : (a == "gm" ? Palette.blue : Palette.grey))
}
func hasQuota(_ a: Agent) -> Bool { !visibleWindows(a).isEmpty }
func agentName(_ a: Agent) -> String {
    a.display?.tag ?? (a.agent == "cc" ? "[Claude-Code] Anthropic" : a.agent == "cx" ? "[Codex] OpenAI" : a.agent == "gm" ? "[Antigravity] Google" : a.agent)
}
func visibleWindows(_ a: Agent) -> [QWindow] { a.windows.filter { !($0.bucket ?? "").hasPrefix("3p-") } }
func agentShort(_ a: String) -> String { a == "cc" ? "Claude-Code" : a == "cx" ? "Codex" : a == "gm" ? "Antigravity" : a }
func toolTitle(_ a: String) -> String { a == "cc" ? "Claude Code" : agentShort(a) }
func providerColor(_ p: String) -> Color {
    switch p.lowercased() {
    case "anthropic": return Palette.coral
    case "openai": return Palette.teal
    case "strata": return Palette.strata
    case "google": return Palette.blue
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
func barColor(_ agent: String, _ pct: Double) -> Color {
    pct > 80 ? Palette.red : (pct > 50 ? Palette.amber : agentColor(agent))
}
func effortColor(_ e: String) -> Color {
    switch e.lowercased() {
    case "low": return Palette.emerald
    case "medium": return Palette.amber
    case "high": return Palette.red
    default: return Palette.grey
    }
}
func usd(_ v: Double?) -> String { v.map { String(format: "$%.2f", $0) } ?? "unknown" }
func weekPct(_ p: Double?) -> String {
    guard let p else { return "—" }
    return p > 0 && p < 0.1 ? "<0.1%" : String(format: "%.1f%%", p)
}
func tokens(_ n: Int) -> String {
    let f = NumberFormatter(); f.numberStyle = .decimal; f.locale = Locale(identifier: "en_US")
    return f.string(from: NSNumber(value: n)) ?? "\(n)"
}
func hoursText(_ m: Int?) -> String {
    guard let m else { return "-" }
    return "\(m / 60)h \(String(format: "%02d", m % 60))m"
}
func countdown(_ m: Int?) -> String {
    guard let m else { return "—" }
    if m >= 1440 { return "\(m / 1440)d \((m % 1440) / 60)h" }
    return m >= 60 ? "\(m / 60)h \(String(format: "%02d", m % 60))m" : "\(m)m"
}
func shortStamp(_ stamp: String?) -> String {
    guard let s = stamp, !s.isEmpty else { return "—" }
    let parts = s.split(separator: " ")
    if parts.count >= 2 { return String(parts[1]) }
    return s
}
func shortDataStamp(_ stamp: String?) -> String? {
    guard let s = stamp, !s.isEmpty, s != "-" else { return nil }
    if s.count >= 16, s.dropFirst(4).first == "-" {
        return String(s.dropFirst(5))  // "2026-12-23 16:54" -> "12-23 16:54"
    }
    return s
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
        dot = hi <= 50 ? Palette.emerald : (hi <= 80 ? Palette.amber : Palette.red)
        self.parts = parts
    }
}

let iconName: String = NSImage(systemSymbolName: "dog.fill", accessibilityDescription: nil) != nil
    ? "dog.fill" : "pawprint.fill"

func providerAgent(_ key: String) -> String? {
    switch key.lowercased() {
    case "cc", "anthropic": return "cc"
    case "cx", "openai": return "cx"
    case "gm", "google", "gemini", "antigravity": return "gm"
    default: return nil
    }
}

func toolLogo(_ agentOrProvider: String) -> NSImage? {
    let name: String?
    switch agentOrProvider.lowercased() {
    case "cc", "anthropic": name = "claude"
    case "cx", "openai": name = "openai"
    case "gm", "google", "gemini", "antigravity": name = "antigravity"
    default: name = nil
    }
    guard let n = name, let url = Bundle.main.url(forResource: n, withExtension: "png") else { return nil }
    return NSImage(contentsOf: url)
}

struct ToolGlyph: View {
    let agent: String; var size: CGFloat = 16
    var body: some View {
        let c = providerAgent(agent).map(agentColor) ?? providerColor(agent)
        if let img = toolLogo(agent) {
            Image(nsImage: img).resizable().interpolation(.high).scaledToFit()
                .frame(width: size * 1.15, height: size)
        } else {
            // Fallback for providers without a logo asset (e.g. Strata)
            Text(String(providerName(agent).prefix(1)))
                .font(.system(size: max(9, size * 0.62), weight: .bold))
                .foregroundStyle(c)
                .frame(width: size, height: size)
                .background(Circle().fill(c.opacity(0.18)))
                .frame(width: size * 1.15, height: size)
        }
    }
}

// MARK: - C(3, n) Geometry, Gauge Metrics & Tickets Data

enum IslandState: String {
    case dormant
    case peek
    case expanded
}

enum IslandHoverMode: String {
    case hoverAuto
    case hoverPeek
}

enum IslandLayoutMode: String {
    case radial
    case split
}

enum IslandTab: String {
    case quotas
    case tickets
}

struct NotchMetrics: Equatable, Sendable {
    let width: CGFloat
    let height: CGFloat
    var hasNotch: Bool { width > 0 && height > 0 }
    static let none = NotchMetrics(width: 0, height: 0)

    @MainActor
    static func from(screen: NSScreen?) -> NotchMetrics {
        guard let s = screen else { return .none }
        let topInset = s.safeAreaInsets.top
        guard topInset > 0,
              let left = s.auxiliaryTopLeftArea,
              let right = s.auxiliaryTopRightArea else {
            return .none
        }
        let gap = right.minX - left.maxX
        guard gap > 0 else { return .none }
        return NotchMetrics(width: gap, height: topInset)
    }
}

enum IslandGeometry {
    static let notchSize = CGSize(width: 154, height: 31)
    static let peekSize = CGSize(width: 344, height: 36)
    static let outerFramePadding = EdgeInsets(top: 0, leading: 5, bottom: 5, trailing: 5)
    static let outerBottomRadius: CGFloat = 28

    static let dormantItemSlotWidth: CGFloat = 52
    static let dormantItemSpacing: CGFloat = 10
    static let dormantOuterPad: CGFloat = 12
    static let dormantNotchPad: CGFloat = 10
    static let dormantDotSlotWidth: CGFloat = 14

    static let sliverMinWidth: CGFloat = 22
    static let sliverMaxWidth: CGFloat = 38
    static let sliverHeight: CGFloat = 2
    static let sliverBottomInset: CGFloat = 3
    static let sliverPeriodSeconds: Double = 3.4
    static let sliverMinOpacity: Double = 0.32
    static let sliverMaxOpacity: Double = 0.85
    static let sliverFadeOutSeconds: Double = 0.25

    static func sliverFrame(in bounds: NSRect, width: CGFloat, notch: NotchMetrics) -> NSRect {
        let h = notch.hasNotch ? notch.height : notchSize.height
        let notchBottomY = bounds.height - h
        let x = bounds.midX - width / 2
        let y = notchBottomY + sliverBottomInset
        return NSRect(x: x, y: y, width: width, height: sliverHeight)
    }

    static func innerBottomRadius(for state: IslandState) -> CGFloat {
        switch state {
        case .dormant: return 14
        case .peek: return 18
        case .expanded: return 23
        }
    }

    static func splitDormantParts(_ parts: [(agent: String, text: String)])
        -> (left: [(agent: String, text: String)], right: [(agent: String, text: String)])
    {
        let n = parts.count
        guard n > 0 else { return ([], []) }
        let leftCount = n == 1 ? 1 : n / 2
        return (Array(parts.prefix(leftCount)), Array(parts.dropFirst(leftCount)))
    }

    static func dormantWingWidth(partCount: Int) -> CGFloat {
        guard partCount > 0 else { return 0 }
        let leftCount = partCount == 1 ? 1 : partCount / 2
        let rightCount = partCount - leftCount
        let leftW = dormantOuterPad + dormantDotSlotWidth
            + CGFloat(leftCount) * dormantItemSlotWidth
            + CGFloat(max(0, leftCount - 1)) * dormantItemSpacing
            + dormantNotchPad
        let rightW: CGFloat = rightCount == 0 ? 0 : (
            dormantNotchPad
            + CGFloat(rightCount) * dormantItemSlotWidth
            + CGFloat(max(0, rightCount - 1)) * dormantItemSpacing
            + dormantOuterPad
        )
        return max(leftW, rightW)
    }

    static func dormantSize(partCount: Int, notch: NotchMetrics = .none) -> CGSize {
        if notch.hasNotch {
            let wing = dormantWingWidth(partCount: partCount)
            return CGSize(width: notch.width + wing * 2, height: notch.height)
        }
        guard partCount > 0 else { return notchSize }
        let w = max(notchSize.width, CGFloat(52 + partCount * 54 + max(0, partCount - 1) * 10))
        return CGSize(width: w, height: notchSize.height)
    }

    static func size(
        state: IslandState,
        mode: IslandLayoutMode,
        tab: IslandTab,
        activeCount: Int,
        dormantPartCount: Int = 0,
        notch: NotchMetrics = .none
    ) -> CGSize {
        switch state {
        case .dormant:
            return dormantSize(partCount: dormantPartCount, notch: notch)
        case .peek:
            return peekSize
        case .expanded:
            switch mode {
            case .radial:
                if tab == .tickets { return CGSize(width: 540, height: 318) }
                switch activeCount {
                case 3...: return CGSize(width: 640, height: 312)
                case 2: return CGSize(width: 506, height: 312)
                case 1: return CGSize(width: 444, height: 256)
                default: return CGSize(width: 420, height: 210)
                }
            case .split:
                switch activeCount {
                case 3...: return CGSize(width: 676, height: 298)
                case 2: return CGSize(width: 628, height: 268)
                default: return CGSize(width: 588, height: 248)
                }
            }
        }
    }

    static func hitSize(
        state: IslandState,
        mode: IslandLayoutMode,
        tab: IslandTab,
        activeCount: Int,
        dormantPartCount: Int = 0,
        notch: NotchMetrics = .none
    ) -> CGSize {
        let base = size(
            state: state,
            mode: mode,
            tab: tab,
            activeCount: activeCount,
            dormantPartCount: dormantPartCount,
            notch: notch
        )
        if state == .expanded {
            return CGSize(
                width: base.width + outerFramePadding.leading + outerFramePadding.trailing,
                height: base.height + outerFramePadding.top + outerFramePadding.bottom
            )
        }
        return base
    }

    static func hitRect(
        in bounds: NSRect,
        state: IslandState,
        mode: IslandLayoutMode,
        tab: IslandTab,
        activeCount: Int,
        dormantPartCount: Int = 0,
        notch: NotchMetrics = .none
    ) -> NSRect {
        let sz = hitSize(
            state: state,
            mode: mode,
            tab: tab,
            activeCount: activeCount,
            dormantPartCount: dormantPartCount,
            notch: notch
        )
        let x = (bounds.width - sz.width) / 2
        let y = bounds.height - sz.height
        return NSRect(x: x, y: y, width: sz.width, height: sz.height)
    }

    static func hitContains(_ rect: NSRect, point: CGPoint, allowTopOvershoot: Bool = true) -> Bool {
        guard point.x >= rect.minX && point.x < rect.maxX else { return false }
        guard point.y >= rect.minY else { return false }
        if allowTopOvershoot {
            return true
        }
        return point.y <= rect.maxY
    }

    static func isPointOnUpperScreen(
        screenPoint: CGPoint,
        panelFrame: NSRect,
        screens: [NSRect]
    ) -> Bool {
        guard screenPoint.y > panelFrame.maxY else { return false }
        return screens.contains { s in
            s.minY >= panelFrame.maxY - 1 &&
            screenPoint.x >= s.minX && screenPoint.x < s.maxX &&
            screenPoint.y >= s.minY && screenPoint.y <= s.maxY
        }
    }

    static func dormantItemFrames(
        in bounds: NSRect,
        parts: [(agent: String, text: String)],
        notch: NotchMetrics
    ) -> (barRect: NSRect, notchRect: NSRect, items: [(agent: String, text: String, rect: NSRect)]) {
        let barRect = hitRect(
            in: bounds,
            state: .dormant,
            mode: .radial,
            tab: .quotas,
            activeCount: parts.count,
            dormantPartCount: parts.count,
            notch: notch
        )
        let notchRect = notch.hasNotch
            ? NSRect(x: barRect.midX - notch.width / 2, y: barRect.minY, width: notch.width, height: notch.height)
            : .zero
        let itemH: CGFloat = 18
        let itemY = barRect.midY - itemH / 2
        var frames: [(agent: String, text: String, rect: NSRect)] = []

        if notch.hasNotch {
            let split = splitDormantParts(parts)
            // Left wing: right-aligned against notchRect.minX - dormantNotchPad
            let leftItemsTotalW = CGFloat(split.left.count) * dormantItemSlotWidth
                + CGFloat(max(0, split.left.count - 1)) * dormantItemSpacing
            var lx = notchRect.minX - dormantNotchPad - leftItemsTotalW
            for p in split.left {
                frames.append((p.agent, p.text, NSRect(x: lx, y: itemY, width: dormantItemSlotWidth, height: itemH)))
                lx += dormantItemSlotWidth + dormantItemSpacing
            }
            // Right wing: left-aligned against notchRect.maxX + dormantNotchPad
            var rx = notchRect.maxX + dormantNotchPad
            for p in split.right {
                frames.append((p.agent, p.text, NSRect(x: rx, y: itemY, width: dormantItemSlotWidth, height: itemH)))
                rx += dormantItemSlotWidth + dormantItemSpacing
            }
        } else {
            let totalW = dormantDotSlotWidth
                + CGFloat(parts.count) * dormantItemSlotWidth
                + CGFloat(max(0, parts.count - 1)) * dormantItemSpacing
            var x = barRect.midX - totalW / 2 + dormantDotSlotWidth
            for p in parts {
                frames.append((p.agent, p.text, NSRect(x: x, y: itemY, width: dormantItemSlotWidth, height: itemH)))
                x += dormantItemSlotWidth + dormantItemSpacing
            }
        }
        return (barRect, notchRect, frames)
    }
}

enum IslandGlowMetrics {
    static func sliverState(phase: Double, isDormant: Bool) -> (width: CGFloat, opacity: Double) {
        let u = phase - floor(phase)
        let half = u <= 0.5 ? (u * 2.0) : ((1.0 - u) * 2.0)
        let eased = 0.5 - 0.5 * cos(half * .pi)
        let w = IslandGeometry.sliverMinWidth
            + (IslandGeometry.sliverMaxWidth - IslandGeometry.sliverMinWidth) * CGFloat(eased)
        let op = isDormant
            ? (IslandGeometry.sliverMinOpacity
               + (IslandGeometry.sliverMaxOpacity - IslandGeometry.sliverMinOpacity) * eased)
            : 0.0
        return (w, op)
    }

    static func horizonGlowScale(for state: IslandState) -> CGFloat {
        switch state {
        case .dormant: return 0.70
        case .peek: return 0.95
        case .expanded: return 1.48
        }
    }
}

enum IslandStatusIndicator {
    static func showsDot(error: String?) -> Bool {
        error != nil
    }

    static func dotHex(error: String?) -> String? {
        error != nil ? "F87171" : nil
    }
}

struct GaugeMetrics {
    let agent: String
    let title: String
    let inner5h: Double
    let outer7d: Double
    let innerReset: Int?
    let outerReset: Int?
    let innerEstUsd: Double?
    let outerEstUsd: Double?
    let updatedAt: String?
    let resetCredits: ResetCredits?
    let innerColor: Color
    let outerColor: Color
    let innerHex: String
    let outerHex: String

    init(_ a: Agent) {
        agent = a.agent
        title = toolTitle(a.agent)
        let ws = visibleWindows(a)
        let w5 = ws.first(where: { $0.window_minutes == 300 })
        let w7 = ws.first(where: { $0.window_minutes == 10080 })
        inner5h = w5?.used_percent ?? 0
        outer7d = w7?.used_percent ?? 0
        innerReset = w5?.resets_in_minutes
        outerReset = w7?.resets_in_minutes
        innerEstUsd = w5?.est_full_usd
        outerEstUsd = w7?.est_full_usd
        updatedAt = a.quota_updated_at ?? ws.compactMap(\.snapshot_at).filter { $0 != "-" }.max()
        resetCredits = a.reset_credits
        switch a.agent {
        case "cc":
            innerColor = Palette.coral; outerColor = Palette.amber
            innerHex = "E57A55"; outerHex = "EAB154"
        case "cx":
            innerColor = Palette.teal; outerColor = Palette.teal
            innerHex = "34C3A4"; outerHex = "34C3A4"
        case "gm":
            innerColor = Palette.blue; outerColor = Palette.blue
            innerHex = "5B8CFF"; outerHex = "5B8CFF"
        default:
            innerColor = Palette.grey; outerColor = Palette.grey
            innerHex = "8B949E"; outerHex = "8B949E"
        }
    }
}

struct SpendRow: Identifiable {
    let id: String
    let usd: Double
    let ticket: Bool
    let agent: String
    let text: String
}

struct FilteredSpend {
    let rows: [SpendRow]
    let maxUsd: Double
    let totalUsd: Double
    let parts: [(Color, Double)]

    func fillRatio(for row: SpendRow) -> Double {
        guard maxUsd > 0 else { return 0.08 }
        return max(0.08, min(1.0, row.usd / maxUsd))
    }
}

func primaryAgentByTicket(_ s: Snapshot) -> [String: String] {
    var sums: [String: [String: Double]] = [:]
    for t in s.tickets ?? [] {
        sums[t.ticket, default: [:]][t.agent, default: 0] += (t.usd ?? 0)
    }
    var map: [String: String] = [:]
    for (ticket, byAgent) in sums {
        if let best = byAgent.max(by: { $0.value < $1.value }) {
            map[ticket] = best.key
        }
    }
    return map
}

func filteredSpend(_ s: Snapshot, activeAgents: Set<String>) -> FilteredSpend {
    let allQuotaAgents = Set(s.agents.filter(hasQuota).map(\.agent))
    let isAllActive = !allQuotaAgents.isEmpty && activeAgents.isSuperset(of: allQuotaAgents)
    let agentMap = primaryAgentByTicket(s)

    var rows: [SpendRow] = []
    for t in s.ticket_totals_7d ?? [] {
        let ag = agentMap[t.ticket] ?? "other"
        if isAllActive || activeAgents.contains(ag) {
            rows.append(SpendRow(id: "t-\(t.ticket)", usd: t.usd, ticket: true, agent: ag, text: t.ticket))
        }
    }
    for u in s.sessions_7d_unassigned ?? [] {
        if isAllActive || activeAgents.contains(u.agent) {
            rows.append(SpendRow(id: "s-\(u.agent)-\(u.session_id)", usd: u.usd, ticket: false, agent: u.agent, text: u.title))
        }
    }
    rows.sort { $0.usd > $1.usd }

    let by = s.usd_by_agent_7d ?? [:]
    let ccUsd = activeAgents.contains("cc") ? (by["cc"] ?? 0) : 0
    let cxUsd = activeAgents.contains("cx") ? (by["cx"] ?? 0) : 0
    let gmUsd = activeAgents.contains("gm") ? (by["gm"] ?? 0) : 0
    let otherUsd = isAllActive ? (by["other"] ?? 0) : 0
    let parts: [(Color, Double)] = [
        (Palette.coral, ccUsd),
        (Palette.teal, cxUsd),
        (Palette.blue, gmUsd),
        (Palette.grey, otherUsd),
    ]
    let total = isAllActive ? s.usd_7d : (ccUsd + cxUsd + gmUsd)
    return FilteredSpend(rows: rows, maxUsd: rows.first?.usd ?? 0, totalUsd: total, parts: parts)
}

func maxLoadPercent(_ s: Snapshot?, activeAgents: Set<String>) -> Double {
    guard let s else { return 0 }
    var hi = 0.0
    for a in s.agents where hasQuota(a) && activeAgents.contains(a.agent) {
        for w in visibleWindows(a) {
            hi = max(hi, w.used_percent ?? 0)
        }
    }
    return hi
}

// MARK: - Motion State Machine

@MainActor
final class IslandStateMachine: ObservableObject {
    static let graceDurationMs: Int = 240
    static let proximityThreshold: CGFloat = 155

    @Published var state: IslandState = .dormant
    @Published var hoverMode: IslandHoverMode = .hoverAuto
    @Published var layoutMode: IslandLayoutMode = .radial
    @Published var tab: IslandTab = .quotas
    @Published var pinned: Bool = false
    @Published var proximityGlow: Double = 0
    @Published var pointerNorm: CGPoint = CGPoint(x: 0.5, y: 0.25)
    @Published var blueprintSweep: CGFloat = 0
    @Published var showBlueprint: Bool = false
    @Published var contentRevealed: Bool = false
    @Published var arcFillProgress: CGFloat = 0
    @Published var activeAgents: Set<String> = ["cc", "cx", "gm"]
    @Published var notch: NotchMetrics = .none

    private var retractWork: DispatchWorkItem?
    private var sweepWork: DispatchWorkItem?
    private(set) var mouseEnterCount: Int = 0
    private(set) var mouseExitCount: Int = 0

    static let popOutSpring = Animation.spring(response: 0.52, dampingFraction: 0.78)
    static let retractSpring = Animation.spring(response: 0.38, dampingFraction: 0.94)
    static let contentEase = Animation.easeOut(duration: 0.34)

    init(initialState: IslandState = .dormant, notch: NotchMetrics = .none) {
        self.state = initialState
        self.notch = notch
        if initialState == .peek {
            self.proximityGlow = 0.55
        } else if initialState == .expanded {
            self.contentRevealed = true
            self.arcFillProgress = 1
            self.proximityGlow = 0.92
        }
    }

    var horizonGlowOpacity: Double { proximityGlow }
    var horizonGlowScale: CGFloat { IslandGlowMetrics.horizonGlowScale(for: state) }

    func updateProximity(distance: CGFloat) {
        guard state == .dormant else { return }
        let target: Double = distance < Self.proximityThreshold ? 0.38 : 0
        if abs(proximityGlow - target) > 0.01 {
            withAnimation(.easeOut(duration: 0.24)) { proximityGlow = target }
        }
    }

    func mouseEntered() {
        mouseEnterCount += 1
        cancelRetract()
        switch hoverMode {
        case .hoverAuto:
            expand()
        case .hoverPeek:
            if state == .dormant {
                withAnimation(Self.popOutSpring) {
                    state = .peek
                    proximityGlow = 0.55
                }
            }
        }
    }

    func clickIsland() {
        cancelRetract()
        if state == .peek || state == .dormant {
            expand()
        }
    }

    func expand() {
        cancelRetract()
        let wasExpanded = state == .expanded
        withAnimation(Self.popOutSpring) {
            state = .expanded
            proximityGlow = 0.92
        }
        if !wasExpanded {
            triggerBlueprintSweep()
            withAnimation(Self.contentEase.delay(0.078)) {
                contentRevealed = true
            }
            withAnimation(.easeOut(duration: 0.64).delay(0.12)) {
                arcFillProgress = 1.0
            }
        }
    }

    func triggerBlueprintSweep() {
        sweepWork?.cancel()
        blueprintSweep = 0
        showBlueprint = true
        withAnimation(.easeInOut(duration: 0.515)) {
            blueprintSweep = 1.0
        }
        let work = DispatchWorkItem { [weak self] in
            self?.showBlueprint = false
        }
        sweepWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.54, execute: work)
    }

    func mouseExited() {
        mouseExitCount += 1
        guard !pinned else { return }
        scheduleRetract(delayMs: Self.graceDurationMs)
    }

    func scheduleRetract(delayMs: Int) {
        cancelRetract()
        let work = DispatchWorkItem { [weak self] in
            Task { @MainActor in self?.retractNow() }
        }
        retractWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(delayMs), execute: work)
    }

    func cancelRetract() {
        retractWork?.cancel()
        retractWork = nil
    }

    func retractNow() {
        guard !pinned else { return }
        cancelRetract()
        withAnimation(.easeOut(duration: 0.23)) {
            contentRevealed = false
            arcFillProgress = 0
        }
        withAnimation(Self.retractSpring) {
            state = .dormant
            proximityGlow = 0
        }
    }

    func togglePin() {
        pinned.toggle()
        if pinned { cancelRetract() }
    }

    func toggleAgent(_ id: String) {
        if activeAgents.contains(id) {
            activeAgents.remove(id)
        } else {
            activeAgents.insert(id)
        }
    }

    func restoreAllAgents(_ snap: Snapshot?) {
        let all = Set((snap?.agents ?? []).filter(hasQuota).map(\.agent))
        activeAgents = all.isEmpty ? ["cc", "cx", "gm"] : all
    }
}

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

// MARK: - Liquid Glass Shapes & Material Surfaces

struct BottomRoundedShape: Shape {
    var bottomRadius: CGFloat
    var animatableData: CGFloat {
        get { bottomRadius }
        set { bottomRadius = newValue }
    }
    func path(in rect: CGRect) -> Path {
        let r = min(bottomRadius, min(rect.width / 2, rect.height))
        var p = Path()
        p.move(to: CGPoint(x: rect.minX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY - r))
        p.addArc(center: CGPoint(x: rect.maxX - r, y: rect.maxY - r),
                 radius: r, startAngle: .degrees(0), endAngle: .degrees(90), clockwise: false)
        p.addLine(to: CGPoint(x: rect.minX + r, y: rect.maxY))
        p.addArc(center: CGPoint(x: rect.minX + r, y: rect.maxY - r),
                 radius: r, startAngle: .degrees(90), endAngle: .degrees(180), clockwise: false)
        p.closeSubpath()
        return p
    }
}

struct IridescentRimGradient {
    static let gradient = LinearGradient(
        stops: [
            .init(color: Color.white.opacity(0.42), location: 0.0),
            .init(color: Color(red: 130/255, green: 195/255, blue: 255/255, opacity: 0.48), location: 0.28),
            .init(color: Color(red: 186/255, green: 145/255, blue: 255/255, opacity: 0.45), location: 0.55),
            .init(color: Color(red: 255/255, green: 192/255, blue: 155/255, opacity: 0.50), location: 0.80),
            .init(color: Color.white.opacity(0.32), location: 1.0),
        ],
        startPoint: .topLeading,
        endPoint: .bottomTrailing
    )
}

struct LiquidGlassShellModifier: ViewModifier {
    let bottomRadius: CGFloat
    let isDormant: Bool
    let namespace: Namespace.ID

    func body(content: Content) -> some View {
        let darkFill = LinearGradient(
            colors: [
                Color(red: 20/255, green: 23/255, blue: 34/255, opacity: isDormant ? 0.98 : 0.78),
                Color(red: 11/255, green: 13/255, blue: 20/255, opacity: isDormant ? 1.0 : 0.88),
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        let shape = BottomRoundedShape(bottomRadius: bottomRadius)

        if #available(macOS 26.0, *), !previewMode {
            let uneven = UnevenRoundedRectangle(
                topLeadingRadius: 0,
                bottomLeadingRadius: bottomRadius,
                bottomTrailingRadius: bottomRadius,
                topTrailingRadius: 0
            )
            content
                .background(isDormant ? AnyShapeStyle(Palette.notchBlack) : AnyShapeStyle(darkFill), in: uneven)
                .glassEffect(.regular.tint(.black.opacity(0.32)).interactive(), in: uneven)
                .glassEffectID("mata.island", in: namespace)
                .overlay(uneven.stroke(IridescentRimGradient.gradient, lineWidth: isDormant ? 0.6 : 1.2))
                .overlay(
                    uneven.stroke(Color.white.opacity(isDormant ? 0.08 : 0.24), lineWidth: 0.8)
                        .mask(VStack { Rectangle().frame(height: 2); Spacer() })
                )
        } else {
            content
                .background(isDormant ? AnyShapeStyle(Palette.notchBlack) : AnyShapeStyle(darkFill), in: shape)
                .overlay(shape.stroke(IridescentRimGradient.gradient, lineWidth: isDormant ? 0.6 : 1.2))
                .overlay(
                    shape.stroke(Color.white.opacity(isDormant ? 0.08 : 0.24), lineWidth: 0.8)
                        .mask(VStack { Rectangle().frame(height: 2); Spacer() })
                )
        }
    }
}

struct RecessedGlassPane<Content: View>: View {
    @State private var hovered = false
    @ViewBuilder var content: Content

    var body: some View {
        content
            .padding(.vertical, 12)
            .padding(.horizontal, 13)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .fill(Color.white.opacity(hovered ? 0.072 : 0.045))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .stroke(Color.white.opacity(0.16), lineWidth: 0.8)
                    .mask(VStack { Rectangle().frame(height: 3); Spacer() })
            )
            .overlay(
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .stroke(Color.white.opacity(0.08), lineWidth: 0.6)
            )
            .onHover { hovered = $0 }
    }
}

// MARK: - Concentric Dual-Ring Gauge, Spend Ribbon & Tickets List

struct ConcentricQuotaGauge: View {
    let metrics: GaugeMetrics
    var size: CGFloat = 84
    var fillProgress: CGFloat = 1.0

    var body: some View {
        let outerStroke: CGFloat = size >= 92 ? 6.5 : 5.5
        let innerStroke: CGFloat = size >= 92 ? 6.5 : 5.5
        let innerSize: CGFloat = size - (outerStroke * 2) - 10
        let outerTrim = max(0.008, min(1.0, (metrics.outer7d / 100.0) * Double(fillProgress)))
        let innerTrim = max(0.008, min(1.0, (metrics.inner5h / 100.0) * Double(fillProgress)))

        ZStack {
            // Outer ring = 7d
            Circle()
                .stroke(metrics.outerColor.opacity(0.16), lineWidth: outerStroke)
            Circle()
                .trim(from: 0, to: outerTrim)
                .stroke(metrics.outerColor, style: StrokeStyle(lineWidth: outerStroke, lineCap: .round))
                .rotationEffect(.degrees(-90))

            // Inner ring = 5h
            Circle()
                .stroke(metrics.innerColor.opacity(0.16), lineWidth: innerStroke)
                .frame(width: innerSize, height: innerSize)
            Circle()
                .trim(from: 0, to: innerTrim)
                .stroke(metrics.innerColor, style: StrokeStyle(lineWidth: innerStroke, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .frame(width: innerSize, height: innerSize)

            // Center hero numeral
            VStack(spacing: 0) {
                Text("\(Int(metrics.inner5h.rounded()))%")
                    .font(.system(size: size >= 92 ? 19 : 16, weight: .bold).monospacedDigit())
                    .foregroundStyle(Palette.textPrimary)
                Text("5h")
                    .font(.system(size: 9, weight: .medium, design: .monospaced))
                    .foregroundStyle(Palette.textMuted)
            }
        }
        .frame(width: size, height: size)
    }
}

struct MiniLoadRing: View {
    let pct: Double
    var body: some View {
        let c = pct > 80 ? Palette.red : (pct > 50 ? Palette.amber : Palette.coral)
        ZStack {
            Circle().stroke(Color.white.opacity(0.18), lineWidth: 2)
            Circle()
                .trim(from: 0, to: max(0.04, min(1, pct / 100)))
                .stroke(c, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .frame(width: 14, height: 14)
    }
}

struct SmoothBar: View {
    let pct: Double
    let color: Color
    var fillProgress: CGFloat = 1.0
    var height: CGFloat = 5

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.08))
                Capsule().fill(color)
                    .frame(width: max(3, g.size.width * min(1, max(0, pct / 100)) * fillProgress))
            }
        }
        .frame(height: height)
    }
}

struct SpendBar: View {
    let parts: [(Color, Double)]
    var body: some View {
        GeometryReader { g in
            let total = max(0.0001, parts.reduce(0) { $0 + $1.1 })
            let gap: CGFloat = 2
            let live = parts.filter { $1 > 0 }
            let avail = g.size.width - gap * CGFloat(max(0, live.count - 1))
            HStack(spacing: gap) {
                ForEach(Array(live.enumerated()), id: \.offset) { _, p in
                    Capsule().fill(p.0).frame(width: max(3, avail * p.1 / total))
                }
            }.frame(width: g.size.width, alignment: .leading)
        }.frame(height: 6)
    }
}

enum ScrollEdgeState { case top, middle, bottom, none }

struct TicketsListView: View {
    let spend: FilteredSpend
    let listH: CGFloat
    var fillProgress: CGFloat = 1.0
    @State private var edgeState: ScrollEdgeState = .top

    var body: some View {
        let rowsView = VStack(alignment: .leading, spacing: 3) {
            ForEach(spend.rows) { row in
                ticketRow(row)
            }
        }.frame(maxWidth: .infinity, alignment: .leading)

        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Tickets (7d)")
                    .font(.system(size: 11, weight: .semibold, design: .monospaced))
                    .foregroundStyle(Palette.textSecondary)
                Spacer()
                Text(String(format: "$%.2f", spend.totalUsd))
                    .font(.system(size: 12, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Palette.textPrimary)
            }
            if spend.rows.isEmpty {
                Text("No tickets for selected providers")
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.textMuted)
                    .frame(maxWidth: .infinity, minHeight: listH, alignment: .center)
            } else if previewMode {
                rowsView
                    .frame(height: listH, alignment: .top)
                    .clipped()
                    .mask(edgeFadeMask(spend.rows.count > 5 ? .top : .none))
            } else {
                ScrollView(.vertical, showsIndicators: true) { rowsView }.frame(height: listH)
                    .mask(edgeFadeMask(spend.rows.count > 5 ? edgeState : .none))
            }
        }
    }

    func ticketRow(_ r: SpendRow) -> some View {
        let ratio = spend.fillRatio(for: r) * Double(fillProgress)
        return ZStack(alignment: .leading) {
            GeometryReader { g in
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(Color.white.opacity(0.068))
                    .frame(width: max(g.size.width * 0.08, g.size.width * ratio))
            }
            HStack(spacing: 8) {
                ToolGlyph(agent: r.agent, size: 13)
                Text(r.text)
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(Palette.textPrimary.opacity(0.92))
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 8)
                Text(String(format: "$%.2f", r.usd))
                    .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Palette.textPrimary)
            }
            .padding(.vertical, 6)
            .padding(.horizontal, 9)
        }
        .frame(height: 27)
    }

    func edgeFadeMask(_ state: ScrollEdgeState) -> LinearGradient {
        switch state {
        case .none:
            return LinearGradient(colors: [.black, .black], startPoint: .top, endPoint: .bottom)
        case .top:
            return LinearGradient(stops: [
                .init(color: .black, location: 0.0),
                .init(color: .black, location: 0.88),
                .init(color: .clear, location: 1.0),
            ], startPoint: .top, endPoint: .bottom)
        case .middle:
            return LinearGradient(stops: [
                .init(color: .clear, location: 0.0),
                .init(color: .black, location: 0.06),
                .init(color: .black, location: 0.90),
                .init(color: .clear, location: 1.0),
            ], startPoint: .top, endPoint: .bottom)
        case .bottom:
            return LinearGradient(stops: [
                .init(color: .clear, location: 0.0),
                .init(color: .black, location: 0.10),
                .init(color: .black, location: 1.0),
            ], startPoint: .top, endPoint: .bottom)
        }
    }
}

// MARK: - Wireframe Blueprint Sweep & Swipe-to-Sync Pill

struct WireframeBlueprintOverlay: View {
    let columns: Int
    let sweep: CGFloat

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .top) {
                // Hairline blueprint wireframe matching C(3, n) column count
                HStack(spacing: 10) {
                    ForEach(0..<max(1, columns), id: \.self) { _ in
                        RoundedRectangle(cornerRadius: 15, style: .continuous)
                            .stroke(Palette.violet.opacity(0.45), style: StrokeStyle(lineWidth: 0.8, dash: [3, 3]))
                            .overlay(
                                Circle()
                                    .stroke(Palette.blue.opacity(0.42), lineWidth: 0.8)
                                    .frame(width: 68, height: 68)
                            )
                    }
                }
                .padding(.top, 46)
                .padding(.horizontal, 14)
                .padding(.bottom, 54)
                .mask(
                    Rectangle()
                        .frame(height: max(1, g.size.height * sweep))
                        .frame(maxHeight: .infinity, alignment: .top)
                )

                // 2px luminous scanline
                Rectangle()
                    .fill(LinearGradient(
                        colors: [Palette.blue, Palette.peach, Palette.violet],
                        startPoint: .leading, endPoint: .trailing
                    ))
                    .frame(height: 2)
                    .shadow(color: Palette.violet.opacity(0.85), radius: 6, y: 0)
                    .offset(y: g.size.height * sweep)
            }
            .opacity(sweep >= 0.98 ? 0 : 0.85)
        }
        .allowsHitTesting(false)
    }
}

struct SwipeToSyncPill: View {
    let onSync: () -> Void
    @State private var offsetX: CGFloat = 0
    @State private var syncing: Bool = false

    private let maxGlide: CGFloat = 106

    var body: some View {
        ZStack(alignment: .leading) {
            Capsule()
                .fill(
                    syncing
                    ? AnyShapeStyle(LinearGradient(colors: [Palette.blue.opacity(0.35), Palette.violet.opacity(0.42), Palette.peach.opacity(0.35)], startPoint: .leading, endPoint: .trailing))
                    : AnyShapeStyle(Color.white.opacity(0.06))
                )
                .overlay(Capsule().stroke(Color.white.opacity(0.14), lineWidth: 0.8))

            Text(syncing ? "syncing…" : "swipe sync")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundStyle(Palette.textMuted)
                .frame(maxWidth: .infinity, alignment: .center)
                .padding(.leading, 14)

            Circle()
                .fill(LinearGradient(colors: [Palette.textPrimary, Palette.peach], startPoint: .topLeading, endPoint: .bottomTrailing))
                .frame(width: 18, height: 18)
                .overlay(
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(Palette.bg)
                )
                .offset(x: 3 + offsetX)
        }
        .frame(width: 130, height: 24)
        .contentShape(Capsule())
        .onTapGesture { triggerSync() }
        .gesture(
            DragGesture(minimumDistance: 4)
                .onChanged { v in
                    offsetX = min(maxGlide, max(0, v.translation.width))
                }
                .onEnded { v in
                    if v.translation.width > 48 {
                        triggerSync()
                    } else {
                        withAnimation(.spring(response: 0.3, dampingFraction: 0.8)) { offsetX = 0 }
                    }
                }
        )
    }

    private func triggerSync() {
        guard !syncing else { return }
        syncing = true
        withAnimation(.spring(response: 0.36, dampingFraction: 0.8)) {
            offsetX = maxGlide
        }
        onSync()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.55) {
            withAnimation(.spring(response: 0.36, dampingFraction: 0.85)) {
                offsetX = 0
                syncing = false
            }
        }
    }
}

// MARK: - Two-Layer Island Glow (Layer 1: Breathing Sliver, Layer 2: Horizon Glow)

struct NotchBreathingSliver: View {
    let isDormant: Bool

    private let sliverGradient = LinearGradient(
        colors: [
            Color(red: 130/255, green: 170/255, blue: 255/255, opacity: 0),
            Color(red: 185/255, green: 170/255, blue: 255/255, opacity: 0.80),
            Color(red: 255/255, green: 195/255, blue: 165/255, opacity: 0.85),
            Color(red: 130/255, green: 170/255, blue: 255/255, opacity: 0),
        ],
        startPoint: .leading,
        endPoint: .trailing
    )

    var body: some View {
        TimelineView(.animation(paused: !isDormant || previewMode)) { context in
            let phase: Double = previewMode
                ? 0.5
                : (context.date.timeIntervalSinceReferenceDate / IslandGeometry.sliverPeriodSeconds)
            let st = IslandGlowMetrics.sliverState(phase: phase, isDormant: isDormant)
            Capsule()
                .fill(sliverGradient)
                .frame(width: st.width, height: IslandGeometry.sliverHeight)
                .opacity(st.opacity)
        }
        .padding(.bottom, IslandGeometry.sliverBottomInset)
        .allowsHitTesting(false)
        .animation(.easeInOut(duration: IslandGeometry.sliverFadeOutSeconds), value: isDormant)
    }
}

struct HorizonGlowView: View {
    let opacity: Double
    let scale: CGFloat

    private let glowGradient = EllipticalGradient(
        stops: [
            .init(color: Color(red: 255/255, green: 198/255, blue: 165/255, opacity: 0.48), location: 0.0),
            .init(color: Color(red: 148/255, green: 130/255, blue: 255/255, opacity: 0.38), location: 0.32),
            .init(color: Color(red: 75/255, green: 118/255, blue: 255/255, opacity: 0.16), location: 0.58),
            .init(color: Color.clear, location: 0.78),
        ],
        center: UnitPoint(x: 0.5, y: 0.2),
        startRadiusFraction: 0,
        endRadiusFraction: 1.0
    )

    var body: some View {
        Ellipse()
            .fill(glowGradient)
            .frame(width: 420, height: 120)
            .offset(y: -12)
            .blur(radius: 22)
            .scaleEffect(scale)
            .opacity(opacity)
            .allowsHitTesting(false)
            .animation(.timingCurve(0.22, 1.0, 0.36, 1.0, duration: 0.48), value: opacity)
            .animation(.timingCurve(0.22, 1.18, 0.36, 1.0, duration: 0.60), value: scale)
    }
}

// MARK: - Dynamic Island View (Persistent Hierarchy)

struct DynamicIslandView: View {
    @ObservedObject var model: Model
    @ObservedObject var machine: IslandStateMachine
    var openTop: () -> Void = {}
    @Namespace private var islandNamespace

    private var activeQuotaAgents: [Agent] {
        (model.snap?.agents ?? []).filter { hasQuota($0) && machine.activeAgents.contains($0.agent) }
    }

    private var dormantRule: TitleRule {
        TitleRule(model.snap)
    }

    private var targetSize: CGSize {
        IslandGeometry.size(
            state: machine.state,
            mode: machine.layoutMode,
            tab: machine.tab,
            activeCount: activeQuotaAgents.count,
            dormantPartCount: dormantRule.parts.count,
            notch: machine.notch
        )
    }

    var body: some View {
        let isExpanded = machine.state == .expanded
        let isDormant = machine.state == .dormant
        let isPeek = machine.state == .peek
        let innerR = IslandGeometry.innerBottomRadius(for: machine.state)

        ZStack(alignment: .top) {
            // Layer 2: Horizon glow behind notch
            HorizonGlowView(
                opacity: machine.horizonGlowOpacity,
                scale: machine.horizonGlowScale
            )

            // Rex Outer Double Glass Frame + Inner Morphing Island Shell
            rexOuterContainer(isExpanded: isExpanded) {
                ZStack(alignment: .top) {
                    // Persistent Layer 1: Dormant Bare Notch + breathing iridescent sliver
                    dormantLayer
                        .opacity(isDormant ? 1 : 0)
                        .allowsHitTesting(isDormant)

                    // Persistent Layer 2: Peek / Ambient Pill
                    peekLayer
                        .opacity(isPeek ? 1 : 0)
                        .allowsHitTesting(isPeek)

                    // Persistent Layer 3: Expanded Content (never torn down on hover leave)
                    expandedLayer
                        .opacity(isExpanded && (machine.contentRevealed || previewMode) ? 1 : 0)
                        .offset(y: (isExpanded && (machine.contentRevealed || previewMode)) ? 0 : -10)
                        .scaleEffect((isExpanded && (machine.contentRevealed || previewMode)) ? 1.0 : 0.96, anchor: .top)
                        .blur(radius: (isExpanded && (machine.contentRevealed || previewMode)) ? 0 : 10)
                        .allowsHitTesting(isExpanded)

                    // Cursor Specular Spotlight (260pt circle)
                    if isExpanded && !previewMode {
                        GeometryReader { g in
                            let cx = machine.pointerNorm.x * g.size.width
                            let cy = machine.pointerNorm.y * g.size.height
                            RadialGradient(
                                colors: [
                                    Color(red: 1.0, green: 224/255, blue: 200/255, opacity: 0.13),
                                    Color(red: 138/255, green: 168/255, blue: 1.0, opacity: 0.08),
                                    Color.clear,
                                ],
                                center: UnitPoint(x: cx / max(1, g.size.width), y: cy / max(1, g.size.height)),
                                startRadius: 4,
                                endRadius: 130
                            )
                        }
                        .allowsHitTesting(false)
                    }

                    // Wireframe Blueprint Sweep
                    if machine.showBlueprint && isExpanded && !previewMode {
                        WireframeBlueprintOverlay(columns: max(1, activeQuotaAgents.count), sweep: machine.blueprintSweep)
                    }
                }
                .frame(width: targetSize.width, height: targetSize.height, alignment: .top)
                .modifier(LiquidGlassShellModifier(bottomRadius: innerR, isDormant: isDormant, namespace: islandNamespace))
                .clipShape(BottomRoundedShape(bottomRadius: innerR))
            }
        }
        .foregroundStyle(Palette.textPrimary)
        .environment(\.colorScheme, .dark)
    }

    @ViewBuilder
    private func rexOuterContainer<Content: View>(isExpanded: Bool, @ViewBuilder content: () -> Content) -> some View {
        let outerShape = BottomRoundedShape(bottomRadius: IslandGeometry.outerBottomRadius)
        let pad = isExpanded ? IslandGeometry.outerFramePadding : EdgeInsets()

        let wrapped = content()
            .padding(pad)
            .background(
                outerShape.fill(Color.white.opacity(isExpanded ? 0.055 : 0))
            )
            .overlay(
                outerShape.stroke(Color.white.opacity(isExpanded ? 0.22 : 0), lineWidth: 1)
                    .mask(VStack { Spacer(); Rectangle().frame(height: 30) })
            )
            .overlay(
                outerShape.stroke(Color.white.opacity(isExpanded ? 0.14 : 0), lineWidth: 1)
            )
            .shadow(color: Color.black.opacity(isExpanded ? 0.62 : 0.25), radius: isExpanded ? 45 : 8, x: 0, y: isExpanded ? 17 : 3)

        if #available(macOS 26.0, *), !previewMode {
            GlassEffectContainer(spacing: 10) {
                wrapped
            }
        } else {
            wrapped
        }
    }

    // MARK: Dormant Layer (compact provider logos + 5h usage %; splits around physical notch when present)
    private var dormantLayer: some View {
        let rule = TitleRule(model.snap)
        let notch = machine.notch
        let size = IslandGeometry.dormantSize(partCount: rule.parts.count, notch: notch)
        let showErrDot = IslandStatusIndicator.showsDot(error: model.error)

        return ZStack(alignment: .bottom) {
            if !rule.parts.isEmpty {
                if notch.hasNotch {
                    let split = IslandGeometry.splitDormantParts(rule.parts)
                    let wingW = IslandGeometry.dormantWingWidth(partCount: rule.parts.count)
                    HStack(spacing: 0) {
                        // Left wing: left providers (error red dot only when model.error != nil), right-aligned beside notch
                        HStack(spacing: IslandGeometry.dormantItemSpacing) {
                            if showErrDot {
                                Circle()
                                    .fill(Palette.red)
                                    .frame(width: 5.5, height: 5.5)
                                    .shadow(color: Palette.red.opacity(0.8), radius: 3)
                            }
                            ForEach(Array(split.left.enumerated()), id: \.offset) { _, p in
                                dormantItemView(agent: p.agent, text: p.text)
                            }
                        }
                        .padding(.leading, IslandGeometry.dormantOuterPad)
                        .padding(.trailing, IslandGeometry.dormantNotchPad)
                        .frame(width: wingW, height: size.height, alignment: .trailing)

                        // Middle: empty space matching physical notch width
                        Color.clear
                            .frame(width: notch.width, height: size.height)

                        // Right wing: right providers, left-aligned beside notch
                        HStack(spacing: IslandGeometry.dormantItemSpacing) {
                            ForEach(Array(split.right.enumerated()), id: \.offset) { _, p in
                                dormantItemView(agent: p.agent, text: p.text)
                            }
                        }
                        .padding(.leading, IslandGeometry.dormantNotchPad)
                        .padding(.trailing, IslandGeometry.dormantOuterPad)
                        .frame(width: wingW, height: size.height, alignment: .leading)
                    }
                    .frame(width: size.width, height: size.height)
                } else {
                    HStack(spacing: IslandGeometry.dormantItemSpacing) {
                        if showErrDot {
                            Circle()
                                .fill(Palette.red)
                                .frame(width: 5.5, height: 5.5)
                                .shadow(color: Palette.red.opacity(0.8), radius: 3)
                        }
                        ForEach(Array(rule.parts.enumerated()), id: \.offset) { _, p in
                            dormantItemView(agent: p.agent, text: p.text)
                        }
                    }
                    .padding(.horizontal, 14)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                    .padding(.bottom, 3)
                }
            }

            // Layer 1: Dormant Breathing Sliver (both notched and non-notched screens)
            NotchBreathingSliver(isDormant: machine.state == .dormant)
        }
        .frame(width: size.width, height: size.height)
        .contentShape(Rectangle())
        .onTapGesture { machine.clickIsland() }
    }

    private func dormantItemView(agent: String, text: String) -> some View {
        HStack(spacing: 4) {
            ToolGlyph(agent: agent, size: 12)
            Text(text)
                .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(agentColor(agent))
                .lineLimit(1)
                .fixedSize()
        }
    }

    // MARK: Peek / Ambient Pill Layer (344 × 36 pt)
    private var peekLayer: some View {
        let maxPct = maxLoadPercent(model.snap, activeAgents: machine.activeAgents)
        let spend = model.snap.map { filteredSpend($0, activeAgents: machine.activeAgents) }
        return HStack(spacing: 8) {
            if IslandStatusIndicator.showsDot(error: model.error) {
                Circle()
                    .fill(Palette.red)
                    .frame(width: 6.5, height: 6.5)
                    .shadow(color: Palette.red.opacity(0.8), radius: 4)
            }
            Text("mata")
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(Palette.textPrimary)
            MiniLoadRing(pct: maxPct)
            Text("\(Int(maxPct.rounded()))%")
                .font(.system(size: 12, weight: .semibold).monospacedDigit())
                .foregroundStyle(Palette.textSecondary)
            Spacer()
            Text(String(format: "$%.2f", spend?.totalUsd ?? 0))
                .font(.system(size: 12.5, weight: .bold).monospacedDigit())
                .foregroundStyle(Palette.textPrimary)
        }
        .padding(.horizontal, 14)
        .frame(width: IslandGeometry.peekSize.width, height: IslandGeometry.peekSize.height)
        .contentShape(Rectangle())
        .onTapGesture { machine.clickIsland() }
    }

    // MARK: Expanded Layer
    private var expandedLayer: some View {
        let agents = activeQuotaAgents
        let spend = model.snap.map { filteredSpend($0, activeAgents: machine.activeAgents) }
            ?? FilteredSpend(rows: [], maxUsd: 0, totalUsd: 0, parts: [])
        let fillP: CGFloat = previewMode ? 1.0 : machine.arcFillProgress

        return VStack(alignment: .leading, spacing: 10) {
            // Header (no close button per Anti-Slop rules)
            HStack(spacing: 10) {
                HStack(spacing: 7) {
                    if IslandStatusIndicator.showsDot(error: model.error) {
                        Circle()
                            .fill(Palette.red)
                            .frame(width: 6.5, height: 6.5)
                            .shadow(color: Palette.red.opacity(0.8), radius: 5)
                    }
                    Text("mata")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(Palette.textPrimary)
                }

                // Mode & Tab switcher
                if machine.layoutMode == .radial {
                    HStack(spacing: 2) {
                        modeButton("Quotas", active: machine.tab == .quotas) {
                            withAnimation(IslandStateMachine.popOutSpring) { machine.tab = .quotas }
                        }
                        modeButton("Tickets", active: machine.tab == .tickets) {
                            withAnimation(IslandStateMachine.popOutSpring) { machine.tab = .tickets }
                        }
                    }
                    .padding(2)
                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.white.opacity(0.06)))
                }

                Spacer()

                // Provider C(3, n) quick toggles
                HStack(spacing: 4) {
                    ForEach((model.snap?.agents ?? []).filter(hasQuota), id: \.agent) { a in
                        let on = machine.activeAgents.contains(a.agent)
                        Button {
                            withAnimation(IslandStateMachine.popOutSpring) { machine.toggleAgent(a.agent) }
                        } label: {
                            ToolGlyph(agent: a.agent, size: 12)
                                .opacity(on ? 1.0 : 0.28)
                                .saturation(on ? 1.0 : 0.15)
                                .frame(width: 22, height: 20)
                                .background(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .fill(on ? agentColor(a.agent).opacity(0.14) : Color.white.opacity(0.03))
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .stroke(on ? agentColor(a.agent).opacity(0.38) : Color.white.opacity(0.08), lineWidth: 0.75)
                                )
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .help("Toggle \(toolTitle(a.agent))")
                    }
                }

                // Radial / Cockpit Split toggle
                HeaderIcon(
                    icon: machine.layoutMode == .radial ? "rectangle.split.2x1" : "circle.grid.2x2",
                    help: machine.layoutMode == .radial ? "Switch to Cockpit Split" : "Switch to Radial"
                ) {
                    withAnimation(IslandStateMachine.popOutSpring) {
                        machine.layoutMode = machine.layoutMode == .radial ? .split : .radial
                    }
                }

                // Pin toggle (blocks auto-retract)
                Button { machine.togglePin() } label: {
                    Image(systemName: machine.pinned ? "pin.fill" : "pin")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(machine.pinned ? Palette.peach : Palette.textSecondary)
                        .frame(width: 20, height: 20)
                }
                .buttonStyle(.plain)
                .help(machine.pinned ? "Unpin HUD" : "Pin HUD")

                // Open watchdog top window
                HeaderIcon(icon: "terminal", help: "Open watchdog top") { openTop() }
            }

            // Main Body
            if model.snap == nil {
                Text(model.error.map { "Error: \($0)" } ?? "Loading…")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.textSecondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            } else if machine.layoutMode == .split {
                cockpitSplitBody(agents: agents, spend: spend, fillP: fillP)
            } else if machine.tab == .tickets {
                RecessedGlassPane {
                    TicketsListView(spend: spend, listH: 175, fillProgress: fillP)
                }
            } else {
                radialQuotasBody(agents: agents, fillP: fillP)
            }

            // Spend Ribbon + Footer
            VStack(spacing: 6) {
                if machine.layoutMode == .radial && machine.tab == .quotas && !agents.isEmpty {
                    HStack(alignment: .firstTextBaseline) {
                        Text("7-Day Spend")
                            .font(.system(size: 11, weight: .medium, design: .monospaced))
                            .foregroundStyle(Palette.textSecondary)
                        Spacer()
                        Text(String(format: "$%.2f", spend.totalUsd))
                            .font(.system(size: 14, weight: .bold).monospacedDigit())
                            .foregroundStyle(Palette.textPrimary)
                    }
                }
                SpendBar(parts: spend.parts)
                HStack {
                    Text("Updated \(shortStamp(model.snap?.stamp))")
                        .font(.system(size: 10.5, design: .monospaced).monospacedDigit())
                        .foregroundStyle(Palette.textMuted)
                    Spacer()
                    SwipeToSyncPill {
                        machine.triggerBlueprintSweep()
                        model.refresh()
                    }
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func modeButton(_ title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: active ? .semibold : .medium))
                .foregroundStyle(active ? Palette.textPrimary : Palette.textMuted)
                .padding(.horizontal, 9)
                .padding(.vertical, 3)
                .background(
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(active ? Color.white.opacity(0.12) : Color.clear)
                )
        }
        .buttonStyle(.plain)
    }

    // MARK: Radial · Quotas Body (C(3, n): n = 3, 2, 1, 0)
    @ViewBuilder
    private func radialQuotasBody(agents: [Agent], fillP: CGFloat) -> some View {
        if agents.isEmpty {
            // n = 0 empty state (420 × 210)
            RecessedGlassPane {
                VStack(spacing: 10) {
                    Text("No active quota providers")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.textPrimary)
                    Text("Restore detected providers or refresh snapshot data.")
                        .font(.system(size: 11))
                        .foregroundStyle(Palette.textMuted)
                    Button {
                        withAnimation(IslandStateMachine.popOutSpring) {
                            machine.restoreAllAgents(model.snap)
                        }
                        model.refresh()
                    } label: {
                        Text("Restore Providers")
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(Palette.bg)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 6)
                            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Palette.peach))
                    }
                    .buttonStyle(.plain)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            }
        } else if agents.count == 1 {
            // n = 1 single hero horizontal split card (444 × 256)
            let m = GaugeMetrics(agents[0])
            RecessedGlassPane {
                HStack(spacing: 18) {
                    ConcentricQuotaGauge(metrics: m, size: 98, fillProgress: fillP)
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 7) {
                            ToolGlyph(agent: m.agent, size: 16)
                            Text(m.title)
                                .font(.system(size: 14, weight: .semibold))
                                .foregroundStyle(Palette.textPrimary)
                            Spacer()
                            if let ts = shortDataStamp(m.updatedAt) {
                                Text(ts)
                                    .font(.system(size: 10, design: .monospaced).monospacedDigit())
                                    .foregroundStyle(Palette.textMuted)
                            }
                        }
                        heroMetricRow(label: "5h", pct: m.inner5h, reset: m.innerReset, est: m.innerEstUsd, color: m.innerColor, fillP: fillP)
                        heroMetricRow(label: "7d", pct: m.outer7d, reset: m.outerReset, est: m.outerEstUsd, color: m.outerColor, fillP: fillP)
                        if let rc = m.resetCredits, rc.available_count > 0 {
                            resetCreditsLabel(rc)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            }
        } else {
            // n = 2 (506 × 312) or n = 3 (640 × 312) equal columns
            HStack(spacing: 10) {
                ForEach(agents, id: \.agent) { a in
                    let m = GaugeMetrics(a)
                    RecessedGlassPane {
                        VStack(spacing: 6) {
                            HStack(spacing: 6) {
                                ToolGlyph(agent: m.agent, size: 14)
                                Text(m.title)
                                    .font(.system(size: 12.5, weight: .semibold))
                                    .foregroundStyle(Palette.textPrimary)
                                    .lineLimit(1)
                                Spacer(minLength: 2)
                                if let ts = shortDataStamp(m.updatedAt) {
                                    Text(ts)
                                        .font(.system(size: 9, design: .monospaced).monospacedDigit())
                                        .foregroundStyle(Palette.textMuted)
                                        .lineLimit(1)
                                }
                            }
                            ConcentricQuotaGauge(metrics: m, size: 80, fillProgress: fillP)
                            VStack(spacing: 3) {
                                compactStatRow(label: "5h", pct: m.inner5h, reset: m.innerReset, color: m.innerColor)
                                compactStatRow(label: "7d", pct: m.outer7d, reset: m.outerReset, color: m.outerColor)
                                if let rc = m.resetCredits, rc.available_count > 0 {
                                    resetCreditsLabel(rc)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func heroMetricRow(label: String, pct: Double, reset: Int?, est: Double?, color: Color, fillP: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Text(label)
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(Palette.textMuted)
                Text("\(Int(pct.rounded()))%")
                    .font(.system(size: 12, weight: .bold).monospacedDigit())
                    .foregroundStyle(color)
                Text(countdown(reset))
                    .font(.system(size: 10.5, design: .monospaced).monospacedDigit())
                    .foregroundStyle(Palette.textSecondary)
                Spacer()
                Text(est.map { String(format: "≈ $%.0f", $0) } ?? "—")
                    .font(.system(size: 11, design: .monospaced).monospacedDigit())
                    .foregroundStyle(Palette.textSecondary)
            }
            SmoothBar(pct: pct, color: color, fillProgress: fillP, height: 5)
        }
    }

    private func compactStatRow(label: String, pct: Double, reset: Int?, color: Color) -> some View {
        HStack(spacing: 5) {
            Text(label)
                .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                .foregroundStyle(Palette.textMuted)
                .frame(width: 18, alignment: .leading)
            Text("\(Int(pct.rounded()))%")
                .font(.system(size: 11, weight: .bold).monospacedDigit())
                .foregroundStyle(color)
                .frame(width: 30, alignment: .trailing)
            Spacer(minLength: 2)
            Text(countdown(reset))
                .font(.system(size: 10, design: .monospaced).monospacedDigit())
                .foregroundStyle(Palette.textSecondary)
                .lineLimit(1)
        }
    }

    private func resetCreditsLabel(_ rc: ResetCredits) -> some View {
        let exp = shortDataStamp(rc.expires_at).map { " · exp \($0)" } ?? ""
        return Text("↻ \(rc.available_count) reset\(exp)")
            .font(.system(size: 9.5, weight: .medium, design: .monospaced).monospacedDigit())
            .foregroundStyle(Palette.teal)
            .lineLimit(1)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Cockpit Split Body (Left 1.28fr provider bars | Right 1fr scrollable Tickets)
    private func cockpitSplitBody(agents: [Agent], spend: FilteredSpend, fillP: CGFloat) -> some View {
        let listH: CGFloat = agents.count >= 3 ? 168 : (agents.count == 2 ? 138 : 118)
        return GeometryReader { g in
            let leftW = (g.size.width - 10) * (1.28 / 2.28)
            let rightW = g.size.width - 10 - leftW
            HStack(spacing: 10) {
                RecessedGlassPane {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(agents, id: \.agent) { a in
                            let m = GaugeMetrics(a)
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(spacing: 6) {
                                    ToolGlyph(agent: m.agent, size: 13)
                                    Text(m.title)
                                        .font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(Palette.textPrimary)
                                    if let ts = shortDataStamp(m.updatedAt) {
                                        Text(ts)
                                            .font(.system(size: 9.5, design: .monospaced).monospacedDigit())
                                            .foregroundStyle(Palette.textMuted)
                                    }
                                    Spacer()
                                    Text("5h \(Int(m.inner5h.rounded()))%")
                                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced).monospacedDigit())
                                        .foregroundStyle(m.innerColor)
                                    Text("7d \(Int(m.outer7d.rounded()))%")
                                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced).monospacedDigit())
                                        .foregroundStyle(m.outerColor)
                                }
                                HStack(spacing: 6) {
                                    SmoothBar(pct: m.inner5h, color: m.innerColor, fillProgress: fillP, height: 4)
                                    SmoothBar(pct: m.outer7d, color: m.outerColor, fillProgress: fillP, height: 4)
                                }
                                if let rc = m.resetCredits, rc.available_count > 0 {
                                    resetCreditsLabel(rc)
                                }
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }
                .frame(width: leftW)

                RecessedGlassPane {
                    TicketsListView(spend: spend, listH: listH, fillProgress: fillP)
                }
                .frame(width: rightW)
            }
        }
    }
}

/// Icon-only header button (SF Symbol, tooltip via .help).
struct HeaderIcon: View {
    let icon: String; let help: String; let action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: icon).font(.system(size: 13, weight: .medium))
                .foregroundStyle(Palette.textSecondary).frame(width: 20, height: 20).contentShape(Rectangle())
        }.buttonStyle(.plain).help(help)
    }
}

// MARK: - DropdownView (MenuBarExtra wrapper using the same Liquid Glass Island)

struct DropdownView: View {
    @ObservedObject var model: Model
    @StateObject private var machine = IslandStateMachine(initialState: .expanded)
    var openTop: () -> Void = {}

    var body: some View {
        DynamicIslandView(model: model, machine: machine, openTop: openTop)
            .padding(.bottom, 6)
            .background(Palette.bg)
    }
}

// MARK: - Native Borderless Non-Activating NSPanel + NSTrackingArea (Section 6)

@MainActor
final class IslandTrackingHostView: NSView {
    weak var machine: IslandStateMachine?
    weak var model: Model?
    private var tracking: NSTrackingArea?
    private var isPointerInsideHitRect: Bool = false

    func currentHitRect() -> NSRect {
        guard let machine else { return .zero }
        let activeCount = (model?.snap?.agents ?? [])
            .filter { hasQuota($0) && machine.activeAgents.contains($0.agent) }
            .count
        let dormantCount = TitleRule(model?.snap).parts.count
        return IslandGeometry.hitRect(
            in: bounds,
            state: machine.state,
            mode: machine.layoutMode,
            tab: machine.tab,
            activeCount: activeCount,
            dormantPartCount: dormantCount,
            notch: machine.notch
        )
    }

    func isHitPointInside(
        _ point: CGPoint,
        rect: NSRect? = nil,
        panelFrame: NSRect? = nil,
        screens: [NSRect]? = nil
    ) -> Bool {
        let hitRect = rect ?? currentHitRect()
        var allowTopOvershoot = true
        if let frame = panelFrame ?? window?.frame {
            let screenPt = CGPoint(x: frame.minX + point.x, y: frame.minY + point.y)
            let allScreens = screens ?? NSScreen.screens.map(\.frame)
            if IslandGeometry.isPointOnUpperScreen(
                screenPoint: screenPt,
                panelFrame: frame,
                screens: allScreens
            ) {
                allowTopOvershoot = false
            }
        }
        return IslandGeometry.hitContains(hitRect, point: point, allowTopOvershoot: allowTopOvershoot)
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = superview != nil ? convert(point, from: superview) : point
        guard isHitPointInside(local) else { return nil }
        if local.y >= bounds.maxY && bounds.height > 0 {
            let clampedLocal = CGPoint(x: local.x, y: max(bounds.minY, bounds.maxY - 0.5))
            let clampedPoint = superview != nil ? convert(clampedLocal, to: superview) : clampedLocal
            return super.hitTest(clampedPoint)
        }
        return super.hitTest(point)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(
            rect: currentHitRect(),
            options: [.mouseEnteredAndExited, .mouseMoved, .activeAlways],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        tracking = area
    }

    func handlePointerMove(pointInView p: CGPoint) {
        let rect = currentHitRect()
        let inside = isHitPointInside(p, rect: rect)
        if inside {
            let nx = max(0, min(1, (p.x - rect.minX) / max(1, rect.width)))
            let ny = max(0, min(1, 1.0 - ((p.y - rect.minY) / max(1, rect.height))))
            machine?.pointerNorm = CGPoint(x: nx, y: ny)
            if !isPointerInsideHitRect {
                isPointerInsideHitRect = true
                machine?.mouseEntered()
            }
        } else {
            if isPointerInsideHitRect {
                isPointerInsideHitRect = false
                machine?.mouseExited()
            }
            if machine?.state == .dormant {
                let notchH = (machine?.notch.hasNotch == true)
                    ? (machine?.notch.height ?? IslandGeometry.notchSize.height)
                    : IslandGeometry.notchSize.height
                let notchCenter = CGPoint(x: bounds.midX, y: bounds.maxY - notchH / 2)
                let dist = hypot(p.x - notchCenter.x, p.y - notchCenter.y)
                machine?.updateProximity(distance: dist)
            }
        }
    }

    override func mouseEntered(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        handlePointerMove(pointInView: p)
    }

    override func mouseExited(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        handlePointerMove(pointInView: p)
    }

    override func mouseMoved(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        handlePointerMove(pointInView: p)
    }
}

@MainActor
final class DynamicIslandPanelController {
    static let shared = DynamicIslandPanelController()
    private var panel: NSPanel?
    private var hostView: IslandTrackingHostView?
    let machine = IslandStateMachine(initialState: .dormant)
    private var globalMonitor: Any?
    private var localMonitor: Any?
    private var cancellables: Set<AnyCancellable> = []

    private func syncPointer() {
        guard let panel, let host = hostView else { return }
        let loc = NSEvent.mouseLocation
        let ptInPanel = CGPoint(x: loc.x - panel.frame.minX, y: loc.y - panel.frame.minY)
        let inside = host.isHitPointInside(ptInPanel)
        if panel.ignoresMouseEvents == inside {
            panel.ignoresMouseEvents = !inside
        }
        host.handlePointerMove(pointInView: ptInPanel)
    }

    private func updateScreenGeometry(maxW: CGFloat = 720, maxH: CGFloat = 380) {
        let screen = NSScreen.main ?? NSScreen.screens.first
        let screenFrame = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        var centerX = screenFrame.midX
        if let s = screen, let left = s.auxiliaryTopLeftArea, let right = s.auxiliaryTopRightArea {
            centerX = (left.maxX + right.minX) / 2
        }
        machine.notch = NotchMetrics.from(screen: screen)
        let rect = NSRect(x: centerX - maxW / 2, y: screenFrame.maxY - maxH, width: maxW, height: maxH)
        panel?.setFrame(rect, display: true)
        hostView?.updateTrackingAreas()
    }

    func install(model: Model) {
        guard panel == nil else { return }
        let maxW: CGFloat = 720
        let maxH: CGFloat = 380
        let screen = NSScreen.main ?? NSScreen.screens.first
        let screenFrame = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        var centerX = screenFrame.midX
        if let s = screen, let left = s.auxiliaryTopLeftArea, let right = s.auxiliaryTopRightArea {
            centerX = (left.maxX + right.minX) / 2
        }
        machine.notch = NotchMetrics.from(screen: screen)
        let rect = NSRect(x: centerX - maxW / 2, y: screenFrame.maxY - maxH, width: maxW, height: maxH)

        let p = NSPanel(
            contentRect: rect,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        p.level = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true

        let host = IslandTrackingHostView(frame: NSRect(x: 0, y: 0, width: maxW, height: maxH))
        host.machine = machine
        host.model = model
        let swiftUIView = NSHostingView(rootView:
            DynamicIslandView(model: model, machine: machine) {
                TopWindow.show(model)
            }
            .frame(width: maxW, height: maxH, alignment: .top)
        )
        swiftUIView.frame = host.bounds
        swiftUIView.autoresizingMask = [.width, .height]
        host.addSubview(swiftUIView)
        p.contentView = host
        p.orderFrontRegardless()
        panel = p
        hostView = host

        // Keep tracking rect and click-through in sync when island state, snapshot, or display changes
        NotificationCenter.default.publisher(for: NSApplication.didChangeScreenParametersNotification)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                self?.updateScreenGeometry()
                self?.syncPointer()
            }
            .store(in: &cancellables)
        machine.objectWillChange
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                self?.hostView?.updateTrackingAreas()
                self?.syncPointer()
            }
            .store(in: &cancellables)
        model.$snap
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                self?.hostView?.updateTrackingAreas()
                self?.syncPointer()
            }
            .store(in: &cancellables)

        // Hit-zone hover & click-through + proximity glow (<155pt, glow only)
        globalMonitor = NSEvent.addGlobalMonitorForEvents(matching: .mouseMoved) { [weak self] _ in
            Task { @MainActor in self?.syncPointer() }
        }
        localMonitor = NSEvent.addLocalMonitorForEvents(matching: .mouseMoved) { [weak self] event in
            Task { @MainActor in self?.syncPointer() }
            return event
        }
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
                    if let ts = shortDataStamp(w.snapshot_at ?? agent.quota_updated_at) {
                        HStack { Text("As of").foregroundStyle(.secondary); Spacer()
                            Text(ts).foregroundStyle(Palette.textSecondary) }
                    }
                    if let rc = agent.reset_credits, rc.available_count > 0 {
                        let exp = shortDataStamp(rc.expires_at).map { " (\($0))" } ?? ""
                        HStack { Text("Free reset").foregroundStyle(.secondary); Spacer()
                            Text("\(rc.available_count)\(exp)").foregroundStyle(Palette.teal).fontWeight(.semibold) }
                    }
                    Sparkline(points: w.history ?? [], color: c).frame(height: 28)
                }.font(.system(size: 12).monospacedDigit())
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 15, style: .continuous).fill(Color.white.opacity(0.045)))
        .overlay(RoundedRectangle(cornerRadius: 15, style: .continuous).stroke(c.opacity(0.32)))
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
        .background(RoundedRectangle(cornerRadius: 15, style: .continuous).fill(Color.white.opacity(0.04)))
        .overlay(RoundedRectangle(cornerRadius: 15, style: .continuous).stroke(Palette.line))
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
                .background(RoundedRectangle(cornerRadius: 8).fill(Color.white.opacity(0.05)))
                .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(0.14)))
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
        .foregroundStyle(Palette.textPrimary)
        .environment(\.colorScheme, .dark)
    }

    var header: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    Circle().fill(Palette.emerald).frame(width: 6.5, height: 6.5)
                        .shadow(color: Palette.emerald.opacity(0.8), radius: 4)
                    Text("mata · watchdog top").font(.system(size: 15, weight: .bold))
                }
                Text(model.snap?.stamp ?? "-").font(.system(size: 12).monospacedDigit())
                    .foregroundStyle(Palette.textSecondary)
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
            Text(String(format: "Total $%.2f", total))
                .font(.system(size: 13, weight: .semibold).monospacedDigit())
                .foregroundStyle(Palette.emerald)
        } content: {
            VStack(spacing: 9) {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, r in
                    let prov = r.provider ?? (r.agent == "cc" ? "anthropic" : "openai")
                    HStack(spacing: 10) {
                        ToolGlyph(agent: prov, size: 16)
                        Text(r.model).font(.system(size: 13)).frame(width: 230, alignment: .leading)
                        Text(prov == "anthropic" ? "[Claude-Code] Anthropic" : prov == "openai"
                             ? "[Codex] OpenAI" : prov == "google" ? "[Antigravity] Google" : providerName(prov))
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(providerColor(prov))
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
            Text("\(n) tickets").font(.system(size: 12)).foregroundStyle(Palette.textSecondary)
        } content: {
            VStack(spacing: 8) {
                HStack(spacing: 0) {
                    ForEach(0..<cols.count, id: \.self) { i in
                        cell(i, Text(cols[i].0).font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(Palette.textSecondary))
                    }
                }
                ForEach(Array(ts.enumerated()), id: \.offset) { _, t in
                    HStack(spacing: 0) {
                        cell(0, Text(t.ticket))
                        cell(1, Text(agentShort(t.agent))
                            .foregroundStyle(t.provider.lowercased() == "strata" ? Palette.strata : agentColor(t.agent)))
                        cell(2, Text(providerName(t.provider)).foregroundStyle(
                            t.provider.lowercased() == "strata" ? Palette.strata : Palette.textPrimary))
                        cell(3, Text(t.model).lineLimit(1))
                        cell(4, Text(t.effort.uppercased()).foregroundStyle(effortColor(t.effort)))
                        cell(5, Text(weekPct(t.week_pct)))
                        cell(6, Text(tokens(t.tokens)))
                        cell(7, Text(usd(t.usd)))
                    }.font(.system(size: 12.5, design: .monospaced))
                }
            }
        }
    }
}

// MARK: - Window + App Wiring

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
        Task { @MainActor in
            DynamicIslandPanelController.shared.install(model: SharedModel.model)
            if CommandLine.arguments.contains("--window") {
                TopWindow.show(SharedModel.model)
            }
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

// MARK: - Headless Self-Test (--self-test <suite> --fixture <json>)

@MainActor
func runSelfTest(suite: String, fixture: String?) -> Int32 {
    func loadSnap() -> Snapshot? {
        guard let fixture else { return nil }
        return try? JSONDecoder().decode(Snapshot.self, from: Data(contentsOf: URL(fileURLWithPath: fixture)))
    }
    func printJSON(_ obj: Any) -> Int32 {
        guard let data = try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys]),
              let str = String(data: data, encoding: .utf8) else { return 1 }
        print(str)
        return 0
    }
    func sz(_ s: CGSize) -> [Int] { [Int(s.width), Int(s.height)] }

    switch suite {
    case "geometry":
        let out: [String: Any] = [
            "dormant": sz(IslandGeometry.size(state: .dormant, mode: .radial, tab: .quotas, activeCount: 3)),
            "peek": sz(IslandGeometry.size(state: .peek, mode: .radial, tab: .quotas, activeCount: 3)),
            "radial_quotas_3": sz(IslandGeometry.size(state: .expanded, mode: .radial, tab: .quotas, activeCount: 3)),
            "radial_quotas_2": sz(IslandGeometry.size(state: .expanded, mode: .radial, tab: .quotas, activeCount: 2)),
            "radial_quotas_1": sz(IslandGeometry.size(state: .expanded, mode: .radial, tab: .quotas, activeCount: 1)),
            "radial_quotas_0": sz(IslandGeometry.size(state: .expanded, mode: .radial, tab: .quotas, activeCount: 0)),
            "radial_tickets": sz(IslandGeometry.size(state: .expanded, mode: .radial, tab: .tickets, activeCount: 3)),
            "split_3": sz(IslandGeometry.size(state: .expanded, mode: .split, tab: .quotas, activeCount: 3)),
            "split_2": sz(IslandGeometry.size(state: .expanded, mode: .split, tab: .quotas, activeCount: 2)),
            "split_1": sz(IslandGeometry.size(state: .expanded, mode: .split, tab: .quotas, activeCount: 1)),
        ]
        return printJSON(out)

    case "gauges":
        guard let snap = loadSnap() else { return 1 }
        var out: [String: Any] = [:]
        for a in snap.agents where hasQuota(a) {
            let m = GaugeMetrics(a)
            out[a.agent] = [
                "outer_7d": m.outer7d,
                "inner_5h": m.inner5h,
                "outer_hex": m.outerHex,
                "inner_hex": m.innerHex,
            ]
        }
        return printJSON(out)

    case "tickets":
        guard let snap = loadSnap() else { return 1 }
        let all = filteredSpend(snap, activeAgents: ["cc", "cx", "gm"])
        let ccOnly = filteredSpend(snap, activeAgents: ["cc"])
        let fills = all.rows.map { all.fillRatio(for: $0) }
        let out: [String: Any] = [
            "all_count": all.rows.count,
            "all_total": all.totalUsd,
            "top_fill": fills.first ?? 0,
            "min_fill": fills.min() ?? 0,
            "cc_only_count": ccOnly.rows.count,
            "cc_only_total": ccOnly.totalUsd,
            "cc_only_agents": ccOnly.rows.map(\.agent),
        ]
        return printJSON(out)

    case "state_machine":
        let sm = IslandStateMachine()
        let initial = sm.state.rawValue
        sm.updateProximity(distance: 100)
        let prox = sm.proximityGlow

        sm.hoverMode = .hoverAuto
        sm.mouseEntered()
        let afterEnterAuto = sm.state.rawValue

        sm.retractNow()
        sm.hoverMode = .hoverPeek
        sm.mouseEntered()
        let afterEnterPeek = sm.state.rawValue
        sm.clickIsland()
        let afterPeekClick = sm.state.rawValue

        // Test 240ms grace timer
        sm.mouseExited()
        RunLoop.main.run(until: Date().addingTimeInterval(0.08))
        let duringGrace = sm.state.rawValue
        RunLoop.main.run(until: Date().addingTimeInterval(0.25))
        let afterGrace = sm.state.rawValue

        // Test cancelling grace timer on re-enter
        sm.expand()
        sm.mouseExited()
        RunLoop.main.run(until: Date().addingTimeInterval(0.08))
        sm.mouseEntered()
        RunLoop.main.run(until: Date().addingTimeInterval(0.25))
        let afterCancelled = sm.state.rawValue

        // Test pinned blocks retract
        sm.pinned = true
        sm.mouseExited()
        RunLoop.main.run(until: Date().addingTimeInterval(0.30))
        let pinnedAfterExit = sm.state.rawValue

        let out: [String: Any] = [
            "initial": initial,
            "proximity_glow": prox,
            "after_enter_auto": afterEnterAuto,
            "after_enter_peek": afterEnterPeek,
            "after_peek_click": afterPeekClick,
            "grace_ms": IslandStateMachine.graceDurationMs,
            "during_grace": duringGrace,
            "after_grace": afterGrace,
            "after_cancelled_grace": afterCancelled,
            "pinned_after_exit": pinnedAfterExit,
        ]
        return printJSON(out)

    case "logos":
        let keys = ["cc", "anthropic", "cx", "openai", "gm", "google", "strata"]
        var out: [String: Bool] = [:]
        for k in keys {
            out[k] = toolLogo(k) != nil
        }
        return printJSON(out)

    case "island_hover":
        guard let snap = loadSnap() else { return 1 }
        let model = Model(fixed: snap)
        let sm = IslandStateMachine(initialState: .dormant)
        let host = IslandTrackingHostView(frame: NSRect(x: 0, y: 0, width: 720, height: 380))
        host.machine = sm
        host.model = model
        let child = NSView(frame: host.bounds)
        host.addSubview(child)
        host.updateTrackingAreas()

        let initialState = sm.state.rawValue
        let dormRect = host.currentHitRect()
        let outsideBelow = CGPoint(x: dormRect.midX, y: dormRect.minY - 100)
        let outsideLeft = CGPoint(x: dormRect.minX - 100, y: dormRect.midY)
        let insideDorm = CGPoint(x: dormRect.midX, y: dormRect.midY)

        // S1: outside bar by 100pt does NOT expand (even when proximityGlow activates)
        host.handlePointerMove(pointInView: outsideBelow)
        let stateOutsideBelow = sm.state.rawValue
        let proxOutsideBelow = sm.proximityGlow
        host.handlePointerMove(pointInView: outsideLeft)
        let stateOutsideLeft = sm.state.rawValue

        // S3 (dormant): transparent area hitTest is nil; bar interior hitTest is non-nil
        let hitOutDormBelowNil = host.hitTest(outsideBelow) == nil
        let hitOutDormLeftNil = host.hitTest(outsideLeft) == nil
        let hitInDormNonNil = host.hitTest(insideDorm) != nil

        // S2: moving inside bar expands; hitRect grows to expanded size
        host.handlePointerMove(pointInView: insideDorm)
        let stateInsideBar = sm.state.rawValue
        let expRect = host.currentHitRect()

        // S3 (expanded): transparent corner hitTest is nil; expanded interior hitTest is non-nil
        let outsideExpanded = CGPoint(x: 10, y: 10)
        let insideExpanded = CGPoint(x: expRect.midX, y: expRect.midY)
        let hitOutExpNil = host.hitTest(outsideExpanded) == nil
        let hitInExpNonNil = host.hitTest(insideExpanded) != nil

        // S2: leaving expanded hitRect triggers 240ms grace timer before retracting
        host.handlePointerMove(pointInView: outsideExpanded)
        RunLoop.main.run(until: Date().addingTimeInterval(0.08))
        let stateDuringGrace = sm.state.rawValue
        RunLoop.main.run(until: Date().addingTimeInterval(0.26))
        let stateAfterGrace = sm.state.rawValue

        // S4: dormant compact parts match TitleRule(snap)
        let parts = TitleRule(snap).parts.map { ["agent": $0.agent, "text": $0.text] }

        // AGENTS-570 S01: expanded state stays expanded at bounds.maxY, maxY+1, maxY-0.5 without re-entering/exiting
        func makeHost(state: IslandState = .dormant) -> (IslandStateMachine, IslandTrackingHostView) {
            let m = IslandStateMachine(initialState: state)
            let h = IslandTrackingHostView(frame: NSRect(x: 0, y: 0, width: 720, height: 380))
            h.machine = m
            h.model = model
            h.addSubview(NSView(frame: h.bounds))
            h.updateTrackingAreas()
            return (m, h)
        }

        let maxY = host.bounds.maxY
        let (smS01, hostS01) = makeHost()
        let dormS01 = hostS01.currentHitRect()
        hostS01.handlePointerMove(pointInView: CGPoint(x: dormS01.midX, y: dormS01.midY))
        let expS01 = hostS01.currentHitRect()
        let s01HitBelowTop = hostS01.hitTest(CGPoint(x: expS01.midX, y: maxY - 0.5)) != nil
        let s01HitTopEdge = hostS01.hitTest(CGPoint(x: expS01.midX, y: maxY)) != nil
        let s01HitAboveTop = hostS01.hitTest(CGPoint(x: expS01.midX, y: maxY + 1)) != nil
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX, y: maxY - 0.5))
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX, y: maxY))
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX + 40, y: maxY))
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX - 40, y: maxY))
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX, y: maxY + 1))
        hostS01.handlePointerMove(pointInView: CGPoint(x: expS01.midX, y: maxY - 0.5))
        RunLoop.main.run(until: Date().addingTimeInterval(0.26))
        let s01State = smS01.state.rawValue
        let s01EnterCount = smS01.mouseEnterCount
        let s01ExitCount = smS01.mouseExitCount

        // AGENTS-570 S02: dormant state expands once when entering directly at top edge (maxY and maxY+1)
        let (smS02, hostS02) = makeHost()
        let dormS02 = hostS02.currentHitRect()
        let s02DormHitBelowTop = hostS02.hitTest(CGPoint(x: dormS02.midX, y: maxY - 0.5)) != nil
        let s02DormHitTopEdge = hostS02.hitTest(CGPoint(x: dormS02.midX, y: maxY)) != nil
        let s02DormHitAboveTop = hostS02.hitTest(CGPoint(x: dormS02.midX, y: maxY + 1)) != nil
        hostS02.handlePointerMove(pointInView: CGPoint(x: dormS02.midX, y: maxY))
        let s02StateImmediatelyAtTop = smS02.state.rawValue
        hostS02.handlePointerMove(pointInView: CGPoint(x: dormS02.midX + 10, y: maxY))
        hostS02.handlePointerMove(pointInView: CGPoint(x: dormS02.midX, y: maxY + 1))
        hostS02.handlePointerMove(pointInView: CGPoint(x: dormS02.midX, y: maxY - 0.5))
        let s02State = smS02.state.rawValue
        let s02EnterCount = smS02.mouseEnterCount
        let s02ExitCount = smS02.mouseExitCount

        let (smS02Above, hostS02Above) = makeHost()
        let dormS02Above = hostS02Above.currentHitRect()
        hostS02Above.handlePointerMove(pointInView: CGPoint(x: dormS02Above.midX, y: maxY + 1))
        let s02AboveState = smS02Above.state.rawValue
        let s02AboveEnterCount = smS02Above.mouseEnterCount
        let s02AboveExitCount = smS02Above.mouseExitCount

        // Multi-monitor: overshoot above top edge is outside when cursor is on an upper display
        let simPanelFrame = NSRect(x: 360, y: 520, width: 720, height: 380)
        let lowerScreen = NSRect(x: 0, y: 0, width: 1440, height: 900)
        let upperScreen = NSRect(x: 0, y: 900, width: 1920, height: 1080)
        let upperSingleScreenInside = hostS01.isHitPointInside(
            CGPoint(x: expS01.midX, y: maxY + 1),
            panelFrame: simPanelFrame,
            screens: [lowerScreen]
        )
        let upperMultiEdgeInside = hostS01.isHitPointInside(
            CGPoint(x: expS01.midX, y: maxY),
            panelFrame: simPanelFrame,
            screens: [lowerScreen, upperScreen]
        )
        let upperMultiAboveInside = hostS01.isHitPointInside(
            CGPoint(x: expS01.midX, y: maxY + 1),
            panelFrame: simPanelFrame,
            screens: [lowerScreen, upperScreen]
        )

        // AGENTS-570 S03: leaving from left, right, or bottom retracts after 240ms and hitTest is nil
        func testLeave(_ makeOutside: (NSRect) -> CGPoint) -> (state: String, hitNil: Bool, exitCount: Int) {
            let (m, h) = makeHost()
            let dr = h.currentHitRect()
            h.handlePointerMove(pointInView: CGPoint(x: dr.midX, y: dr.midY))
            let er = h.currentHitRect()
            let outPt = makeOutside(er)
            let hitNil = h.hitTest(outPt) == nil
            h.handlePointerMove(pointInView: outPt)
            RunLoop.main.run(until: Date().addingTimeInterval(0.26))
            return (m.state.rawValue, hitNil, m.mouseExitCount)
        }
        let s03Left = testLeave { CGPoint(x: $0.minX - 1, y: maxY) }
        let s03Right = testLeave { CGPoint(x: $0.maxX, y: maxY) }
        let s03Bottom = testLeave { CGPoint(x: $0.midX, y: $0.minY - 1) }

        func rectArr(_ r: NSRect) -> [Double] { [r.origin.x, r.origin.y, r.size.width, r.size.height] }
        let out: [String: Any] = [
            "initial_state": initialState,
            "dormant_hit_rect": rectArr(dormRect),
            "expanded_hit_rect": rectArr(expRect),
            "state_outside_below_100": stateOutsideBelow,
            "state_outside_left_100": stateOutsideLeft,
            "proximity_glow_outside_below_100": proxOutsideBelow,
            "state_inside_bar": stateInsideBar,
            "state_during_grace": stateDuringGrace,
            "state_after_grace": stateAfterGrace,
            "hit_outside_dormant_below_nil": hitOutDormBelowNil,
            "hit_outside_dormant_left_nil": hitOutDormLeftNil,
            "hit_inside_dormant_non_nil": hitInDormNonNil,
            "hit_outside_expanded_nil": hitOutExpNil,
            "hit_inside_expanded_non_nil": hitInExpNonNil,
            "dormant_parts": parts,
            "s01_state_after_top_edge": s01State,
            "s01_enter_count": s01EnterCount,
            "s01_exit_count": s01ExitCount,
            "s01_hit_below_top_non_nil": s01HitBelowTop,
            "s01_hit_top_edge_non_nil": s01HitTopEdge,
            "s01_hit_above_top_non_nil": s01HitAboveTop,
            "s02_state_immediately_at_top": s02StateImmediatelyAtTop,
            "s02_state_enter_top_edge": s02State,
            "s02_enter_count": s02EnterCount,
            "s02_exit_count": s02ExitCount,
            "s02_dormant_hit_below_top_non_nil": s02DormHitBelowTop,
            "s02_dormant_hit_top_edge_non_nil": s02DormHitTopEdge,
            "s02_dormant_hit_above_top_non_nil": s02DormHitAboveTop,
            "s02_above_state": s02AboveState,
            "s02_above_enter_count": s02AboveEnterCount,
            "s02_above_exit_count": s02AboveExitCount,
            "upper_single_screen_inside": upperSingleScreenInside,
            "upper_multi_edge_inside": upperMultiEdgeInside,
            "upper_multi_above_inside": upperMultiAboveInside,
            "s03_leave_left_state": s03Left.state,
            "s03_leave_left_hit_nil": s03Left.hitNil,
            "s03_leave_left_exit_count": s03Left.exitCount,
            "s03_leave_right_state": s03Right.state,
            "s03_leave_right_hit_nil": s03Right.hitNil,
            "s03_leave_right_exit_count": s03Right.exitCount,
            "s03_leave_bottom_state": s03Bottom.state,
            "s03_leave_bottom_hit_nil": s03Bottom.hitNil,
            "s03_leave_bottom_exit_count": s03Bottom.exitCount,
        ]
        return printJSON(out)

    case "notch_dormant":
        guard let snap = loadSnap() else { return 1 }
        let model = Model(fixed: snap)
        let notch = NotchMetrics(width: 208, height: 37.5)
        let sm = IslandStateMachine(initialState: .dormant, notch: notch)
        let host = IslandTrackingHostView(frame: NSRect(x: 0, y: 0, width: 720, height: 380))
        host.machine = sm
        host.model = model
        let child = NSView(frame: host.bounds)
        host.addSubview(child)
        host.updateTrackingAreas()

        let parts = TitleRule(snap).parts
        let split = IslandGeometry.splitDormantParts(parts)
        let layout = IslandGeometry.dormantItemFrames(in: host.bounds, parts: parts, notch: notch)

        let notchCenter = CGPoint(x: layout.notchRect.midX, y: layout.notchRect.midY)
        let leftWingPt = CGPoint(x: layout.barRect.minX + 20, y: layout.barRect.midY)
        let rightWingPt = CGPoint(x: layout.barRect.maxX - 20, y: layout.barRect.midY)
        let outsideBelow = CGPoint(x: layout.barRect.midX, y: layout.barRect.minY - 100)

        func rectArr(_ r: NSRect) -> [Double] { [r.origin.x, r.origin.y, r.size.width, r.size.height] }
        let out: [String: Any] = [
            "bar_rect": rectArr(layout.barRect),
            "notch_rect": rectArr(layout.notchRect),
            "left_items": split.left.map { ["agent": $0.agent, "text": $0.text] },
            "right_items": split.right.map { ["agent": $0.agent, "text": $0.text] },
            "item_frames": layout.items.map { ["agent": $0.agent, "text": $0.text, "rect": rectArr($0.rect)] },
            "hit_notch_center_non_nil": host.hitTest(notchCenter) != nil,
            "hit_left_wing_non_nil": host.hitTest(leftWingPt) != nil,
            "hit_right_wing_non_nil": host.hitTest(rightWingPt) != nil,
            "hit_outside_below_100_nil": host.hitTest(outsideBelow) == nil,
        ]
        return printJSON(out)

    case "island_glow":
        guard let snap = loadSnap() else { return 1 }
        let model = Model(fixed: snap)
        let notch = NotchMetrics(width: 208, height: 37.5)
        let sm = IslandStateMachine(initialState: .dormant, notch: notch)
        let host = IslandTrackingHostView(frame: NSRect(x: 0, y: 0, width: 720, height: 380))
        host.machine = sm
        host.model = model
        let child = NSView(frame: host.bounds)
        host.addSubview(child)
        host.updateTrackingAreas()

        let notchCenter = CGPoint(x: host.bounds.midX, y: host.bounds.maxY - notch.height / 2)
        let pt200 = CGPoint(x: notchCenter.x, y: notchCenter.y - 200)
        let pt100 = CGPoint(x: notchCenter.x, y: notchCenter.y - 100)
        let pt30Outside = CGPoint(x: notchCenter.x, y: notchCenter.y - 30)
        let pt30Inside = CGPoint(x: notchCenter.x + 30, y: notchCenter.y)

        // 200pt -> Dormant
        host.handlePointerMove(pointInView: pt200)
        let d200: [String: Any] = [
            "state": sm.state.rawValue,
            "glow_opacity": sm.horizonGlowOpacity,
            "glow_scale": Double(sm.horizonGlowScale),
            "sliver_active": sm.state == .dormant,
            "hit_test_nil": host.hitTest(pt200) == nil,
        ]

        // 100pt -> Proximity (stays dormant, glow 0.38, scale 0.70)
        host.handlePointerMove(pointInView: pt100)
        let d100: [String: Any] = [
            "state": sm.state.rawValue,
            "glow_opacity": sm.horizonGlowOpacity,
            "glow_scale": Double(sm.horizonGlowScale),
            "sliver_active": sm.state == .dormant,
            "hit_test_nil": host.hitTest(pt100) == nil,
        ]

        // 30pt directly below notch (still outside 37.5pt hitRect) -> stays dormant + proximity glow
        host.handlePointerMove(pointInView: pt30Outside)
        let d30Outside: [String: Any] = [
            "state": sm.state.rawValue,
            "glow_opacity": sm.horizonGlowOpacity,
            "glow_scale": Double(sm.horizonGlowScale),
            "hit_test_nil": host.hitTest(pt30Outside) == nil,
        ]

        // 30pt inside hitRect in hoverPeek mode -> Peek (glow 0.55, scale 0.95)
        sm.hoverMode = .hoverPeek
        host.handlePointerMove(pointInView: pt30Inside)
        let d30Peek: [String: Any] = [
            "state": sm.state.rawValue,
            "glow_opacity": sm.horizonGlowOpacity,
            "glow_scale": Double(sm.horizonGlowScale),
            "sliver_active": sm.state == .dormant,
        ]

        // Reset to dormant and test 30pt inside hitRect in hoverAuto mode -> Expanded (glow 0.92, scale 1.48)
        host.handlePointerMove(pointInView: pt200)
        sm.retractNow()
        sm.hoverMode = .hoverAuto
        host.handlePointerMove(pointInView: pt30Inside)
        let d30Expanded: [String: Any] = [
            "state": sm.state.rawValue,
            "glow_opacity": sm.horizonGlowOpacity,
            "glow_scale": Double(sm.horizonGlowScale),
            "sliver_active": sm.state == .dormant,
        ]

        // Sliver geometry & breathing params on notched screen (208 x 37.5)
        let layout = IslandGeometry.dormantItemFrames(in: host.bounds, parts: TitleRule(snap).parts, notch: notch)
        let minSt = IslandGlowMetrics.sliverState(phase: 0.0, isDormant: true)
        let maxSt = IslandGlowMetrics.sliverState(phase: 0.5, isDormant: true)
        let nonDormSt = IslandGlowMetrics.sliverState(phase: 0.5, isDormant: false)
        let sliverMinRect = IslandGeometry.sliverFrame(in: host.bounds, width: minSt.width, notch: notch)
        let sliverMaxRect = IslandGeometry.sliverFrame(in: host.bounds, width: maxSt.width, notch: notch)

        func rectArr(_ r: NSRect) -> [Double] { [r.origin.x, r.origin.y, r.size.width, r.size.height] }
        let out: [String: Any] = [
            "dist_200": d200,
            "dist_100": d100,
            "dist_30_outside": d30Outside,
            "dist_30_peek": d30Peek,
            "dist_30_expanded": d30Expanded,
            "normal_shows_status_dot": IslandStatusIndicator.showsDot(error: nil),
            "normal_status_dot_hex": IslandStatusIndicator.dotHex(error: nil) as Any,
            "error_shows_status_dot": IslandStatusIndicator.showsDot(error: "boom"),
            "error_status_dot_hex": IslandStatusIndicator.dotHex(error: "boom") as Any,
            "notch_rect": rectArr(layout.notchRect),
            "sliver_notch_min_rect": rectArr(sliverMinRect),
            "sliver_notch_max_rect": rectArr(sliverMaxRect),
            "sliver_period_s": IslandGeometry.sliverPeriodSeconds,
            "sliver_min_opacity": minSt.opacity,
            "sliver_max_opacity": maxSt.opacity,
            "sliver_non_dormant_opacity": nonDormSt.opacity,
            "sliver_fade_out_s": IslandGeometry.sliverFadeOutSeconds,
        ]
        return printJSON(out)

    case "codex_quota":
        guard let snap = loadSnap(),
              let cx = snap.agents.first(where: { $0.agent == "cx" }) else { return 1 }
        let m = GaugeMetrics(cx)
        let out: [String: Any] = [
            "cx_updated_at": m.updatedAt as Any,
            "cx_reset_credits_count": m.resetCredits?.available_count as Any,
            "cx_reset_credits_expires_at": m.resetCredits?.expires_at as Any,
        ]
        return printJSON(out)

    default:
        return 2
    }
}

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

    func renderIsland(
        state: IslandState,
        mode: IslandLayoutMode = .radial,
        tab: IslandTab = .quotas,
        agents: Set<String> = ["cc", "cx", "gm"],
        notch: NotchMetrics = .none,
        proximity: Bool = false,
        name: String
    ) -> Bool {
        let m = IslandStateMachine(initialState: state, notch: notch)
        m.layoutMode = mode
        m.tab = tab
        m.activeAgents = agents
        if state == .dormant && proximity {
            m.updateProximity(distance: 100)
        }
        let view = DynamicIslandView(model: model, machine: m)
            .padding(.horizontal, 28)
            .padding(.bottom, 32)
            .background(Color(hex: 0x07090F))
        return save(view, name)
    }

    let title = TitleView(rule: TitleRule(snap), failed: false).padding(6)
        .background(Color(hex: 0x161925)).environment(\.colorScheme, .dark)
    let ok = save(VStack(alignment: .trailing, spacing: 8) { title; DropdownView(model: model) }
                    .padding(14).background(Color(hex: 0x07090F)), "dropdown.png")
        && save(TopWindowView(model: model).frame(width: 1280).fixedSize(horizontal: false, vertical: true),
                "window.png")
        && renderIsland(state: .dormant, name: "island-dormant.png")
        && renderIsland(state: .dormant, notch: NotchMetrics(width: 208, height: 37.5), name: "island-dormant-notch.png")
        && renderIsland(state: .dormant, proximity: true, name: "island-proximity.png")
        && renderIsland(state: .dormant, notch: NotchMetrics(width: 208, height: 37.5), proximity: true, name: "island-proximity-notch.png")
        && renderIsland(state: .peek, name: "island-peek.png")
        && renderIsland(state: .expanded, mode: .radial, tab: .quotas, agents: ["cc", "cx", "gm"], name: "island-radial-3.png")
        && renderIsland(state: .expanded, mode: .radial, tab: .quotas, agents: ["cc", "cx"], name: "island-radial-2.png")
        && renderIsland(state: .expanded, mode: .radial, tab: .quotas, agents: ["cc"], name: "island-radial-1.png")
        && renderIsland(state: .expanded, mode: .radial, tab: .quotas, agents: [], name: "island-radial-0.png")
        && renderIsland(state: .expanded, mode: .radial, tab: .tickets, agents: ["cc", "cx", "gm"], name: "island-tickets.png")
        && renderIsland(state: .expanded, mode: .split, tab: .quotas, agents: ["cc", "cx", "gm"], name: "island-split-3.png")
    return ok ? 0 : 1
}

@main
enum Main {
    static func main() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--self-test"), i + 1 < args.count {
            var fixture: String?
            if let f = args.firstIndex(of: "--fixture"), f + 1 < args.count { fixture = args[f + 1] }
            let code = MainActor.assumeIsolated { runSelfTest(suite: args[i + 1], fixture: fixture) }
            exit(code)
        }
        if let i = args.firstIndex(of: "--render-preview"), i + 1 < args.count {
            var fixture: String?
            if let f = args.firstIndex(of: "--fixture"), f + 1 < args.count { fixture = args[f + 1] }
            let code = MainActor.assumeIsolated { renderPreview(dir: args[i + 1], fixture: fixture) }
            exit(code)
        }
        WatchdogBarApp.main()
    }
}
