"""Read cumulative package energy using the pinned Windows CodeCarbon EMI reader."""
import argparse
import importlib.metadata
import json
import math
import multiprocessing
import os
import statistics
import sys
import threading
import time

VERSION = "3.3.3"
JOULES_PER_PWH = 3.6e-9


def reader():
    if importlib.metadata.version("codecarbon") != VERSION:
        raise RuntimeError(f"Install codecarbon=={VERSION} on Windows")
    from codecarbon.core.windows_emi import WindowsEMI

    emi = WindowsEMI()
    packages = [(path, index, names[index]) for path, names, selected in emi._devices
                for index in selected if names[index].upper().endswith("_PKG")]
    if len(packages) != 1:
        raise RuntimeError(f"Expected one CPU package channel, found {len(packages)}")
    path, index, name = packages[0]

    def read():
        before = time.time_ns()
        started = time.perf_counter_ns()
        energy, timestamp = emi._snapshot()[(path, index)]
        after = time.time_ns()
        return dict(utc_ns=(before + after) // 2, read_duration_ns=time.perf_counter_ns()-started,
                    energy_pwh=energy, meter_time_100ns=timestamp, channel=name)

    return read


def busy(seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for i in range(10000):
            math.sqrt(i)


def series(read, duration, interval):
    samples = []
    end = time.monotonic() + duration
    while time.monotonic() < end:
        samples.append(read())
        time.sleep(interval)
    if any(b["energy_pwh"] < a["energy_pwh"] or b["meter_time_100ns"] <= a["meter_time_100ns"]
           for a, b in zip(samples, samples[1:])):
        raise RuntimeError("EMI counters went backwards or the meter clock stalled")
    return samples


def probe(read):
    idle = series(read, 5, .25)
    workers = [multiprocessing.Process(target=busy, args=(9,)) for _ in range(2)]
    for worker in workers:
        worker.start()
    try:
        time.sleep(1)
        active = series(read, 5, .25)
    finally:
        for worker in workers:
            worker.join()
    fine = series(read, 2, .02)
    steps = [b["energy_pwh"]-a["energy_pwh"] for a,b in zip(fine,fine[1:])
             if b["energy_pwh"] > a["energy_pwh"]]

    def watts(rows):
        a,b = rows[0],rows[-1]
        return (b["energy_pwh"]-a["energy_pwh"])*JOULES_PER_PWH / (
            (b["meter_time_100ns"]-a["meter_time_100ns"])*1e-7)

    idle_w, active_w = watts(idle), watts(active)
    if not steps or min(idle_w, active_w) <= 0 or active_w <= idle_w:
        raise RuntimeError(f"EMI probe did not distinguish idle ({idle_w:.2f} W) and load ({active_w:.2f} W)")
    print(json.dumps(dict(channel=idle[0]["channel"], idle_w=idle_w, active_w=active_w,
                          minimum_observed_step_j=min(steps)*JOULES_PER_PWH,
                          resolution_poll_seconds=.02, all_samples=idle+active+fine,
                          median_read_ms=statistics.median(s["read_duration_ns"] for s in fine)/1e6)))


def stream(read):
    stop = threading.Event()

    def wait_for_eof():
        while request := os.read(sys.stdin.fileno(), 1):
            if request == b"S":
                print(f"CLOCK_SYNC {time.time_ns()}", file=sys.stderr, flush=True)
        stop.set()

    threading.Thread(target=wait_for_eof, daemon=True).start()
    previous = None
    deadline = time.monotonic()
    while not stop.is_set():
        sample = read()
        if previous is not None and (sample["energy_pwh"] <= previous["energy_pwh"]
                                    or sample["meter_time_100ns"] <= previous["meter_time_100ns"]):
            raise RuntimeError("Package energy or meter time stopped advancing")
        sample["collector_cpu_ns"] = time.process_time_ns()
        print(json.dumps(sample), flush=True)
        previous = sample
        deadline += 1
        stop.wait(max(0, deadline - time.monotonic()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("probe", "stream"))
    args = parser.parse_args()
    (probe if args.mode == "probe" else stream)(reader())
