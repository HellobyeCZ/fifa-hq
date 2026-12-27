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

# ---------------------------------------------------------------- the vote: mini-map and picture voters
from capture.attribution import (map_shooter, map_shot, pair_shapes, vote, voter_a, voter_b, voter_c,  # noqa: E402
                                 voter_d)
from capture.minimap import Dot, MiniMap  # noqa: E402

WHITE, NAVY = (250, 250, 250), (90, 40, 30)
SHAPES = {"pair": "circle", "others": "triangle"}


def attack(shooter="yellow", partner="red", partner_at=(70.0, 20.0), opponent_at=(97.0, 44.0), turn=False,
           to_goal=True, hidden_from=None, n=20, kick=10):
    """Mini-maps of an attack to the right goal: the ball dribbled slowly (6.7 m/s) by the shooter to (90, 32),
    then shot at 30 m/s; the partner elsewhere, an opponent around."""
    maps = []
    for i in range(n):
        if i <= kick:
            ball = (86.0 + 0.4 * i, 30.0 + 0.2 * i)                 # 6.7 m/s
            if turn and i > kick - 4:      # a pass across, then the shot
                ball = (90.0, 30.0 + 2.0 * (kick - i))
        else:
            j = i - kick
            end = (105.0, 34.0) if to_goal else (88.0, 6.0)
            ball = (90.0 + (end[0] - 90.0) * min(1, j / 7), 32.0 + (end[1] - 32.0) * min(1, j / 7))
        s_at = (min(ball[0], 90.0) - 0.5, min(ball[1], 32.0) + 0.5) if i <= kick else (89.5, 32.5)
        dots = [Dot(*s_at, "circle", WHITE, True, shooter), Dot(*partner_at, "circle", WHITE, True, partner),
                Dot(60.0, 50.0, "circle", WHITE), Dot(*opponent_at, "triangle", NAVY), Dot(40.0, 30.0, "triangle", NAVY)]
        shown = hidden_from is None or i < hidden_from
        maps.append(MiniMap(shown, ball if shown else None, dots if shown else []))
    return maps


def picture(left="red", right="yellow", n=20, kit=WHITE, level=False):
    """Picture frames: the scoring pair's two footballers (tracked, triangles read), red on the left."""
    out = []
    for i in range(n):
        a = Person((0.28, 0.40, 0.32, 0.47), left, track=1, kit=kit)
        b = Person((0.29 if level else 0.58, 0.42, 0.33 if level else 0.62, 0.49), right, track=2, kit=kit)
        o = Person((0.80, 0.40, 0.84, 0.47), "blue", track=3, kit=NAVY)
        out.append(Frame(i / FPS, [a, b, o]))
    return out


def test_map_shot_to_either_goal():
    assert map_shot(attack(), FPS) == 10
    mirrored = [MiniMap(m.shown, (105 - m.ball[0], m.ball[1]), m.dots) for m in attack()]
    assert map_shot(mirrored, FPS) == 10


def test_map_pass_then_shot_is_cut():
    """A pass across (the ball moving down the pitch) and then the shot: the shot starts at the turn."""
    k = map_shot(attack(turn=True), FPS)
    assert k is not None and k >= 9, k


def test_map_pass_away_from_goal():
    assert map_shot(attack(to_goal=False), FPS) is None


def test_map_hidden_at_kick():
    assert map_shot(attack(hidden_from=8), FPS) is None


def test_pair_shapes():
    assert pair_shapes(attack(), picture(), ("yellow", "red"), ("blue", "violet")) == SHAPES
    grey = (120, 120, 120)
    maps = [MiniMap(True, m.ball, [Dot(d.x, d.y, d.shape, grey, d.highlighted, d.glow) for d in m.dots]) for m in attack()]
    assert pair_shapes(maps, picture(kit=grey), ("yellow", "red"), ("blue", "violet")) is None


def test_shooter_hold_backs():
    maps = attack()
    s, p = map_shooter(maps, 10, SHAPES)
    assert (s.glow, p.glow) == ("yellow", "red")
    why = map_shooter(attack(opponent_at=(90.2, 32.2)), 10, SHAPES)
    assert isinstance(why, str) and "opponent" in why, why
    why = map_shooter(attack(partner_at=(90.8, 31.0)), 10, SHAPES)
    assert isinstance(why, str) and "partner" in why, why
    far = [MiniMap(m.shown, (m.ball[0], m.ball[1] + 20), m.dots) for m in maps]
    why = map_shooter(far, 10, SHAPES)
    assert isinstance(why, str) and "nobody" in why, why
    three = [MiniMap(True, m.ball, m.dots + [Dot(50.0, 10.0, "circle", WHITE, True, "yellow")]) for m in maps]
    why = map_shooter(three, 10, SHAPES)
    assert isinstance(why, str) and "two" in why, why


