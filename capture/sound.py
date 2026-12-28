"""The capture card's sound, recorded through macOS (AudioQueue) instead of ffmpeg, whose avfoundation input loses about
15% of it in small gaps on the GC311G2, however it is opened. macOS only, standard library only.

`Sound(name)` records 48 kHz stereo s16le into memory; `feed(fifo)` hands it to ffmpeg as a second input."""
import ctypes as C
import os
import threading
import time
from collections import deque

RATE, FRAME = 48000, 4     # stereo, 16 bit
PIECE = 0.02               # seconds a buffer holds
BUFFERS = 16               # a third of a second of slack before anything could be lost
GAP = 0.3                  # seconds without sound before silence stands in
DRIFT = 0.08               # seconds sound and picture may be apart before it is corrected
LEAD = 0.12                # ffmpeg opens the sound this long after the picture has started (0.08-0.19 measured)
KEEP = 20                  # seconds kept while nobody reads

_u32, _f64, _ptr = C.c_uint32, C.c_double, C.c_void_p


class Format(C.Structure):
    _fields_ = [("rate", _f64), ("id", _u32), ("flags", _u32), ("packet_bytes", _u32), ("packet_frames", _u32),
                ("frame_bytes", _u32), ("channels", _u32), ("bits", _u32), ("reserved", _u32)]


class Address(C.Structure):
    _fields_ = [("what", _u32), ("scope", _u32), ("element", _u32)]


class Stamp(C.Structure):
    _fields_ = [("sample", _f64), ("host", C.c_uint64), ("rate", _f64), ("word", C.c_uint64), ("smpte", C.c_uint8 * 24),
                ("flags", _u32), ("reserved", _u32)]


class Buffer(C.Structure):
    _fields_ = [("capacity", _u32), ("data", _ptr), ("size", _u32), ("user", _ptr), ("packets", _u32), ("descriptions", _ptr), ("count", _u32)]


CALLBACK = C.CFUNCTYPE(None, _ptr, _ptr, C.POINTER(Buffer), C.POINTER(Stamp), _u32, _ptr)
_code = lambda s: int.from_bytes(s.encode(), "big")


def _libs():
    at = "/System/Library/Frameworks/{0}.framework/{0}"
    ca, tb, cf = (C.CDLL(at.format(n)) for n in ("CoreAudio", "AudioToolbox", "CoreFoundation"))
    ca.AudioObjectGetPropertyDataSize.argtypes = [_u32, C.POINTER(Address), _u32, _ptr, C.POINTER(_u32)]
    ca.AudioObjectGetPropertyData.argtypes = [_u32, C.POINTER(Address), _u32, _ptr, C.POINTER(_u32), _ptr]
    cf.CFStringGetCString.argtypes = [_ptr, C.c_char_p, C.c_long, _u32]
    cf.CFRelease.argtypes = [_ptr]
    tb.AudioQueueNewInput.argtypes = [C.POINTER(Format), CALLBACK, _ptr, _ptr, _ptr, _u32, C.POINTER(_ptr)]
    tb.AudioQueueSetProperty.argtypes = [_ptr, _u32, _ptr, _u32]
    tb.AudioQueueAllocateBuffer.argtypes = [_ptr, _u32, C.POINTER(C.POINTER(Buffer))]
    tb.AudioQueueEnqueueBuffer.argtypes = [_ptr, C.POINTER(Buffer), _u32, _ptr]
    tb.AudioQueueStart.argtypes = [_ptr, _ptr]
    tb.AudioQueueDispose.argtypes = [_ptr, C.c_ubyte]
    return ca, tb, cf


