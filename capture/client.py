"""Tiny client for the FIFA HQ API (standard library only)."""
import json
import urllib.error
import urllib.request


class HQError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class HQClient:
    def __init__(self, base_url: str, pin: str, timeout: float = 5.0):
        self.base, self.pin, self.timeout = base_url.rstrip("/"), pin, timeout

    def _call(self, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"X-PIN": self.pin, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail", "")
            except Exception:
                detail = e.reason
            raise HQError(e.code, str(detail)) from None

    def live(self) -> dict | None:
        return self._call("GET", "/api/live")

    def add_goal(self, side: str, minute: int | None) -> int:
        body = {"type": "goal", "side": side, "minute": minute, "source": "auto"}
        return self._call("POST", "/api/live/events", body)["id"]

    def attach_clip(self, event_id: int, file: str) -> None:
        self._call("POST", f"/api/events/{event_id}/clip", {"file": file})
