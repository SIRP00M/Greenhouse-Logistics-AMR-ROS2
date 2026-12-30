"""Keep following the same person: continuity of the box while visible, torso colour after it was lost.

The shirt looks different near and far, so several views of the target are remembered, each learned while the
box was clearly still the same person.

shortcut: colour cannot tell apart people in the same uniform once the target has been out of view; a
re-identification model is the next step if that matters.
"""

import cv2
import numpy as np

LOCK_FRAMES = 5      # the same person this many detections in a row before locking (filters flickers)
LOCK_MIN_CONF = 0.5
CONTINUOUS_S = 1.0   # seen this recently: follow the box; longer ago: colour alone must convince
NEAR_IOU = 0.2
NEAR_SIMILARITY = 0.4
LOST_SIMILARITY = 0.65
STEADY_IOU = 0.5           # box barely moved and nobody else is near: the same person even if the colour shifted
STEADY_SIMILARITY = 0.2
NEW_VIEW = 0.75            # less alike than this to every remembered view: remember this one too
MAX_VIEWS = 8              # the view taken at lock time is always kept
RELOCK_WAIT_S = 5.0        # after "lock a new person", time to walk into place


def iou(a, b):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    both = width * height
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def torso_colour(image, box):
    """Hue / saturation / brightness histogram of the shirt area, normalised to sum 1 (or None)."""
    x1, y1, x2, y2 = box
    width, height = x2 - x1, y2 - y1
    crop = image[max(0, int(y1 + 0.2 * height)):max(0, int(y1 + 0.55 * height)),
                 max(0, int(x1 + 0.25 * width)):max(0, int(x2 - 0.25 * width))]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    histogram = cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256])
    return histogram / max(1.0, float(histogram.sum()))


def similarity(a, b):
    return 0.0 if a is None or b is None else float(np.minimum(a, b).sum())


class TargetLock:

    def __init__(self):
        self.reset()

    def reset(self, wait_until=0.0):
        """Forget the target; after `wait_until` the next steady, closest person becomes the new one."""
        self.wait_until = wait_until
        self.views = []
        self.box = None
        self.seen = 0.0
        self.streak = 0

    @property
    def locked(self):
        return bool(self.views)

    def waiting(self, now):
        """Seconds left before a new person may be locked."""
        return max(0.0, self.wait_until - now)

    def select(self, image, boxes, confidences, now):
        """Index of the target in `boxes`, or None (never someone else in its place)."""
        if len(boxes) == 0:
            if not self.locked:
                self.streak = 0
            return None
        return self._follow(image, boxes, now) if self.locked else self._acquire(image, boxes, confidences, now)

    def _acquire(self, image, boxes, confidences, now):
        if self.waiting(now):
            self.streak = 0
            return None
        sure = [i for i in range(len(boxes)) if confidences[i] >= LOCK_MIN_CONF]
        if not sure:
            self.streak = 0
            return None
        closest = max(sure, key=lambda i: (boxes[i][2] - boxes[i][0]) * (boxes[i][3] - boxes[i][1]))
        same = self.box is not None and iou(self.box, boxes[closest]) > 0.3
        self.streak = self.streak + 1 if same else 1
        self.box = [float(v) for v in boxes[closest]]
        if self.streak < LOCK_FRAMES:
            return None
        colour = torso_colour(image, self.box)
        self.views = [] if colour is None else [colour]
        self.seen = now
        return closest if self.locked else None

    def _follow(self, image, boxes, now):
        recent = now - self.seen < CONTINUOUS_S
        colours = [torso_colour(image, box) for box in boxes]
        scores = {}
        overlaps = [iou(self.box, box) if recent else 0.0 for box in boxes]
        for i, box in enumerate(boxes):
            alike = max(similarity(view, colours[i]) for view in self.views)
            overlap = overlaps[i]
            alone = all(other < 0.05 for j, other in enumerate(overlaps) if j != i)
            if ((overlap >= NEAR_IOU and alike >= NEAR_SIMILARITY) or alike >= LOST_SIMILARITY
                    or (overlap >= STEADY_IOU and alone and alike >= STEADY_SIMILARITY)):
                scores[i] = alike + overlap
        if not scores:
            return None
        best = max(scores, key=scores.get)
        continuous = overlaps[best] >= NEAR_IOU
        self.box = [float(v) for v in boxes[best]]
        self.seen = now
        # Learn how the target looks now, only while it is clearly them: same place and nobody overlapping.
        if (continuous and colours[best] is not None
                and all(i == best or iou(self.box, box) < 0.05 for i, box in enumerate(boxes))
                and max(similarity(view, colours[best]) for view in self.views) < NEW_VIEW):
            self.views = self.views[:1] + self.views[1:][-(MAX_VIEWS - 2):] + [colours[best]]
        return best
