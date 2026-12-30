import numpy as np

from greenhouse_vision.target_lock import LOCK_FRAMES, RELOCK_WAIT_S, TargetLock

BLUE, RED = (200, 80, 20), (20, 20, 200)


def scene(*people):
    """people: (x1, colour). Returns (image, boxes, confidences) of 100x300 people."""
    image = np.full((480, 640, 3), 128, np.uint8)
    boxes = []
    for x, colour in people:
        image[100:400, x:x + 100] = colour
        boxes.append([x, 100, x + 100, 400])
    return image, boxes, [0.9] * len(boxes)


def locked_on_blue():
    lock = TargetLock()
    for n in range(LOCK_FRAMES):
        chosen = lock.select(*scene((100, BLUE)), now=n * 0.1)
    assert chosen == 0 and lock.locked
    return lock


def test_keeps_the_first_person_when_a_bigger_one_appears():
    lock = locked_on_blue()
    image, boxes, conf = scene((400, RED), (110, BLUE))
    image[0:480, 400:640] = RED
    boxes[0] = [400, 0, 640, 480]  # much closer to the camera
    assert lock.select(image, boxes, conf, now=0.5) == 1


def test_never_switches_and_finds_the_target_again():
    lock = locked_on_blue()
    assert lock.select(*scene((100, RED)), now=0.5) is None     # someone else takes the same spot
    assert lock.select(*scene((300, RED)), now=30.0) is None
    assert lock.select(*scene((300, RED), (450, BLUE)), now=60.0) == 1


def test_needs_a_steady_confident_person_and_reset_forgets():
    lock = TargetLock()
    image, boxes, _ = scene((100, BLUE))
    assert lock.select(image, boxes, [0.4], 0.0) is None and lock.streak == 0
    assert lock.select(image, boxes, [0.9], 0.1) is None and not lock.locked
    lock = locked_on_blue()
    lock.reset()
    for n in range(LOCK_FRAMES):
        chosen = lock.select(*scene((300, RED)), now=1 + n * 0.1)
    assert chosen == 0


def test_a_look_that_changes_with_distance_is_learned_and_recognised_later():
    lock = locked_on_blue()

    def person(x, red_rows):  # the shirt area slides from blue to red, as when the framing changes
        image, boxes, conf = scene((x, BLUE))
        image[160:160 + red_rows, x:x + 100] = RED
        return image, boxes, conf

    for n in range(1, 11):
        assert lock.select(*person(100, n * 11), now=0.4 + n * 0.1) == 0
    assert lock.select(*person(400, 110), now=30.0) == 0   # lost, then back somewhere else, seen from far
    assert lock.select(*scene((100, BLUE)), now=60.0) == 0  # the view from lock time is still known


def test_lock_new_person_waits_before_locking():
    lock = locked_on_blue()
    lock.reset(wait_until=10.0 + RELOCK_WAIT_S)
    for n in range(20):
        assert lock.select(*scene((300, RED)), now=10.0 + n * 0.1) is None and not lock.locked
    for n in range(LOCK_FRAMES):
        chosen = lock.select(*scene((300, RED)), now=10.1 + RELOCK_WAIT_S + n * 0.1)
    assert chosen == 0
