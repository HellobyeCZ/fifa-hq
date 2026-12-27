"""Capture settings: defaults, overridden by the "capture" section of data/config.json."""
from app import config as app_config

DEFAULTS = {
    "device": "GC311",          # avfoundation device: a name fragment or an index (see --list-devices)
    "audio_device": None,       # defaults to the same device
    "video_size": "1920x1080",
    "framerate": "auto",        # the card's highest rate up to 60 fps at video_size (30 if it can't be asked), or a number
    "pixel_format": None,       # what the card sends (nv12, uyvy422, ...); None lets ffmpeg choose
    "crop": [0, 0, 0.30, 0.18],  # x, y, width, height as fractions of the picture: the score display (any league's)
    "read_fps": 2,
    "read_width": 760,
    "read_height": 256,
    "segment_seconds": 2,
    "buffer_minutes": 5,
    "before": 15,               # clip starts this many seconds before the goal
    "after": 8,                 # and ends this many seconds after it
    "hold_seconds": 1,          # a new score must be read this long (and three times) before it is a goal
    "bitrate": "6M",            # the clip buffer
    "analysis": True,           # also keep a high-quality copy for reading the player indicators
    "analysis_crf": 14,         # its quality (lower is better and bigger)
    "analysis_seconds": 120,    # how much of it to keep
    "levels": "as_tagged",      # "expand" when the colours arrive washed out (see python -m capture.check)
    "scorer_colour": True,      # find the scorer's controller colour in the video (needs requirements-vision.txt)
}


def load() -> dict:
    app = app_config.load()
    cfg = dict(DEFAULTS)
    cfg.update(app.get("capture") or {})
    cfg["pin"] = app["pin"]
    cfg["server"] = f"http://localhost:{app['port']}"
    cfg["clips_dir"] = str(app_config.CLIPS_DIR)
    cfg["segments_dir"] = str(app_config.DATA_DIR / "segments")
    return cfg
