"""macOS Vision text recognition (the Live Text engine) on raw BGRA frames. macOS only."""
from dataclasses import replace

import objc
import Quartz
import Vision

from . import scorebug


INVERT = bytes(255 - i for i in range(256))


def read_frame(reader, bgra: bytes, width: int, height: int):
    """Read the score display: a normal read, then (only if a score is missing) a read of the inverted picture,
    where white-on-dark scores come out better, with the league logo blanked for one-row displays."""
    boxes = read(bgra, width, height)
    r = reader.read(boxes)
    if r.visible and (r.home is None or r.away is None):
        img = bgra.translate(INVERT)
        area = reader.logo_area()
        if area:
            img = blank(img, width, height, [area])
        r = reader.read(boxes, read(img, width, height))
    card = scorebug.red_card(boxes)
    return replace(r, card=card) if card else r


def blank(bgra: bytes, width: int, height: int, rects) -> bytes:
    """A copy with the given areas (x0, y0, x1, y1, normalised) painted black: hides a league logo that sits
    between the two scores and gets read as part of them."""
    buf = bytearray(bgra)
    for x0, y0, x1, y1 in rects:
        X0, X1 = max(0, int(x0 * width)), min(width, int(x1 * width))
        Y0, Y1 = max(0, int(y0 * height)), min(height, int(y1 * height))
        row = bytes([0, 0, 0, 255]) * (X1 - X0)
        for y in range(Y0, Y1):
            buf[(y * width + X0) * 4:(y * width + X1) * 4] = row
    return bytes(buf)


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
