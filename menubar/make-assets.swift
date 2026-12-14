// Rebuild menubar/assets/*.png from the owner's logo files (originals untouched).
// Run: swiftc -O make-assets.swift -o /tmp/make-assets && /tmp/make-assets <watchdog dir> <out dir>
import AppKit
import ImageIO
import UniformTypeIdentifiers

let args = CommandLine.arguments
guard args.count >= 3 else { print("usage: make-assets <srcDir> <outDir>"); exit(2) }
let src = args[1], out = args[2]
let OUT = 256

struct Img { var w: Int; var h: Int; var px: [UInt8] } // RGBA, non-premultiplied

func load(_ path: String) -> Img? {
    guard let s = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
          let cg = CGImageSourceCreateImageAtIndex(s, 0, nil) else { return nil }
    let w = cg.width, h = cg.height
    var px = [UInt8](repeating: 0, count: w * h * 4)
    let ctx = CGContext(data: &px, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
    return Img(w: w, h: h, px: px)
}

func save(_ img: Img, _ path: String) {
    var px = img.px
    // to premultiplied for CGContext
    for i in stride(from: 0, to: px.count, by: 4) {
        let a = Int(px[i + 3]); for k in 0..<3 { px[i + k] = UInt8((Int(px[i + k]) * a + 127) / 255) }
    }
    let ctx = CGContext(data: &px, width: img.w, height: img.h, bitsPerComponent: 8, bytesPerRow: img.w * 4,
        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let cg = ctx.makeImage()!
    let d = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(d, cg, nil); CGImageDestinationFinalize(d)
}

/// Crop to alpha>8 bounding box, pad to square, scale to OUT x OUT (high-quality), premult-safe.
func trimSquare(_ im: Img) -> Img {
    var x0 = im.w, y0 = im.h, x1 = -1, y1 = -1
    for y in 0..<im.h { for x in 0..<im.w where im.px[(y * im.w + x) * 4 + 3] > 8 {
        x0 = min(x0, x); x1 = max(x1, x); y0 = min(y0, y); y1 = max(y1, y) } }
    let cw = x1 - x0 + 1, ch = y1 - y0 + 1, side = max(cw, ch)
    var sq = Img(w: side, h: side, px: [UInt8](repeating: 0, count: side * side * 4))
    let ox = (side - cw) / 2, oy = (side - ch) / 2
    for y in 0..<ch { for x in 0..<cw { for k in 0..<4 {
        sq.px[((y + oy) * side + x + ox) * 4 + k] = im.px[((y + y0) * im.w + x + x0) * 4 + k] } } }
    // resample via CoreGraphics (premultiplied)
    var p = sq.px
    for i in stride(from: 0, to: p.count, by: 4) { let a = Int(p[i+3]); for k in 0..<3 { p[i+k] = UInt8((Int(p[i+k]) * a + 127) / 255) } }
    let sctx = CGContext(data: &p, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side * 4,
        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let scg = sctx.makeImage()!
    var o = [UInt8](repeating: 0, count: OUT * OUT * 4)
    let octx = CGContext(data: &o, width: OUT, height: OUT, bitsPerComponent: 8, bytesPerRow: OUT * 4,
        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    octx.interpolationQuality = .high
    octx.draw(scg, in: CGRect(x: 0, y: 0, width: OUT, height: OUT))
    for i in stride(from: 0, to: o.count, by: 4) { let a = Int(o[i+3]); if a > 0 { for k in 0..<3 { o[i+k] = UInt8(min(255, (Int(o[i+k]) * 255 + a / 2) / a)) } } }
    return Img(w: OUT, h: OUT, px: o)
}

// ---- Anthropic: keep only the dark "A\" mark. The tile and the white canvas become fully transparent;
// the mark is recoloured to the tile's own colour (median of the tile area). Alpha comes from how dark each
// pixel is relative to the tile colour, so the anti-aliased edge stays soft and the counter of the "A" is 0.
func anthropic(_ im: Img) -> (Img, (UInt8, UInt8, UInt8)) {
    var im = im; let w = im.w, h = im.h
    func isWhite(_ i: Int) -> Bool { im.px[i*4] >= 235 && im.px[i*4+1] >= 235 && im.px[i*4+2] >= 235 }
    func lum(_ i: Int) -> Double { 0.299 * Double(im.px[i*4]) + 0.587 * Double(im.px[i*4+1]) + 0.114 * Double(im.px[i*4+2]) }
    // tile region = everything not reachable from the border through white (the canvas)
    var outside = [Bool](repeating: false, count: w * h)
    var stack: [Int] = []
    for x in 0..<w { stack.append(x); stack.append((h-1)*w + x) }
    for y in 0..<h { stack.append(y*w); stack.append(y*w + w - 1) }
    while let i = stack.popLast() {
        if outside[i] || !isWhite(i) { continue }
        outside[i] = true
        let x = i % w, y = i / w
        if x > 0 { stack.append(i-1) }; if x < w-1 { stack.append(i+1) }
        if y > 0 { stack.append(i-w) }; if y < h-1 { stack.append(i+w) }
    }
    // tile colour = per-channel median of the tile pixels (inside the tile, not the dark mark)
    // mark colour  = per-channel median of the dark pixels inside the tile (used only as the alpha-1 reference)
    func median(_ v: inout [UInt8]) -> UInt8 { v.sort(); return v[v.count / 2] }
    var tr: [UInt8] = [], tg: [UInt8] = [], tb: [UInt8] = []
    var dr: [UInt8] = [], dg: [UInt8] = [], db: [UInt8] = []
    for i in 0..<(w*h) where !outside[i] {
        let L = lum(i)
        if L > 100 { tr.append(im.px[i*4]); tg.append(im.px[i*4+1]); tb.append(im.px[i*4+2]) }
        else { dr.append(im.px[i*4]); dg.append(im.px[i*4+1]); db.append(im.px[i*4+2]) }
    }
    let T = (median(&tr), median(&tg), median(&tb))
    let D = (median(&dr), median(&dg), median(&db))
    let Lt = 0.299 * Double(T.0) + 0.587 * Double(T.1) + 0.114 * Double(T.2)
    let Ld = 0.299 * Double(D.0) + 0.587 * Double(D.1) + 0.114 * Double(D.2)
    // the tile's edge ring (JPEG ringing against the white canvas) is not part of the mark: keep 8px inside
    var ring = [Bool](repeating: false, count: w * h)
    for i in 0..<(w*h) where outside[i] {
        let x = i % w, y = i / w
        for dy in -8...8 { for dx in -8...8 {
            let xx = x+dx, yy = y+dy
            if xx >= 0 && xx < w && yy >= 0 && yy < h { ring[yy*w+xx] = true } } }
    }
    for i in 0..<(w*h) {
        // darkness relative to the tile: 0 = tile or white, 1 = dark mark. The 12-level margin keeps the
        // JPEG noise on the flat tile (a few levels darker than its median) at alpha 0.
        let m = 12.0
        var a = max(0, min(1, (Lt - m - lum(i)) / (Lt - m - Ld)))
        if ring[i] { a = 0 }
        im.px[i*4] = T.0; im.px[i*4+1] = T.1; im.px[i*4+2] = T.2   // recolour everything to the tile colour
        im.px[i*4+3] = UInt8((a * 255).rounded())
    }
    print(String(format: "claude tile colour #%02X%02X%02X, mark colour #%02X%02X%02X", T.0, T.1, T.2, D.0, D.1, D.2))
    return (im, T)
}

// ---- Antigravity: flood-fill the white outside from the border; only the outer 3px edge is matte-unmixed, interior alpha 255.
func matte(_ im: Img) -> Img {
    var im = im; let w = im.w, h = im.h
    func isWhite(_ i: Int) -> Bool { im.px[i*4] >= 240 && im.px[i*4+1] >= 240 && im.px[i*4+2] >= 240 }
    var outside = [Bool](repeating: false, count: w * h)
    var stack: [Int] = []
    for x in 0..<w { stack.append(x); stack.append((h-1)*w + x) }
    for y in 0..<h { stack.append(y*w); stack.append(y*w + w - 1) }
    while let i = stack.popLast() {
        if outside[i] || !isWhite(i) { continue }
        outside[i] = true
        let x = i % w, y = i / w
        if x > 0 { stack.append(i-1) }; if x < w-1 { stack.append(i+1) }
        if y > 0 { stack.append(i-w) }; if y < h-1 { stack.append(i+w) }
    }
    let src = im
    for y in 0..<h { for x in 0..<w {
        let i = y*w + x
        if outside[i] { im.px[i*4+3] = 0; continue }
        var near = false
        outer: for dy in -3...3 { for dx in -3...3 {
            let xx = x+dx, yy = y+dy
            if xx >= 0 && xx < w && yy >= 0 && yy < h && outside[yy*w+xx] { near = true; break outer } } }
        im.px[i*4+3] = 255
        if near {
            let r = Double(src.px[i*4]), g = Double(src.px[i*4+1]), b = Double(src.px[i*4+2])
            let a = max(0.05, min(1, max(255-r, 255-g, 255-b) / 255))
            for (k, c) in [r, g, b].enumerated() { im.px[i*4+k] = UInt8(max(0, min(255, (c - 255 * (1 - a)) / a))) }
            im.px[i*4+3] = UInt8(a * 255)
        }
    } }
    return im
}

let fm = FileManager.default
try? fm.createDirectory(atPath: out, withIntermediateDirectories: true)
if let a = load("\(src)/Anthropic.jpeg") {
    // the resample blends premultiplied pixels, so set every visible pixel back to the exact tile colour
    let (m, t) = anthropic(a)
    var c = trimSquare(m)
    for i in stride(from: 0, to: c.px.count, by: 4) where c.px[i+3] > 0 { c.px[i] = t.0; c.px[i+1] = t.1; c.px[i+2] = t.2 }
    save(c, "\(out)/claude.png"); print("claude.png")
} else { print("missing Anthropic.jpeg") }
if let a = load("\(src)/Antigravity.jpeg") { save(trimSquare(matte(a)), "\(out)/antigravity.png"); print("antigravity.png") } else { print("missing Antigravity.jpeg") }

// ---- OpenAI: tint the svg path #3FB8AF, render 3x (72px) and 2x PNGs.
if var svg = try? String(contentsOfFile: "\(src)/openai.svg", encoding: .utf8) {
    svg = svg.replacingOccurrences(of: "<path ", with: "<path fill=\"#3FB8AF\" ")
    let tmp = NSTemporaryDirectory() + "openai-tinted.svg"
    try? svg.write(toFile: tmp, atomically: true, encoding: .utf8)
    if let im = NSImage(contentsOfFile: tmp), im.isValid {
        for (name, px) in [("openai.png", 144)] {
            guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { continue }
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            im.draw(in: NSRect(x: 0, y: 0, width: px, height: px))
            NSGraphicsContext.restoreGraphicsState()
            try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(out)/\(name)"))
        }
        print("openai.png")
    } else { print("could not render openai.svg") }
} else { print("missing openai.svg") }
