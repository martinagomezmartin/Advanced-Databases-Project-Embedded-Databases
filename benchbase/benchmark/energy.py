"""Align Windows EMI readings to benchmark phases and calculate package metrics."""
from bisect import bisect_left
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import time

JOULES_PER_PWH = 3.6e-9
MAX_GAP_NS = 2_500_000_000


GRID_UNIT = "gCO2e/kWh"


def has_grid_metadata(record):
    # Reject historical validation fixtures even when reconsolidating archived trials.
    fields = [record.get(k) or "" for k in ("grid_source", "grid_region", "grid_period")]
    return (record.get("grid_unit") == GRID_UNIT and all(x.strip() for x in fields)
            and not re.search(r"\b(synthetic|fixture|dummy|test|mock)\b", " ".join(fields), re.I))


def emissions(joules, intensity):
    return None if joules is None or intensity is None else joules / 3_600_000 * intensity


def settings():
    path = os.environ.get("BENCHMARK_EMI_SAMPLES")
    if not path:
        return None
    intensity = os.environ.get("BENCHMARK_GRID_GCO2E_KWH")
    source = os.environ.get("BENCHMARK_GRID_SOURCE")
    value = float(intensity) if intensity else None
    config = dict(sample_path=path, energy_source="windows_emi_codecarbon_3.3.3",
                energy_scope="cpu_package", grid_gco2e_per_kwh=value, grid_source=source,
                grid_region=os.environ.get("BENCHMARK_GRID_REGION"),
                grid_period=os.environ.get("BENCHMARK_GRID_PERIOD"), grid_unit=GRID_UNIT)
    if value is not None and (not math.isfinite(value) or value < 0 or not has_grid_metadata(config)):
        raise ValueError("Supply finite nonnegative gCO2e/kWh and real BENCHMARK_GRID_SOURCE, "
                         "BENCHMARK_GRID_REGION and BENCHMARK_GRID_PERIOD")
    return config


def read_samples(path, offset):
    with open(path, "rb") as stream:
        if offset:
            stream.seek(offset - 1)
            if stream.read(1) != b"\n":
                stream.readline()
        return [json.loads(line) for line in stream if line.endswith(b"\n")]


def interval(samples, start, end):
    result = dict(start_utc_ns=start, end_utc_ns=end, status="missing_boundary",
                  energy_j=None, average_power_w=None, timing_uncertainty_j=None)
    if start is None or end is None or start >= end:
        return result
    if not samples:
        result["status"] = "missing_samples"
        return result
    times = [s["utc_ns"] for s in samples]
    if any(b <= a for a,b in zip(times,times[1:])):
        result["status"] = "invalid_samples"
        return result
    left, right = bisect_left(times,start), bisect_left(times,end)
    if left == 0 or right >= len(samples):
        return result
    chosen = samples[left-1:right+1]
    result["status"] = "invalid_samples"
    if len({s["channel"] for s in chosen}) != 1:
        return result
    for a,b in zip(chosen,chosen[1:]):
        gap=b["utc_ns"]-a["utc_ns"]
        meter_gap=(b["meter_time_100ns"]-a["meter_time_100ns"])*100
        if not (0 < gap <= MAX_GAP_NS and meter_gap > 0 and abs(gap-meter_gap) <= 200_000_000
                and b["energy_pwh"] >= a["energy_pwh"]):
            return result

    def crossing(index, timestamp):
        a,b = samples[index-1],samples[index]
        width = b["energy_pwh"]-a["energy_pwh"]
        fraction = (timestamp-a["utc_ns"])/(b["utc_ns"]-a["utc_ns"])
        return a["energy_pwh"] - chosen[0]["energy_pwh"] + width*fraction, width

    first, first_width = crossing(left,start)
    last, last_width = crossing(right,end)
    joules=(last-first)*JOULES_PER_PWH
    if joules <= 0:
        return result
    result.update(status="measured_interpolated", energy_j=joules,
                  average_power_w=joules/((end-start)/1e9),
                  timing_uncertainty_j=(first_width+last_width)*JOULES_PER_PWH,
                  max_sample_gap_s=max(b["utc_ns"]-a["utc_ns"] for a,b in zip(chosen,chosen[1:]))/1e9)
    return result


def summarize(config, offset, log, start, end, sweep):
    phases = {}
    for name,value in re.findall(r"ENERGY_PHASE (\w+) (\S+)", Path(log).read_text(encoding="utf-8", errors="replace")):
        phases[name] = int(dt.datetime.fromisoformat(value.replace("Z","+00:00")).timestamp()*1e9)
    windows = ({"sweep": (start,end)} if sweep else {
        "execution": (start,end), "startup": (start,phases.get("warmup")),
        "warmup": (phases.get("warmup"),phases.get("measurement")),
        "measurement": (phases.get("measurement"),phases.get("drain")),
        "drain": (phases.get("drain"),end)})
    result = {k:v for k,v in config.items() if k != "sample_path"}
    result["sample_file"] = Path(config["sample_path"]).name
    result["sample_offset"] = offset
    clock_offset=int(os.environ.get("BENCHMARK_EMI_CLOCK_OFFSET_NS", "0"))
    result["clock_offset_ns"] = clock_offset
    result["clock_alignment_bound_ns"] = int(os.environ.get("BENCHMARK_EMI_CLOCK_BOUND_NS", "0")) or None
    try:
        until=time.monotonic()+1.6
        while True:
            samples=read_samples(config["sample_path"],offset)
            for sample in samples:
                sample["utc_ns"] += clock_offset
            if (samples and samples[-1]["utc_ns"] >= end) or time.monotonic() >= until:
                break
            time.sleep(.1)
    except (OSError,ValueError) as exc:
        samples=[]
        result["error"]=str(exc)
    result["channel"] = samples[0]["channel"] if samples else None
    result["phases"]={name:interval(samples,*bounds) for name,bounds in windows.items()}
    for phase in result["phases"].values():
        joules=phase["energy_j"]
        intensity=config["grid_gco2e_per_kwh"]
        phase["estimated_gco2e"]=emissions(joules, intensity)
    return result


def csv_fields(record, phase, prefix=""):
    values = record["phases"][phase]
    intensity = record["grid_gco2e_per_kwh"] if has_grid_metadata(record) else None
    return {prefix+k:v for k,v in {
        "energy_status":values["status"], "energy_source":record["energy_source"],
        "energy_scope":record["energy_scope"], "energy_channel":record["channel"],
        "energy_j":values["energy_j"], "average_package_power_w":values["average_power_w"],
        "energy_timing_uncertainty_j":values["timing_uncertainty_j"],
        "energy_clock_alignment_bound_ns":record.get("clock_alignment_bound_ns"),
        "energy_start_utc_ns":values["start_utc_ns"], "energy_end_utc_ns":values["end_utc_ns"],
        "estimated_gco2e":emissions(values["energy_j"], intensity), "grid_gco2e_per_kwh":intensity,
        "grid_unit":record.get("grid_unit"), "grid_region":record.get("grid_region"),
        "grid_period":record.get("grid_period"),
        "grid_source":record["grid_source"]}.items()}
