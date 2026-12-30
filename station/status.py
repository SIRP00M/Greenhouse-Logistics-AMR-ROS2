"""What a data source is doing, decided from the age of its last value. No Qt."""

LIVE, STALE, OFFLINE, ERROR, UNAVAILABLE = "LIVE", "STALE", "OFFLINE", "ERROR", "UNAVAILABLE"
LEVEL = {LIVE: "ok", STALE: "warn", OFFLINE: "idle", ERROR: "error", UNAVAILABLE: "idle"}

# seconds: (still current, after this it is gone), from how often each source really updates
FRAME = (1.5, 10.0)   # camera frames, LiDAR bins and follower values ride on the same replies (many per second)
PING = (12.0, 20.0)   # robot service, asked every 5 s
MAP = (6.0, 20.0)     # slam_toolbox publishes /map every 2 s

FOLLOW_STATES = {"AVOID_LEFT": "หลบซ้าย", "AVOID_RIGHT": "หลบขวา", "DISTANCE_OK": "ระยะพอดี",
                 "EMERGENCY": "หยุดฉุกเฉิน", "NO RANGE": "วัดระยะคนไม่ได้",
                 "FOLLOW": "กำลังตาม", "TURN_TO_PERSON": "หันหาคน", "NO_PERSON": "ไม่พบคน"}


def freshness(stamp, now, limits):
    """stamp: time of the last value, or None if there never was one."""
    if stamp is None:
        return UNAVAILABLE
    age = now - stamp
    return LIVE if age <= limits[0] else STALE if age <= limits[1] else OFFLINE
