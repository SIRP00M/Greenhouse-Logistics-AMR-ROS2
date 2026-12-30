"""The map the station app receives. No ROS."""
import zlib
from types import SimpleNamespace

from greenhouse_vision.map_link import MapCache


def grid(cells, width):
    origin = SimpleNamespace(position=SimpleNamespace(x=-1.0, y=-2.0))
    return SimpleNamespace(data=cells, info=SimpleNamespace(
        width=width, height=len(cells) // width, resolution=0.05, origin=origin))


def test_map_cells_are_sent_once_and_unknown_is_255():
    cache = MapCache()
    assert cache.reply(0, None) is None
    cache.update(grid([-1, 0, 100, 50], 2))
    meta, data = cache.reply(0, [1.0, 2.0, 0.5])
    assert zlib.decompress(data) == bytes([255, 0, 100, 50])
    assert meta == {"w": 2, "h": 2, "res": 0.05, "ox": -1.0, "oy": -2.0, "seq": 1, "pose": [1.0, 2.0, 0.5]}
    assert cache.reply(1, None)[1] == b""          # the PC already has this one
    cache.update(grid([0] * 4, 2))
    assert cache.reply(1, None)[1] != b""