def inputs() -> list[tuple[str, C.c_void_p]]:
    """The Mac's sound inputs: (name, its uid as macOS keeps it)."""
    ca, _, cf = _libs()

    def size(obj, what, scope="glob"):
        n = _u32()
        return n.value if ca.AudioObjectGetPropertyDataSize(obj, C.byref(Address(_code(what), _code(scope), 0)), 0, None, C.byref(n)) == 0 else 0

    def get(obj, what, out):
        return ca.AudioObjectGetPropertyData(obj, C.byref(Address(_code(what), _code("glob"), 0)), 0, None, C.byref(_u32(C.sizeof(out))), C.byref(out)) == 0

    ids = (_u32 * (size(1, "dev#") // 4))()
    get(1, "dev#", ids)
    found = []
    for d in ids:
        name, uid, text = _ptr(), _ptr(), C.create_string_buffer(256)
        if size(d, "stm#", "inpt") and get(d, "lnam", name) and get(d, "uid ", uid) and cf.CFStringGetCString(name, text, 256, 0x08000100):
            found.append((text.value.decode("utf-8", "replace"), uid))
    return found


class Sound:
    """Records from the moment it is made until `close()`."""

    def __init__(self, device: str):
        match = [(n, u) for n, u in inputs() if device.lower() in n.lower()]
        if not match:
            raise OSError(f"no sound input called {device!r}")
        self.name, uid = match[0]
        self._tb = _libs()[1]
        self._fresh, self._pieces, self._have = threading.Condition(), deque(), 0
        self.recorded = 0            # bytes in all
        self.closed = False
        self.opened = None           # when ffmpeg began to read (macOS's host clock, as avfoundation's times)
        self._callback = CALLBACK(self._got)   # kept: macOS calls it
        self._queue = _ptr()
        fmt = Format(RATE, _code("lpcm"), 0x4 | 0x8, FRAME, 1, FRAME, 2, 16, 0)   # signed, packed, little-endian
        self._check(self._tb.AudioQueueNewInput(C.byref(fmt), self._callback, None, None, None, 0, C.byref(self._queue)), "open")
        self._check(self._tb.AudioQueueSetProperty(self._queue, _code("aqcd"), C.byref(uid), C.sizeof(_ptr)), "choose the input")
        for _ in range(BUFFERS):
            b = C.POINTER(Buffer)()
            self._check(self._tb.AudioQueueAllocateBuffer(self._queue, int(RATE * PIECE) * FRAME, C.byref(b)), "get memory")
            self._check(self._tb.AudioQueueEnqueueBuffer(self._queue, b, 0, None), "get ready")
        self._check(self._tb.AudioQueueStart(self._queue, None), "start")

    @staticmethod
    def _check(status: int, what: str) -> None:
        if status:
            raise OSError(f"macOS couldn't {what} for the sound (error {status})")

    def _got(self, _user, queue, buf, _stamp, _n, _desc) -> None:
        b = buf.contents
        piece = C.string_at(b.data, b.size)
        with self._fresh:
            self._pieces.append((time.monotonic(), piece))
            self.recorded += len(piece)
            self._have += len(piece)
            while self._have > KEEP * RATE * FRAME:
                self._have -= len(self._pieces.popleft()[1])
            self._fresh.notify()
        if not self.closed:
            self._tb.AudioQueueEnqueueBuffer(queue, buf, 0, None)

    def feed(self, fifo: str, back: float = 0.0) -> None:
        """Write the sound into `fifo` until closed, starting `back` seconds before ffmpeg opened it (it opens its
        inputs one after another, so the picture has started that much earlier). It keeps to the Mac's clock, like the
        picture: a piece too many is left out when the card's clock runs ahead, and silence stands in for sound that
        doesn't come, or ffmpeg would wait for it and the video would stand still."""
        with open(fifo, "wb", buffering=0) as out:   # returns when ffmpeg opens the other end
            opened = self.opened = time.monotonic()
            with self._fresh:
                while self._pieces and self._pieces[0][0] <= opened - back:
                    self._have -= len(self._pieces.popleft()[1])
                begun = self._pieces[0][0] if self._pieces else opened
            sent = 0.0   # seconds
            try:
                while True:
                    with self._fresh:
                        self._fresh.wait_for(lambda: self._pieces or self.closed, timeout=GAP / 2)
                        pieces, self._have = list(self._pieces), 0
                        self._pieces.clear()
                    if not pieces and self.closed:
                        return
                    for at, p in pieces:
                        if at - begun - sent > DRIFT:
                            sent += self._silence(out, at - begun - sent)
                        if sent - (at - begun) > DRIFT:
                            continue
                        out.write(p)
                        sent += len(p) / FRAME / RATE
                    late = time.monotonic() - begun - sent
                    if not pieces and late > GAP:
                        sent += self._silence(out, late - GAP / 2)
            except OSError:   # ffmpeg is gone
                return

    @staticmethod
    def _silence(out, seconds: float) -> float:
        n = int(seconds * RATE)
        out.write(bytes(n * FRAME))
        return n / RATE

    def close(self) -> None:
        self.closed = True
        self._tb.AudioQueueDispose(self._queue, 1)
        with self._fresh:
            self._fresh.notify_all()


def make_fifo(folder) -> str:
    path = os.path.join(str(folder), "sound.pipe")
    os.mkfifo(path)
    return path
