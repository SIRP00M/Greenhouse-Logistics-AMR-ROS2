"""Wheels OFF the ground, all four wheels. Saves wheel_up_N.csv. Needs pico_wheel_capture.py."""
from pico_wheel_capture import run

choice = input("1 = four wheels together, 2 = one wheel at a time, Enter = cancel: ").strip()
if choice in ("1", "2"):
    run("up", single=choice == "2")
