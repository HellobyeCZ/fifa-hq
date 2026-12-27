"""Tiny client for the FIFA HQ API (standard library only)."""
import json
import urllib.error
import urllib.request


class HQError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class HQClient:
    def __init__(self, base_url: str, pin: str, timeout: float = 5.0, console: int = 1):
        self.base, self.pin, self.timeout, self.console = base_url.rstrip("/"), pin, timeout, console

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
        return self._call("GET", f"/api/live?console={self.console}")

    def state(self) -> dict:
        return self._call("GET", "/api/state")

    def start(self, match_id: int, console: int) -> None:
        self._call("POST", f"/api/matches/{match_id}/start", {"console": console})

    def end(self, match_id: int) -> None:
        self._call("POST", f"/api/matches/{match_id}/end")

    def reset(self, match_id: int) -> None:
        """Back to waiting. Only for a match kicked off by mistake: it deletes its events."""
        self._call("POST", f"/api/matches/{match_id}/reset")

    def match(self, match_id: int) -> dict | None:
        return next((m for m in self.state()["matches"] if m["id"] == match_id), None)

    def add_goal_to(self, match_id: int, side: str, minute: int | None) -> int:
        body = {"type": "goal", "side": side, "minute": minute, "source": "auto"}
        return self._call("POST", f"/api/matches/{match_id}/events", body)["id"]

    def add_goal(self, side: str, minute: int | None) -> int:
        body = {"type": "goal", "side": side, "minute": minute, "source": "auto"}
        return self._call("POST", f"/api/live/events?console={self.console}", body)["id"]

    def add_red(self, match_id: int, side: str, minute: int | None, footballer: str) -> int:
        body = {"type": "red", "side": side, "minute": minute, "source": "auto", "footballer": footballer}
        return self._call("POST", f"/api/matches/{match_id}/events", body)["id"]

    def set_footballer(self, event_id: int, name: str) -> None:
        """The in-game player who scored ("MBAPPE"), read from the game's banner; kept only if none was typed."""
        self._call("PATCH", f"/api/events/{event_id}", {"footballer_if_empty": name})   # a typed name wins

    def set_colour(self, event_id: int, colour: str) -> None:
        """The scorer's controller colour, found in the video; kept only if none was tapped (and only if it is one
        of the scoring pair's, the server checks)."""
        self._call("PATCH", f"/api/events/{event_id}", {"color_if_empty": colour})

    def attach_clip(self, event_id: int, file: str) -> None:
        self._call("POST", f"/api/events/{event_id}/clip", {"file": file})
