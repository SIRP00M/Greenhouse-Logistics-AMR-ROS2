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
    """A ROS node subprocess; stdout+stderr captured for evidence."""
    def __init__(self, args, log_path=None):
        self.log = open(log_path, "wb") if log_path else subprocess.DEVNULL
        self.p = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def alive(self):
        return self.p.poll() is None

    def interrupt(self, timeout=5, sig=signal.SIGINT):
        if self.alive():
            os.killpg(self.p.pid, sig)
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(self.p.pid, signal.SIGKILL)
            return None

    def kill(self):
        if self.alive():
            os.killpg(self.p.pid, signal.SIGKILL)
            self.p.wait()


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

    def close(self):
        self.ex.shutdown()
        self.node.destroy_node()
