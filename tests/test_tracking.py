"""Following footballers across the frames of a goal's window (ids), and one marker colour per footballer.
Made-up boxes, no video.

    .venv/bin/python -m tests.test_tracking
"""
from capture.attribution import Frame, Person
from capture.tracking import pooled_colours, track

FPS = 15
H = 0.07


def box(x, feet=0.5):
    return (x - 0.02, feet - H, x + 0.02, feet)


def test_follows_a_walking_player():
    frames = [Frame(i / FPS, [Person(box(0.3 + 0.01 * i))]) for i in range(20)]
    track(frames, FPS)
    assert len({f.people[0].track for f in frames}) == 1 and frames[0].people[0].track >= 0


def test_two_players_cross():
    """Two players passing each other keep their own ids (followed by where they were heading)."""
    frames = []
    for i in range(20):
        a, b = Person(box(0.3 + 0.012 * i)), Person(box(0.54 - 0.012 * i, 0.52))
        frames.append(Frame(i / FPS, [a, b] if i % 2 else [b, a]))
    track(frames, FPS)
    first = {round(p.box[0], 3): p.track for p in frames[0].people}
    left_id = first[round(box(0.3)[0], 3)]
    last = frames[-1].people
    mover = next(p for p in last if p.box[3] == 0.5)
    assert mover.track == left_id, (mover.track, left_id)


def test_survives_short_misses():
    frames = [Frame(i / FPS, [] if 5 <= i <= 7 else [Person(box(0.3 + 0.005 * i))]) for i in range(12)]
    track(frames, FPS)
    assert frames[4].people[0].track == frames[8].people[0].track
    frames = [Frame(i / FPS, [] if 5 <= i <= 12 else [Person(box(0.3 + 0.005 * i))]) for i in range(16)]
    track(frames, FPS)
    assert frames[4].people[0].track != frames[13].people[0].track


def test_pooled_colour():
    def run(readings):
        frames = [Frame(i / FPS, [Person(box(0.3 + 0.005 * i), c)]) for i, c in enumerate(readings)]
        track(frames, FPS)
        return pooled_colours(frames)[frames[0].people[0].track]
    assert run(["yellow", None, "yellow", None]) == "yellow"
    assert run(["yellow", None, None, None]) == "yellow"
    assert run(["yellow", "red", "yellow", "red"]) is None      # two colours each read more than once
    assert run(["yellow", "red", "yellow", "yellow"]) is None    # any second colour: two footballers in one track
    assert run([None, None]) is None


TESTS = [test_follows_a_walking_player, test_two_players_cross, test_survives_short_misses, test_pooled_colour]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - tracking ({len(TESTS)} tests)")
