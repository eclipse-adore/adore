#!/usr/bin/env python3
# ********************************************************************************
# Copyright (c) 2026 Contributors to the Eclipse Foundation
#
# See the NOTICE file(s) distributed with this work for additional
# information regarding copyright ownership.
#
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# https://www.eclipse.org/legal/epl-2.0
#
# SPDX-License-Identifier: EPL-2.0
# ********************************************************************************
"""Print the rate of one topic from a ros2_pulse log, in the format of `ros2 topic hz`.

Used by ros_topic_benchmark.sh with ROS_BENCHMARK_SOURCE=ros2_pulse. Every process of the
scenario appends one JSON object per window to the log:

    average rate  the publish rate, averaged over the windows
    min, max      shortest and longest gap between two messages, as received by a subscriber
    std dev       standard deviation of those gaps

The gaps are measured inside the nodes that subscribe to the topic. With more than one of them,
the one with the largest max - min is reported.
"""

import argparse
import json
import math
import sys
import time


def parse(line, topic):
    """Return (nodes, window_s, topic entry) of one log line, or None if it has no use here."""
    try:
        record = json.loads(line)
        if record.get("partial"):
            return None  # first and last window of a process, its rate is not the steady one
        entry = next((t for t in record["topics"] if t["topic"] == topic), None)
        return (tuple(record["nodes"]), record["window_s"], entry) if entry else None
    except (ValueError, KeyError, TypeError):
        return None


def publish_rate(entry):
    return max(entry.get("pub_inter_hz", 0.0), entry.get("pub_intra_hz", 0.0))


def summarize(records):
    """Return (rate, min, max, std dev, messages), the times in seconds, or None."""
    published, duration, receivers = 0.0, 0.0, {}
    for nodes, window_s, entry in records:
        rate = publish_rate(entry)
        if rate > 0:
            published += rate * window_s
            duration += window_s
        if "recv_min_dt_ms" in entry and "recv_max_dt_ms" in entry:
            receivers.setdefault(nodes, []).append(entry)
    if not duration or not receivers:
        return None

    def spread(entries):
        return (max(e["recv_max_dt_ms"] for e in entries) -
                min(e["recv_min_dt_ms"] for e in entries))

    worst = max(receivers.values(), key=spread)
    variance = sum(e.get("recv_stddev_dt_ms", 0.0) ** 2 for e in worst) / len(worst)
    return (published / duration,
            min(e["recv_min_dt_ms"] for e in worst) / 1e3,
            max(e["recv_max_dt_ms"] for e in worst) / 1e3,
            math.sqrt(variance) / 1e3,
            round(published))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log")
    parser.add_argument("topic")
    parser.add_argument("--duration", type=float, default=10.0, help="seconds to measure")
    parser.add_argument("--timeout", type=float, default=30.0,
                        help="seconds to wait for the first message")
    args = parser.parse_args()

    records = []
    deadline = time.monotonic() + args.timeout
    started = False
    with open(args.log, encoding="utf-8") as log:
        log.seek(0, 2)  # only windows written from now on
        pending = ""
        while time.monotonic() < deadline:
            chunk = log.readline()
            if not chunk:
                time.sleep(0.1)
                continue
            pending += chunk
            if not pending.endswith("\n"):
                continue
            parsed, pending = parse(pending, args.topic), ""
            if not parsed:
                continue
            if not started and publish_rate(parsed[2]) > 0:
                started = True
                deadline = time.monotonic() + args.duration
            if started:
                records.append(parsed)

    if not started:
        print(f"{args.topic} was not published within {args.timeout:g} s", file=sys.stderr)
        return 1
    result = summarize(records)
    if result is None:
        print(f"no node of the scenario received {args.topic}, so there are no message "
              "intervals to check", file=sys.stderr)
        return 1
    rate, low, high, std_dev, count = result
    print(f"average rate: {rate:.3f}")
    print(f"\tmin: {low:.3f}s max: {high:.3f}s std dev: {std_dev:.5f}s window: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
