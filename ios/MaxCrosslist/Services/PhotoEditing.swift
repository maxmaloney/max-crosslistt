import CoreImage
import CoreImage.CIFilterBuiltins
import UIKit
import Vision

/// On-device photo tools (free, private, no server round trip).
/// None of these change the item's hue or saturation, and none retouch the item itself:
/// only framing, exposure, sharpness and the background can change, so listings stay honest.
enum PhotoEditing {
    private static let context = CIContext()

    /// Bakes in orientation and limits size so uploads stay small and fast.
    static func normalized(_ image: UIImage, maxDimension: CGFloat = 2400) -> UIImage {
        let longest = max(image.size.width, image.size.height)
        let scale = min(1, maxDimension / max(longest, 1))
        let size = CGSize(width: (image.size.width * scale).rounded(), height: (image.size.height * scale).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        return UIGraphicsImageRenderer(size: size, format: format).image { _ in
            UIColor.white.setFill()
            UIRectFill(CGRect(origin: .zero, size: size))
            image.draw(in: CGRect(origin: .zero, size: size))
        }
    }

    /// Compressed JPEG for upload.
    static func jpeg(_ image: UIImage, quality: CGFloat = 0.85) -> Data? {
        normalized(image).jpegData(compressionQuality: quality)
    }

    static func rotate90(_ image: UIImage) -> UIImage {
        let source = normalized(image)
        let size = CGSize(width: source.size.height, height: source.size.width)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: size, format: format).image { ctx in
            ctx.cgContext.translateBy(x: size.width / 2, y: size.height / 2)
            ctx.cgContext.rotate(by: .pi / 2)
            source.draw(in: CGRect(x: -source.size.width / 2, y: -source.size.height / 2,
                                   width: source.size.width, height: source.size.height))
        }
    }

    /// Crops to a rectangle given in 0...1 unit coordinates (origin top-left).
    static func crop(_ image: UIImage, unitRect: CGRect) -> UIImage {
        let source = normalized(image)
        guard let cg = source.cgImage else { return image }
        let rect = CGRect(x: unitRect.minX * CGFloat(cg.width), y: unitRect.minY * CGFloat(cg.height),
                          width: unitRect.width * CGFloat(cg.width), height: unitRect.height * CGFloat(cg.height))
            .integral.intersection(CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        guard rect.width > 8, rect.height > 8, let cropped = cg.cropping(to: rect) else { return source }
        return UIImage(cgImage: cropped)
    }

    /// Centre crop to an aspect ratio (width / height).
    static func crop(_ image: UIImage, aspect: CGFloat) -> UIImage {
        let w = image.size.width, h = image.size.height
        guard w > 0, h > 0 else { return image }
        var cw = w, ch = w / aspect
        if ch > h { ch = h; cw = h * aspect }
        return crop(image, unitRect: CGRect(x: (w - cw) / 2 / w, y: (h - ch) / 2 / h, width: cw / w, height: ch / h))
    }

    /// Exposure (-1...1 EV) and luminance sharpening (0...1). Colour is left untouched.
    static func adjust(_ image: UIImage, exposure: Double, sharpen: Double) -> UIImage {
        let source = normalized(image)
        guard let cg = source.cgImage else { return image }
        var ci = CIImage(cgImage: cg)
        if abs(exposure) > 0.001 {
            let f = CIFilter.exposureAdjust()
            f.inputImage = ci
            f.ev = Float(exposure)
            ci = f.outputImage ?? ci
        }
        if sharpen > 0.001 {
            let f = CIFilter.sharpenLuminance()
            f.inputImage = ci
            f.sharpness = Float(sharpen)
            ci = f.outputImage ?? ci
        }
        guard let out = context.createCGImage(ci, from: CIImage(cgImage: cg).extent) else { return source }
        return UIImage(cgImage: out)
    }

    private static func foregroundMask(_ cg: CGImage) -> CVPixelBuffer? {
        let request = VNGenerateForegroundInstanceMaskRequest()
        let handler = VNImageRequestHandler(cgImage: cg, options: [:])
        do {
            try handler.perform([request])
            guard let result = request.results?.first else { return nil }
            return try result.generateScaledMaskForImage(forInstances: result.allInstances, from: handler)
        } catch {
            return nil
        }
    }

    /// Replaces the background with white. Returns nil when no clear subject is found.
    static func whiteBackground(_ image: UIImage) async -> UIImage? {
        let source = normalized(image)
        return await Task.detached(priority: .userInitiated) { () -> UIImage? in
            guard let cg = source.cgImage, let mask = foregroundMask(cg) else { return nil }
            let input = CIImage(cgImage: cg)
            let blend = CIFilter.blendWithMask()
            blend.inputImage = input
            blend.backgroundImage = CIImage(color: .white).cropped(to: input.extent)
            blend.maskImage = CIImage(cvPixelBuffer: mask)
            guard let output = blend.outputImage, let out = context.createCGImage(output, from: input.extent) else { return nil }
            return UIImage(cgImage: out)
        }.value
    }

    /// Crops to the item with a small margin. Returns nil when no clear subject is found.
    static func autoCrop(_ image: UIImage) async -> UIImage? {
        let source = normalized(image)
        return await Task.detached(priority: .userInitiated) { () -> UIImage? in
            guard let cg = source.cgImage, let mask = foregroundMask(cg) else { return nil }
            CVPixelBufferLockBaseAddress(mask, .readOnly)
            defer { CVPixelBufferUnlockBaseAddress(mask, .readOnly) }
            guard CVPixelBufferGetPixelFormatType(mask) == kCVPixelFormatType_OneComponent32Float,
                  let base = CVPixelBufferGetBaseAddress(mask) else { return nil }
            let width = CVPixelBufferGetWidth(mask), height = CVPixelBufferGetHeight(mask)
            let rowBytes = CVPixelBufferGetBytesPerRow(mask)
            var minX = width, minY = height, maxX = -1, maxY = -1
            let step = max(1, min(width, height) / 400)
            var y = 0
            while y < height {
                let row = base.advanced(by: y * rowBytes).assumingMemoryBound(to: Float32.self)
                var x = 0
                while x < width {
                    if row[x] > 0.5 {
                        if x < minX { minX = x }
                        if x > maxX { maxX = x }
                        if y < minY { minY = y }
                        if y > maxY { maxY = y }
                    }
                    x += step
                }
                y += step
            }
            guard maxX > minX, maxY > minY else { return nil }
            let pad = 0.04
            let rect = CGRect(x: Double(minX) / Double(width) - pad, y: Double(minY) / Double(height) - pad,
                              width: Double(maxX - minX) / Double(width) + pad * 2,
                              height: Double(maxY - minY) / Double(height) + pad * 2)
                .intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
            return crop(source, unitRect: rect)
        }.value
    }
}
