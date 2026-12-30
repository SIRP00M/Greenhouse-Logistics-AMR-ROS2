"""ROS test plumbing: process launcher + subscriber collector. Requires the AMR env (run via run_wsl.sh)."""
import os, signal, subprocess, threading, time
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node


def wait_for(pred, timeout=5.0, step=0.02):
    t = time.monotonic() + timeout
    while time.monotonic() < t:
        if pred():
            return True
        time.sleep(step)
    return False


class Proc:
    """A ROS node subprocess in its own session/process group; stdout+stderr captured for evidence.

    After interrupt()/kill(): `rc` (None if it had to be SIGKILLed), `forced` (SIGKILL was needed because it did not
    exit in time) and `leaked` (the group outlived the `ros2 run` wrapper) describe how it ended. They are set once and
    never reset, so a repeated interrupt()/kill() cannot hide an earlier leak or forced termination.
    """
    def __init__(self, args, log_path=None):
        self.log = open(log_path, "wb") if log_path else subprocess.DEVNULL
        self.rc, self.forced, self.leaked, self._done = None, False, False, False
        try:
            self.p = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        except BaseException:
            self._close_log(); raise

    def alive(self):
        return self.p.poll() is None

    def _group_alive(self):
        try:
            os.killpg(self.p.pid, 0)
            return True
        except ProcessLookupError:
            return False

    def _kill_group(self):
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _close_log(self):
        if hasattr(self.log, "close"):
            self.log.close()

    def _finish(self, rc, forced):
        """Reap wrapper + whole group, record the outcome once, close the log handle."""
        self.p.wait()                                           # reap the wrapper (no zombie)
        deadline = time.monotonic() + 3
        while self._group_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.leaked = self._group_alive()                       # the wrapper exited but a child of the group did not
        if self.leaked:
            self._kill_group()
            deadline = time.monotonic() + 3
            while self._group_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
        self.forced, self.rc, self._done = forced, (None if forced else rc), True
        self._close_log()

    def interrupt(self, timeout=5, sig=signal.SIGINT):
        """Signal the group and wait. Idempotent: later calls signal nothing (the pid may be reused) and return the first result."""
        if self._done:
            return self.rc
        if self.alive():
            try:
                os.killpg(self.p.pid, sig)
            except ProcessLookupError:
                pass
        forced = False
        try:
            rc = self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self._kill_group(); rc, forced = None, True
        self._finish(rc, forced)
        return self.rc

    def kill(self):
        if self._done:
            return
        self._kill_group()
        self._finish(None, True)


def stop_all(*procs):
    """Interrupt every process even if one fails, then fail loudly if any group leaked. Use in `finally`."""
    errs = []
    for p in procs:
        try:
            p.interrupt()
        except Exception as e:                                   # keep stopping the rest
            errs.append(repr(e))
    assert not errs, f"error while stopping processes: {errs}"
    leaked = [p.p.args for p in procs if p.leaked]
    assert not leaked, f"node process group outlived its wrapper: {leaked}"


class Bench:
    """rclpy node + executor thread with recording subscribers and publishers."""
    def __init__(self, name="amr_testbench"):
        if not rclpy.ok():
            rclpy.init()
        self.node = Node(name)
        self.msgs = {}
        self.pubs = {}
        self.ex = SingleThreadedExecutor()
        self.ex.add_node(self.node)
        self.th = threading.Thread(target=self.ex.spin, daemon=True)
        self.th.start()

    def record(self, msg_type, topic, qos=10):
        self.msgs[topic] = []
        self.node.create_subscription(msg_type, topic, lambda m, t=topic: self.msgs[t].append((time.monotonic(), m)), qos)

    def pub(self, msg_type, topic, qos=10):
        self.pubs[topic] = self.node.create_publisher(msg_type, topic, qos)
        return self.pubs[topic]

    def last(self, topic):
        return self.msgs[topic][-1][1] if self.msgs[topic] else None

    def since(self, topic, t0):
        return [m for t, m in self.msgs.get(topic, []) if t >= t0]

    def wait_subscribers(self, pub, timeout=20):
        return wait_for(lambda: pub.get_subscription_count() >= 1, timeout)

    def wait_publishers(self, topic, n=1, timeout=20):
        return wait_for(lambda: self.node.count_publishers(topic) >= n, timeout)

    def wait_new(self, topic, t0, n=1, timeout=10):
        return wait_for(lambda: len(self.since(topic, t0)) >= n, timeout)

    def close(self):
        self.ex.shutdown()
        self.node.destroy_node()
