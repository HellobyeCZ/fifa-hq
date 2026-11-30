"""Clean frames for analysis: the card's modes, the high-quality buffer, reading a window of frames, levels.

    .venv/bin/python -m tests.test_frames
"""
import tempfile
from pathlib import Path

from capture import frames, recorder

# what ffmpeg 9 prints for a camera asked for a size it doesn't have (FaceTime camera, recorded 2026-11-30)
MODES_TEXT = """[in#0 @ 0x98ec18000] Selected video size (1x1) is not supported by the device.
[in#0 @ 0x98ec18000] Supported modes:
[in#0 @ 0x98ec18000]   1920x1080@[15.000000 30.000000]fps
[in#0 @ 0x98ec18000]   1280x720@[15.000000 30.000000]fps
[in#0 @ 0x98ec18000]   640x480@[15.000000 30.000000]fps
[in#0 @ 0x98f01c000] Error opening input: Input/output error"""

CARD_TEXT = """[avfoundation @ 0x1] Supported modes:
[avfoundation @ 0x1]   1920x1080@[30.000030 30.000030]fps
[avfoundation @ 0x1]   1920x1080@[60.000240 60.000240]fps
[avfoundation @ 0x1]   1280x720@[60.000240 60.000240]fps"""


def test_parse_modes():
    assert recorder.parse_modes(MODES_TEXT) == [(1920, 1080, 15.0, 30.0), (1280, 720, 15.0, 30.0), (640, 480, 15.0, 30.0)]
    assert recorder.parse_modes("Error opening input") == []


def test_best_mode_prefers_the_wanted_size_at_the_highest_rate():
    assert recorder.best_mode(recorder.parse_modes(CARD_TEXT)) == ("1920x1080", 60.00024)
    assert recorder.best_mode(recorder.parse_modes(MODES_TEXT)) == ("1920x1080", 30.0)
    # never above max_fps, and the rate the card lists (avfoundation refuses 60 for 60.00024)
    assert recorder.best_mode([(1920, 1080, 30.0, 120.0)], max_fps=60) == ("1920x1080", 60.0)
    assert recorder.best_mode([(1920, 1080, 120.0, 120.0)], max_fps=60) is None


def test_best_mode_falls_back_to_the_largest_picture():
    assert recorder.best_mode([(1280, 720, 60.0, 60.0), (640, 480, 30.0, 30.0)]) == ("1280x720", 60.0)
    assert recorder.best_mode([]) is None


def test_resolve_mode():
    cfg = {"framerate": "auto", "video_size": "1920x1080"}
    assert recorder.resolve_mode(cfg, "1", probe=lambda d: recorder.parse_modes(CARD_TEXT)) == ("1920x1080", 60.00024)
    # the card can't be asked: the safe old default
    assert recorder.resolve_mode(cfg, "1", probe=lambda d: []) == ("1920x1080", 30)
    # a fixed rate in the config is used as it is, without asking the card
    def boom(d):
        raise AssertionError("must not probe")
    assert recorder.resolve_mode({"framerate": 50, "video_size": "1280x720"}, "1", probe=boom) == ("1280x720", 50)


def test_ffmpeg_command_writes_the_analysis_buffer():
    cfg = {"read_fps": 2, "segment_seconds": 2, "crop": [0, 0, 0.3, 0.18], "analysis": True, "analysis_crf": 14}
    cmd = recorder.ffmpeg_command(recorder.Source("file", "/x/m.mp4"), Path("/tmp/s"), cfg)
    s = " ".join(cmd)
    # the clips stay small and browser-friendly; the analysis copy is high quality in the colour format the card
    # sends (no -pix_fmt: converting 4:2:0 to 4:4:4 adds nothing and resamples the colours, measured 2026-11-30)
    assert "h264_videotoolbox" in s and "-segment_list /tmp/s/segs.csv" in s
    hq = s[s.index("libx264"):s.index("/tmp/s/hq/seg_%06d.ts")]
    assert hq.startswith("libx264 -preset ultrafast -crf 14") and "-pix_fmt" not in hq
    assert "-segment_list /tmp/s/hq/segs.csv" in s and "/tmp/s/hq/seg_%06d.ts" in s
    assert cmd[-1] == "pipe:1"   # the score corner pipe stays last: the agent reads stdout
    off = " ".join(recorder.ffmpeg_command(recorder.Source("file", "/x/m.mp4"), Path("/tmp/s"), {**cfg, "analysis": False}))
    assert "libx264" not in off and "/hq/" not in off


