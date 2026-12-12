"""Small synthetic cases for consolidation. No benchmark or EMI device required."""
import csv
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import energy
import run


class IndexPolicy(unittest.TestCase):
    def test_tpch_logical_access_paths(self):
        ddl = run.HERE.parent / "src/main/resources/benchmarks/tpch/ddl-generic.sql"
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(ddl.read_text())
        indexes = {}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            self.assertFalse(db.execute(f"PRAGMA foreign_key_list({table})").fetchall())
            self.assertFalse(any(c[5] for c in db.execute(f"PRAGMA table_info({table})")))
            for _, name, unique, *_ in db.execute(f"PRAGMA index_list({table})"):
                self.assertFalse(unique)
                indexes[name] = (table, [c[2] for c in db.execute(f"PRAGMA index_info({name})")])
        self.assertEqual(indexes, {
            "lineitem_orderkey_idx": ("lineitem", ["l_orderkey"]),
            "lineitem_partsupp_idx": ("lineitem", ["l_partkey", "l_suppkey"]),
            "orders_custkey_idx": ("orders", ["o_custkey"]),
            "partsupp_partkey_idx": ("partsupp", ["ps_partkey"]),
        })


class Outcomes(unittest.TestCase):
    def test_denominators(self):
        counts = dict(measured_operations=10, successful_operations=5, terminal_errors=3,
                      expected_user_aborts=1, concurrency_errors=1, timeouts=2, other_errors=0,
                      unknown_outcomes=1)
        self.assertEqual(run.rates(counts, "oltp"), dict(success_rate_pct=50,
                         terminal_error_rate_pct=30, expected_abort_rate_pct=10,
                         concurrency_error_rate_pct=10, sql_timeout_rate_pct=20, other_error_rate_pct=0))
        self.assertNotIn("expected_abort_rate_pct", run.rates(counts, "olap"))
        self.assertEqual(run.rates(dict(counts, successful_operations=0), "olap")["success_rate_pct"], 0)
        self.assertIsNone(run.rates(dict(measured_operations=0), "oltp")["success_rate_pct"])

    def test_coverage(self):
        row = dict(workload="olap")
        summary = dict(groups={}, tpch_sweep_completed=22, operations=[
            dict(kind="olap", successful_operations=n) for n in (0, 6, 2)])
        run.add_outcomes(row, summary)
        self.assertEqual(row["olap_distinct_queries"], 2)
        self.assertAlmostEqual(row["olap_coverage_pct"], 200/22)
        self.assertEqual(row["tpch_sweep_coverage_pct"], 100)
        run.add_outcomes(row, dict(summary, operations=[]))
        self.assertEqual(row["olap_coverage_pct"], 0)


class Interference(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def trial(self, mode, rate, latency=None, status="PASS", env="host", digest="data",
              case=None, **controls):
        index = len(list(self.root.iterdir())) + 1
        path = self.root / f"{index:03}"
        path.mkdir()
        config = dict(run.DEFAULTS, workload=mode, **controls)
        run.write_json(path/"metadata.json", dict(configuration=config, repetition=index,
                       status=status, configuration_key=run.config_identity(config),
                       environment_key=env, case_index=case or index,
                       snapshot=dict(integrity=dict(logicalSha256=digest))))
        operation = dict(name="Q1", kind="olap", measured_operations=1,
                         successful_operations=int(latency is not None), mean_success_latency_ms=latency)
        group = dict(measured_operations=10, goodput_operations_s=rate)
        run.write_json(path/"summary.json", dict(groups=dict(oltp=group, olap=group),
                       operations=[operation], measured_seconds=60.3, execute_wall_seconds=80,
                       sqlite_busy_log_occurrences=0, resources={}, full_run={}))

    def results(self):
        run.consolidate(self.root)
        with (self.root/"interference.csv").open() as f:
            return {(r["component"], r["query"], r["oltp_clients"]): r for r in csv.DictReader(f)}

    def test_ratio_of_means_and_isolated_analytical_reuse(self):
        self.trial("oltp", 10)
        self.trial("oltp", 30)
        self.trial("olap", 4, 10)
        self.trial("mixed", 10, 15)
        self.trial("mixed", 0, status="PARTIAL")
        self.trial("mixed", 4, 5, oltp_clients=8)
        rows = self.results()
        self.assertEqual(float(rows["oltp","","1"]["interference_pct"]), 75)
        self.assertEqual(float(rows["olap","","1"]["interference_pct"]), -25)
        self.assertEqual(rows["olap","Q1","1"]["mixed_n"], "1")
        self.assertEqual(float(rows["olap","Q1","1"]["latency_inflation_pct"]), 50)
        self.assertEqual(float(rows["olap","Q1","8"]["latency_inflation_pct"]), -50)
        self.assertEqual(rows["oltp","","8"]["interference_pct"], "")
        self.assertEqual(rows["olap","Q2","1"]["latency_inflation_pct"], "")

    def test_incompatible_missing_zero_and_superseded(self):
        for mismatch in (dict(duration=90), dict(warmup=2), dict(engine="sqlite"), dict(scale=2),
                         dict(seed=9), dict(env="other"), dict(digest="other"), dict(oltp_clients=2),
                         dict(oltp_rate=50), dict(status="FAIL"), dict(query_weights=[1]*22)):
            self.trial("oltp", 50, **mismatch)
        self.trial("oltp", 80, status="PARTIAL", case=100)
        self.trial("oltp", 10, case=100)
        self.trial("olap", 0)
        self.trial("mixed", 0)
        rows = self.results()
        self.assertEqual(rows["oltp","","1"]["isolated_n"], "1")
        self.assertEqual(float(rows["oltp","","1"]["interference_pct"]), 100)
        self.assertEqual(rows["olap","","1"]["interference_pct"], "")


class Carbon(unittest.TestCase):
    def test_missing_and_conversion(self):
        self.assertEqual(energy.emissions(1800000, 120), 60)
        self.assertIsNone(energy.emissions(None, 120))
        self.assertIsNone(energy.emissions(12, None))

    def test_metadata_and_fixture_rejection(self):
        with patch.dict(os.environ, {"BENCHMARK_EMI_SAMPLES":"samples"}, clear=True):
            self.assertIsNone(energy.settings()["grid_gco2e_per_kwh"])
            os.environ.update(BENCHMARK_GRID_GCO2E_KWH="120", BENCHMARK_GRID_SOURCE="Publisher")
            with self.assertRaises(ValueError):
                energy.settings()
            os.environ.update(BENCHMARK_GRID_REGION="BE", BENCHMARK_GRID_PERIOD="2025")
            record = energy.settings()
            self.assertEqual(record["grid_unit"], "gCO2e/kWh")
            record.update(channel="pkg", phases=dict(measurement=energy.interval([], None, None)))
            record["phases"]["measurement"]["energy_j"] = 1800000
            self.assertEqual(energy.csv_fields(record, "measurement")["estimated_gco2e"], 60)
            os.environ["BENCHMARK_GRID_SOURCE"] = record["grid_source"] = "Validation fixture only"
            with self.assertRaises(ValueError):
                energy.settings()
            self.assertIsNone(energy.csv_fields(record, "measurement")["estimated_gco2e"])
