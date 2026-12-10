import AppKit

// Native-resolution representations keep the three collaboration nodes legible in the Dock.
let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                      bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                      colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let t = NSAffineTransform()
        t.scale(by: CGFloat(pixels) / 128)
        t.concat()
        NSColor(srgbRed: 0.09, green: 0.19, blue: 0.18, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 8, y: 8, width: 112, height: 112), xRadius: 26, yRadius: 26).fill()
        let arc = NSBezierPath()
        arc.appendArc(withCenter: NSPoint(x: 63, y: 64), radius: 30, startAngle: 46, endAngle: 314)
        arc.lineWidth = 10
        arc.lineCapStyle = .round
        NSColor(srgbRed: 0.83, green: 0.96, blue: 0.85, alpha: 1).setStroke()
        arc.stroke()
        NSColor(srgbRed: 0.98, green: 0.68, blue: 0.37, alpha: 1).setFill()
        for x in [58, 74, 90] {
            NSBezierPath(ovalIn: NSRect(x: x, y: 59, width: 10, height: 10)).fill()
        }
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        try bitmap.representation(using: .png, properties: [:])!.write(to:
            directory.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
    }
}
