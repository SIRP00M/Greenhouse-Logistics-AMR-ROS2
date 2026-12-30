"""Keeps the newest SLAM map ready for the station app. No ROS imports, so it tests anywhere."""
import threading
import zlib

import numpy as np


class MapCache:

    def __init__(self):
        self.lock = threading.Lock()
        self.seq = 0
        self.meta = None
        self.data = b""

    def update(self, grid):
        """grid: nav_msgs/OccupancyGrid. Cells become bytes: 0..100 occupied %, 255 unknown."""
        info = grid.info
        data = zlib.compress(np.asarray(grid.data, dtype=np.int8).tobytes(), 1)
        with self.lock:
            self.seq += 1
            self.data = data
            self.meta = {"w": info.width, "h": info.height, "res": round(info.resolution, 4),
                         "ox": round(info.origin.position.x, 3), "oy": round(info.origin.position.y, 3)}

    def reply(self, have_seq, pose):
        """(meta, compressed cells) or None before the first map. Cells are left out if the PC has them."""
        with self.lock:
            if self.meta is None:
                return None
            meta = dict(self.meta, seq=self.seq, pose=pose)
            return meta, b"" if have_seq == self.seq else self.data
