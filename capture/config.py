"""Capture settings: defaults, overridden by the "capture" section of data/config.json."""
from app import config as app_config

DEFAULTS = {
    "device": "GC311",          # avfoundation device: a name fragment or an index (see --list-devices)
    "audio_device": None,       # defaults to the same device
    "video_size": "1920x1080",
    "framerate": 30,
    "crop": [0, 0, 0.30, 0.18],  # x, y, width, height as fractions of the picture: the score display (any league's)
    "read_fps": 2,
    "read_width": 760,
    "read_height": 256,
    "segment_seconds": 2,
    "buffer_minutes": 5,
    "before": 15,               # clip starts this many seconds before the goal
    "after": 8,                 # and ends this many seconds after it
    "hold_seconds": 3,
    "bitrate": "6M",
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
