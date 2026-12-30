# flake8: noqa
"""
Shared node lifecycle helper.

Send the safe-stop command BEFORE the ROS context becomes invalid.

Why: with rclpy's default signal handling, SIGINT/SIGTERM shut the context down first, so a
`finally: node.stop()` publish raises RCLError ("publisher's context is invalid") and no zero
command is delivered (Phase 1 defect K4). Here the signal handler only sets a flag; the node keeps a
valid context while the stop command is published (and flushed), then the context is shut down.
"""

import signal
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.signals import SignalHandlerOptions


def run_node(
    node_factory,
    stop_fn=None,
    args=None,
    spin_timeout=0.05,
    stop_repeats=3,
    flush_seconds=0.1,
):
    """
    Create the node with `node_factory()`, spin until SIGINT/SIGTERM, then stop safely.

    stop_fn(node) is called `stop_repeats` times while the context is still valid, followed by a
    short flush so the DDS layer can transmit the messages. Exceptions from the node factory or
    from spinning propagate after cleanup.
    """
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)

    shutdown_requested = threading.Event()

    def _request_shutdown(signum, frame):
        shutdown_requested.set()

    previous = {
        sig: signal.signal(sig, _request_shutdown)
        for sig in (signal.SIGINT, signal.SIGTERM)
    }

    node = None
    executor = None

    try:
        node = node_factory()
        executor = SingleThreadedExecutor()
        executor.add_node(node)

        while rclpy.ok() and not shutdown_requested.is_set():
            executor.spin_once(timeout_sec=spin_timeout)

    finally:
        if node is not None:
            if stop_fn is not None and rclpy.ok():
                for _ in range(stop_repeats):
                    try:
                        stop_fn(node)
                    except Exception as error:  # never block shutdown
                        node.get_logger().error(
                            f"Safe-stop publish failed: {error}"
                        )
                        break
                    time.sleep(0.01)
                time.sleep(flush_seconds)

            if executor is not None:
                executor.shutdown()

            node.destroy_node()

        rclpy.try_shutdown()

        for sig, handler in previous.items():
            signal.signal(sig, handler)
