import CoreGraphics
import Foundation
import ImageIO

// Draw the folded page and slab-serif T from the live editor's wordmark.
let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let rgb = CGColorSpace(name: CGColorSpace.sRGB)!

func color(_ hex: Int, alpha: CGFloat = 1) -> CGColor {
    func channel(_ shift: Int) -> CGFloat { CGFloat((hex >> shift) & 255) / 255 }
    return CGColor(srgbRed: channel(16), green: channel(8), blue: channel(0), alpha: alpha)
}

func icon(_ pixels: Int) -> CGImage {
    let scale = CGFloat(pixels) / 1024
    let ctx = CGContext(data: nil, width: pixels, height: pixels, bitsPerComponent: 8,
                        bytesPerRow: 0, space: rgb, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.scaleBy(x: scale, y: scale)

    func layer(_ path: CGPath, _ top: Int, _ bottom: Int, shadow: CGFloat) {
        ctx.saveGState()
        ctx.setShadow(offset: CGSize(width: 0, height: -shadow * scale), blur: 2 * shadow * scale,
                      color: color(0x002822, alpha: 0.32))
        ctx.beginTransparencyLayer(auxiliaryInfo: nil)
        ctx.addPath(path)
        ctx.clip()
        let box = path.boundingBox
        let gradient = CGGradient(colorsSpace: rgb, colors: [color(top), color(bottom)] as CFArray, locations: nil)!
        ctx.drawLinearGradient(gradient, start: CGPoint(x: box.midX, y: box.maxY),
                               end: CGPoint(x: box.midX, y: box.minY), options: [])
        ctx.endTransparencyLayer()
        ctx.restoreGState()
    }

    let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
    layer(CGPath(roundedRect: tile, cornerWidth: 185, cornerHeight: 185, transform: nil),
          0xf6fffc, 0xb5e6d8, shadow: 12)

    let paper = CGMutablePath()
    paper.move(to: CGPoint(x: 584, y: 816))
    paper.addLine(to: CGPoint(x: 760, y: 640))
    for (x, y, nextX, nextY) in [(760, 208, 264, 208), (264, 208, 264, 816), (264, 816, 584, 816)] {
        paper.addArc(tangent1End: CGPoint(x: x, y: y), tangent2End: CGPoint(x: nextX, y: nextY), radius: 38)
    }
    paper.closeSubpath()
    layer(paper, 0x138c77, 0x045145, shadow: 19)

    let fold = CGMutablePath()
    fold.move(to: CGPoint(x: 584, y: 816))
    fold.addArc(tangent1End: CGPoint(x: 584, y: 640), tangent2End: CGPoint(x: 760, y: 640), radius: 38)
    fold.addLine(to: CGPoint(x: 760, y: 640))
    fold.closeSubpath()
    layer(fold, 0xe1fff3, 0x92d4bc, shadow: 10)

    let letter = CGMutablePath()
    for rect in [CGRect(x: 368, y: 524, width: 288, height: 46),
                 CGRect(x: 368, y: 474, width: 44, height: 50),
                 CGRect(x: 612, y: 474, width: 44, height: 50),
                 CGRect(x: 482, y: 334, width: 60, height: 190),
                 CGRect(x: 424, y: 294, width: 176, height: 40)] {
        letter.addRect(rect)
    }
    layer(letter, 0xffffff, 0xedfff9, shadow: 6)
    return ctx.makeImage()!
}

for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let name = "icon_\(size)x\(size)\(scale == 2 ? "@2x" : "").png"
        let png = CGImageDestinationCreateWithURL(output.appendingPathComponent(name) as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(png, icon(size * scale), nil)
        precondition(CGImageDestinationFinalize(png), "Failed to save \(name)")
    }
}
