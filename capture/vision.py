"""macOS Vision text recognition (the Live Text engine) on raw BGRA frames. macOS only."""
import objc
import Quartz
import Vision


def read(bgra: bytes, width: int, height: int) -> list[tuple[float, float, float, float, str]]:
    """Text boxes as (x, y, w, h, text), normalised to the image, y measured from the top."""
    with objc.autorelease_pool():
        provider = Quartz.CGDataProviderCreateWithData(None, bgra, len(bgra), None)
        image = Quartz.CGImageCreate(width, height, 8, 32, width * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                     Quartz.kCGBitmapByteOrder32Little | Quartz.kCGImageAlphaNoneSkipFirst,
                                     provider, None, False, Quartz.kCGRenderingIntentDefault)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setUsesLanguageCorrection_(False)
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, None)
        handler.performRequests_error_([req], None)
        out = []
        for o in req.results() or []:
            b = o.boundingBox()
            text = o.topCandidates_(1)[0].string()
            out.append((b.origin.x, 1 - b.origin.y - b.size.height, b.size.width, b.size.height, str(text)))
        return out