def test_voter_a():
    assert voter_a(attack(), 10, SHAPES, ("yellow", "red"))[0] == "yellow"
    assert voter_a(attack(shooter="red", partner="yellow"), 10, SHAPES, ("yellow", "red"))[0] == "red"
    assert voter_a(attack(shooter=None), 10, SHAPES, ("yellow", "red"))[0] is None
    assert voter_a(attack(), 10, {"pair": "triangle", "others": "circle"}, ("yellow", "red"))[0] is None


def test_voter_b_order():
    pair = ("yellow", "red")
    b = lambda *a: voter_b(*a, checked=True)
    assert b(attack(), picture(), 10, SHAPES, pair)[0] == "yellow"        # S right of P; yellow right of red
    assert b(attack(partner_at=(110.0, 20.0)), picture(), 10, SHAPES, pair)[0] == "red"
    assert b(attack(), picture(level=True), 10, SHAPES, pair)[0] is None
    assert b(attack(partner_at=(89.0, 10.0)), picture(), 10, SHAPES, pair)[0] is None   # level on the map
    # until the left/right order has been checked on real frames, B doesn't vote
    colour, why = voter_b(attack(), picture(), 10, SHAPES, pair)
    assert colour is None and "checked" in why, why
    # both glows must be read, be the pair's and differ (a false highlight can't be S or P)
    assert b(attack(partner=None), picture(), 10, SHAPES, pair)[0] is None
    assert b(attack(partner="blue"), picture(), 10, SHAPES, pair)[0] is None
    assert b(attack(partner="yellow"), picture(), 10, SHAPES, pair)[0] is None


def test_voter_c_needs_its_own_shot():
    pair, others = ("yellow", "red"), ("blue", "violet")
    frames = scene("yellow")
    for f in frames:
        for p in f.people:
            p.track = {"yellow": 1, "violet": 2, None: 3}[p.colour]
    assert voter_c(frames, FPS, pair, others, 10)[0] == "yellow"
    assert voter_c(frames, FPS, pair, others, 18)[0] is None        # the picture's kick 0.5 s from the mini-map's
    still = frames_with([(0.5 + 0.01 * i, 0.5) for i in range(25)], lambda i: [person(0.5 + 0.01 * i, 0.505, "yellow")])
    colour, why = voter_c(still, FPS, pair, others, 10)
    assert colour is None and "shot" in why, why


def test_voter_c_pooled_colour():
    """The shooter's triangle read in one frame only: the tracked footballer still carries it in every frame."""
    pair, others = ("yellow", "red"), ("blue", "violet")
    frames = scene("yellow", shooter_from=10)
    for f in frames:
        for p in f.people:
            p.track = 3 if p.box[0] < 0.3 else 1
    assert decide(frames, FPS, pair, others)[0] is None          # per frame: seen once
    assert voter_c(frames, FPS, pair, others, 10)[0] == "yellow"


def test_vote():
    y, r, no = ("yellow", "a"), ("red", "b"), (None, "can't")
    assert vote(y, y, no, no)[0] == "yellow"
    assert vote(no, y, y, r)[0] == "yellow"            # D never counts, not even against
    assert vote(y, no, r, no)[0] is None                # disagreement
    assert vote(no, no, y, y)[0] is None                # C alone (D doesn't count)
    assert vote(y, y, r, no)[0] is None
    why = vote(y, y, no, r)[1]
    assert all(f"{k}: " in why for k in "ABCD"), why


def test_shooter_hidden_under_the_ball():
    """The ball cross can hide the shooter's dot, but guessing him from the one dot shown makes A and B count the
    same guess twice (review, 2026-12-02): hold back instead."""
    maps = [MiniMap(True, m.ball, [d for d in m.dots if d.glow != "yellow"]) for m in attack()]
    assert isinstance(map_shooter(maps, 10, SHAPES, ("yellow", "red")), str)
    assert voter_a(maps, 10, SHAPES, ("yellow", "red"))[0] is None
    assert voter_b(maps, picture(), 10, SHAPES, ("yellow", "red"), checked=True)[0] is None


def test_pass_then_first_time_shot_holds_back():
    """Red passes and yellow shoots first time in nearly the same direction: one fast run from red's feet. The ball
    passes yellow on its way to goal, so the mini-map voters hold back instead of naming the passer."""
    maps = attack(shooter="red", partner="yellow", partner_at=(97.0, 33.0))
    colour, why = voter_a(maps, 10, SHAPES, ("yellow", "red"))
    assert colour is None and "passes" in why, why
    assert voter_b(maps, picture(), 10, SHAPES, ("yellow", "red"), checked=True)[0] is None


def test_kick_mismatch_blocks_the_vote():
    """The picture's kick far from the mini-map's: one of the two kicks is wrong, and A and B stand on the
    mini-map's, so nobody decides."""
    from capture.attribution import KICK_MISMATCH
    y, no = ("yellow", "a"), (None, "can't")
    assert vote(y, y, (None, KICK_MISMATCH + " (0.6 s)"), no)[0] is None


def test_shapes_are_worked_out_per_goal():
    """No answer is kept between goals: the same four colours meet again in later matches with other kits."""
    from capture.scorer_colour import Finder

    class Bare:
        pass
    colour, why = Finder.decide(Bare(), [Frame(i / FPS) for i in range(5)], [MiniMap(False)] * 5, ("yellow", "red"),
                                ("blue", "violet"))
    assert colour is None and "mini-map" in why, why


