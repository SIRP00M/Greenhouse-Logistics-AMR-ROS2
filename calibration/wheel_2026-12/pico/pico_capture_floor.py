"""On the FLOOR, all four wheels together: the robot drives. Saves wheel_floor_N.csv.

Needs pico_wheel_capture.py. Keep 3 m clear front and back, hand on the emergency stop.
"""
from pico_wheel_capture import run

run("floor")
