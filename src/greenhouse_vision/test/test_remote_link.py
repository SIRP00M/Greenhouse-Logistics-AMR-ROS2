import json
import math
import threading
import urllib.error
import urllib.request

import pytest

from greenhouse_vision.remote_link import RemoteLink


class Image:
    shape = (480, 640, 3)


def make(now):
    frame = [1, 10.0]
    link = RemoteLink("secret123", lambda: (frame[0], frame[1], Image()), lambda image: b"jpg",
                      clock=lambda: now[0])
    return link, frame


def result(seq=1, boxes=((1, 2, 3, 4, 0.9),)):
    return {"seq": seq, "boxes": [list(b) for b in boxes], "infer_ms": 12}


def test_fresh_result_is_used_once_then_falls_back_when_old():
    now = [10.0]
    link, _ = make(now)
    assert link.poll() is None
    assert link.next_frame() == (1, b"jpg")
    link.submit(result())
    used = link.poll()
    assert used["boxes"] == [[1, 2, 3, 4, 0.9]] and used["image"].shape == (480, 640, 3)
    assert link.poll() is False
    now[0] = 10.3
    assert link.poll() is None


def test_late_unknown_and_malformed_results_are_not_used():
    now = [10.0]
    link, frame = make(now)
    link.next_frame()
    link.submit(result(seq=99))
    assert link.poll() is None
    now[0] = 10.4
    link.submit(result())
    assert link.poll() is None
    for bad in ({}, result(boxes=((1, 2, 3, 4),)), result(boxes=((1, 2, 3, math.nan, 1),)),
                {"seq": 1, "boxes": 5, "infer_ms": 1}):
        with pytest.raises(ValueError):
            link.submit(bad)


def test_server_needs_the_pairing_code():
    now = [10.0]
    link, _ = make(now)
    port = link.start(0)
    try:
        def post(token, body):
            request = urllib.request.Request(f"http://127.0.0.1:{port}/api/detect",
                                             data=json.dumps(body).encode(), headers={"X-Token": token})
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.headers["X-Seq"], reply.read()

        with pytest.raises(urllib.error.HTTPError):
            post("wrong", {})
        assert not link.sent
        assert post("secret123", {}) == ("1", b"jpg")
        post("secret123", result())
        assert link.poll()["seq"] == 1
    finally:
        link.stop()


def test_waits_for_a_newer_frame():
    now = [10.0]
    link, frame = make(now)
    threading.Timer(0.05, lambda: frame.__setitem__(0, 2)).start()
    assert link.next_frame(after=1, wait_s=2.0) == (2, b"jpg")