TESTS += [test_pass_then_first_time_shot_holds_back, test_kick_mismatch_blocks_the_vote, test_shapes_are_worked_out_per_goal, test_shooter_hidden_under_the_ball, test_map_shot_to_either_goal, test_map_pass_then_shot_is_cut, test_map_pass_away_from_goal,
          test_map_hidden_at_kick, test_pair_shapes, test_shooter_hold_backs, test_voter_a, test_voter_b_order,
          test_voter_c_needs_its_own_shot, test_voter_c_pooled_colour, test_vote]


# ---------------------------------------------------------------- one of the pair in the picture (voter S)

def solo_frames(colour_of, n=30, ball=lambda i: (0.80, 0.50), others=lambda i: []):
    """One footballer (track 1) stands at the ball; `colour_of(i)` is his marker in frame i."""
    out = []
    for i in range(n):
        p = person(0.80, 0.50, colour_of(i))
        p.track = 1
        out.append(Frame(i / FPS, [p] + others(i), [(*ball(i), 0.5)]))
    return out


def other(x, y, colour, track):
    p = person(x, y, colour)
    p.track = track
    return p


def test_solo_names_the_only_colour_at_the_ball():
    from capture.attribution import voter_s
    assert voter_s(solo_frames(lambda i: "red"), 20, ("red", "blue"), FPS)[0] == "red"


def test_solo_holds_back():
    from capture.attribution import voter_s
    red = lambda i: "red"
    say = lambda frames, k=20: voter_s(frames, k, ("red", "blue"), FPS)[0]
    assert say(solo_frames(lambda i: None)) is None                                             # the computer scored
    assert say(solo_frames(lambda i: "yellow")) is None                                         # an opponent on the ball
    assert say(solo_frames(red, ball=lambda i: (1.40, 0.50))) is None                           # not at the ball
    assert say(solo_frames(red, others=lambda i: [other(0.3, 0.5, "blue", 2)])) is None         # his partner is there too
    blue_a_moment = lambda i: [other(0.3, 0.5, "blue" if 10 <= i < 14 else None, 2)] if 10 <= i < 14 else []
    assert say(solo_frames(red, others=blue_a_moment)) is None                                  # a partner seen briefly


def test_solo_ignores_a_mark_from_the_advert_boards():
    """A red board behind a footballer reads as a marker now and then; a real one is read in nearly every frame."""
    from capture.attribution import voter_s
    board = lambda i: [other(0.3, 0.2, "blue" if i % 6 == 0 else None, 2)]
    assert voter_s(solo_frames(lambda i: "red", others=board), 20, ("red", "blue"), FPS)[0] == "red"


def test_solo_never_overrules_a_voter():
    from capture.attribution import settle
    no, red, blue = (None, "can't"), ("red", "x"), ("blue", "x")
    assert settle(no, no, no, no, red)[0] == "red"
    assert settle(no, no, red, no, red)[0] == "red"
    assert settle(no, no, blue, no, red)[0] is None
    assert settle(blue, blue, no, no, red)[0] is None
    assert settle(blue, blue, no, no, no)[0] == "blue"


TESTS += [test_solo_names_the_only_colour_at_the_ball, test_solo_holds_back,
          test_solo_ignores_a_mark_from_the_advert_boards, test_solo_never_overrules_a_voter]


def test_solo_without_a_kick_takes_the_last_at_the_ball():
    """The mini-map is often faded, or its kick is off: then whoever of the pair was last at the ball."""
    from capture.attribution import voter_s
    red = lambda i: "red"
    leaves = lambda i: (0.80, 0.50) if i < 15 else (1.40, 0.50)      # the ball goes in at frame 15
    assert voter_s(solo_frames(red, ball=leaves), None, ("red", "blue"), FPS)[0] == "red"
    assert voter_s(solo_frames(red, ball=leaves), 29, ("red", "blue"), FPS)[0] == "red"    # a kick placed too late


def test_solo_without_a_kick_still_holds_back():
    from capture.attribution import voter_s
    red, leaves = lambda i: "red", lambda i: (0.80, 0.50) if i < 12 else (1.40, 0.50)
    say = lambda frames: voter_s(frames, None, ("red", "blue"), FPS)[0]
    assert say(solo_frames(lambda i: None)) is None                                              # the computer scored
    assert say(solo_frames(red, ball=lambda i: (1.40, 0.50))) is None                            # never at the ball
    assert say(solo_frames(red, others=lambda i: [other(0.3, 0.5, "blue", 2)])) is None          # his partner is there
    rival = lambda i: [other(1.40, 0.50, "yellow", 3)]
    assert say(solo_frames(red, ball=leaves, others=rival)) is None                              # an opponent had it after


TESTS += [test_solo_without_a_kick_takes_the_last_at_the_ball, test_solo_without_a_kick_still_holds_back]


if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - attribution ({len(TESTS)} tests)")
