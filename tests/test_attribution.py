"""Who kicked the goal: the ball's track, the kick, and the decision (or no decision). No video, no model:
detections are made up here. Positions are in frame heights (x/H, y/H), so they hold at 720p and 1080p.

    .venv/bin/python -m tests.test_attribution
"""
from capture.attribution import Frame, Person, ball_track, decide, shot

FPS = 15
H = 0.07   # a footballer's height on screen, in frame heights


def person(x, feet_y, colour=None):
    """A footballer standing at (x, feet_y): box from the head down to the feet."""
    return Person((x - 0.02, feet_y - H, x + 0.02, feet_y), colour)


def frames_with(ball_path, people_at=lambda i: [], extra_balls=lambda i: []):
    out = []
    for i, b in enumerate(ball_path):
        balls = ([(b[0], b[1], 0.5)] if b else []) + extra_balls(i)
        out.append(Frame(i / FPS, people_at(i), balls))
    return out


def dribble_then_shot(kick_at=10, n=25, hidden=()):
    """The ball rolls slowly to x=0.80 by frame `kick_at`, then flies fast to the right (a shot)."""
    path = []
    for i in range(n):
        if i <= kick_at:
            p = (0.60 + 0.02 * i, 0.50)
        else:
            p = (0.80 + 0.12 * (i - kick_at), 0.50 - 0.03 * (i - kick_at))
        path.append(None if i in hidden else p)
    return path


# ---------------------------------------------------------------- ball track

def test_track_follows_one_ball():
    tr = ball_track(frames_with(dribble_then_shot()), FPS)
    assert all(p is not None for p in tr[:21])


def test_track_rejects_a_teleport():
    """A confident ball somewhere else for one frame (the goal net, a mini-map dot) is not the ball."""
    net = lambda i: [(1.60, 0.20, 0.9)] if i == 6 else []
    dot = lambda i: [(0.90, 0.88, 0.8)] if i in (3, 4) else []
    tr = ball_track(frames_with(dribble_then_shot(), extra_balls=lambda i: net(i) + dot(i)), FPS)
    assert abs(tr[6][0] - 0.72) < 1e-6 and abs(tr[3][0] - 0.66) < 1e-6


def test_track_bridges_a_short_gap():
    tr = ball_track(frames_with(dribble_then_shot(hidden=(5, 6, 7))), FPS)
    assert tr[5] is None and tr[4] is not None and tr[8] is not None


# ---------------------------------------------------------------- the kick

def test_shot_starts_where_the_ball_speeds_up():
    tr = ball_track(frames_with(dribble_then_shot(kick_at=10)), FPS)
    k, _ = shot(tr, FPS)
    assert 9 <= k <= 11, k


def test_shot_when_the_ball_is_hidden_at_the_feet():
    """Not seen at the kick: last seen near the shooter, back already flying. The kick is the gap's start."""
    tr = ball_track(frames_with(dribble_then_shot(kick_at=10, hidden=(9, 10, 11, 12))), FPS)
    k, _ = shot(tr, FPS)
    assert 8 <= k <= 10, k


def test_no_shot_from_false_balls_jumping_about():
    """Fast steps that keep changing direction are false balls taking turns (heads, boots), not a shot."""
    zigzag = [(0.5 + (0.1 if i % 2 else 0.0), 0.5 + 0.004 * i) for i in range(25)]
    assert shot(ball_track(frames_with(zigzag), FPS), FPS) is None


def test_no_shot_when_the_ball_never_flies():
    slow = [(0.5 + 0.01 * i, 0.5) for i in range(25)]
    assert shot(ball_track(frames_with(slow), FPS), FPS) is None


# ---------------------------------------------------------------- the decision

PAIR, OTHERS = ("yellow", "red"), ("blue", "violet")


def scene(shooter="yellow", partner_at=None, opponent_at=None, hidden=(), shooter_from=0):
    """The shooter dribbles with the ball (feet on it) until frame 10, then shoots; others stand around."""
    path = dribble_then_shot(kick_at=10, hidden=hidden)

    def people_at(i):
        bx = 0.60 + 0.02 * min(i, 10)
        out = [person(bx, 0.50 + 0.005, shooter if i >= shooter_from else None)]
        if partner_at:
            out.append(person(*partner_at, "red" if shooter == "yellow" else "yellow"))
        if opponent_at:
            out.append(person(*opponent_at, "blue"))
        out.append(person(0.20, 0.30, "violet"))   # far away
        return out
    return frames_with(path, people_at)


def test_decides_the_shooter():
    assert decide(scene("yellow"), FPS, PAIR, OTHERS)[0] == "yellow"
    assert decide(scene("red"), FPS, PAIR, OTHERS)[0] == "red"


def test_decides_when_the_ball_is_hidden_at_the_feet():
    assert decide(scene("yellow", hidden=(9, 10, 11, 12)), FPS, PAIR, OTHERS)[0] == "yellow"


def test_no_decision_when_an_opponent_is_on_the_ball():
    colour, why = decide(scene("yellow", opponent_at=(0.80, 0.505)), FPS, PAIR, OTHERS)
    assert colour is None and "opponent" in why, why


def test_no_decision_when_both_partners_are_on_the_ball():
    colour, why = decide(scene("yellow", partner_at=(0.81, 0.505)), FPS, PAIR, OTHERS)
    assert colour is None and "both" in why, why


def test_no_decision_without_a_scoring_pair_marker():
    colour, why = decide(scene("blue"), FPS, PAIR, OTHERS)   # an opponent's marker on the kicker: a deflection
    assert colour is None
    colour, why = decide(scene(None), FPS, PAIR, OTHERS)      # nobody's marker seen
    assert colour is None


def test_no_decision_on_a_single_sighting():
    """The marker seen at the kick in one frame only: not enough."""
    assert decide(scene("yellow", shooter_from=10), FPS, PAIR, OTHERS)[0] is None


def test_no_decision_without_a_shot():
    slow = frames_with([(0.5 + 0.01 * i, 0.5) for i in range(25)], lambda i: [person(0.5 + 0.01 * i, 0.505, "yellow")])
    colour, why = decide(slow, FPS, PAIR, OTHERS)
    assert colour is None and "shot" in why, why


TESTS = [test_track_follows_one_ball, test_track_rejects_a_teleport, test_track_bridges_a_short_gap,
         test_shot_starts_where_the_ball_speeds_up, test_shot_when_the_ball_is_hidden_at_the_feet,
         test_no_shot_from_false_balls_jumping_about, test_no_shot_when_the_ball_never_flies, test_decides_the_shooter, test_decides_when_the_ball_is_hidden_at_the_feet,
         test_no_decision_when_an_opponent_is_on_the_ball, test_no_decision_when_both_partners_are_on_the_ball,
         test_no_decision_without_a_scoring_pair_marker, test_no_decision_on_a_single_sighting,
         test_no_decision_without_a_shot]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - attribution ({len(TESTS)} tests)")