def test_ffmpeg_command_device_mode():
    cfg = {"framerate": 60.00024, "video_size": "1920x1080", "pixel_format": "nv12"}
    s = " ".join(recorder.ffmpeg_command(recorder.Source("device", "1"), Path("/tmp/s"), cfg))
    assert "-framerate 60.00024 -video_size 1920x1080 -pixel_format nv12 -i 1:1" in s
    s = " ".join(recorder.ffmpeg_command(recorder.Source("device", "1"), Path("/tmp/s"), {}))
    assert "-pixel_format" not in s


def test_frames_command():
    cmd = frames.command("/tmp/l.txt", 1.5, 4.0, fps=10, size=(1280, 720))
    s = " ".join(cmd)
    assert "-f concat -safe 0 -i /tmp/l.txt -ss 1.50 -t 4.00" in s
    assert "-vf fps=10,scale=1280:720" in s and "-pix_fmt bgr24" in s and cmd[-1] == "-"
    # the whole picture at its own rate: no filter at all
    assert "-vf" not in frames.command("/tmp/l.txt", 0, 2.0)
    # a washed-out picture (limited range read as full) is stretched back to 0-255
    s = " ".join(frames.command("/tmp/l.txt", 0, 2.0, levels="expand"))
    assert "colorlevels=rimin=0.0627:gimin=0.0627:bimin=0.0627:rimax=0.9216:gimax=0.9216:bimax=0.9216" in s
    try:
        frames.command("/tmp/l.txt", 0, 2.0, levels="bright")
        raise AssertionError("expected an error for an unknown levels value")
    except ValueError:
        pass


def test_best_buffer():
    d = Path(tempfile.mkdtemp())
    assert frames.best_buffer(d) == d                      # no analysis buffer: the clip buffer
    (d / "hq").mkdir()
    (d / "hq" / "segs.csv").write_text("")
    assert frames.best_buffer(d) == d                      # analysis buffer not written yet
    (d / "hq" / "segs.csv").write_text("seg_000000.ts,0.000000,2.000000\n")
    assert frames.best_buffer(d) == d / "hq"


# ffprobe on an MPEG-TS segment lists the stream twice (under its program too)
PROBE_TS = """{
    "programs": [{"streams": [{"width": 1280, "height": 720}]}],
    "stream_groups": [],
    "streams": [{"width": 1280, "height": 720}]
}"""


def test_parse_size():
    assert frames.parse_size(PROBE_TS) == (1280, 720)
    assert frames.parse_size('{"streams": [{"width": 1920, "height": 1080}]}') == (1920, 1080)


def hist(dark, bright, n=10000):
    """A picture with most pixels mid-grey and a few at `dark` and `bright`."""
    h = [0] * 256
    h[128] = n
    h[dark] += 50
    h[bright] += 50
    return h


def test_levels():
    assert frames.levels(hist(0, 255)) == (0, 255, False)
    assert frames.levels(hist(3, 250)) == (3, 250, False)
    # nothing darker than 16 or brighter than 235 in seconds of gameplay: limited range shown as full
    assert frames.levels(hist(16, 235)) == (16, 235, True)
    # compression noise dips a few values past 16 and 235 (a washed-out recording measured 11 and 239)
    assert frames.levels(hist(11, 239)) == (11, 239, True)
    assert frames.levels(hist(5, 252))[2] is False
    # a dark night match with no white in it is not washed out, it is dark
    assert frames.levels(hist(1, 200))[2] is False
    assert frames.levels([0] * 256) == (0, 0, False)


TESTS = [test_parse_modes, test_best_mode_prefers_the_wanted_size_at_the_highest_rate,
         test_best_mode_falls_back_to_the_largest_picture, test_resolve_mode,
         test_ffmpeg_command_writes_the_analysis_buffer, test_ffmpeg_command_device_mode, test_frames_command,
         test_best_buffer, test_parse_size, test_levels]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - frames ({len(TESTS)} tests)")
