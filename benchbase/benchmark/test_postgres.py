"""Campaign-level regression tests. No Docker or benchmark execution."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

import analysis
import pgserver
import run


class BaselineTests(unittest.TestCase):
    def test_standard_plan(self):
        def plan():
            result = subprocess.check_output(["bash", str(run.HERE.parents[1]/"run.sh"), "dry-run"], text=True)
            return json.loads(result.split("\n", 2)[2])
        rows = plan()
        self.assertEqual(rows, plan())
        self.assertEqual(len(rows), 660)
        self.assertEqual(len({r["trial_id"] for r in rows}), 660)
        self.assertFalse(any(r["unsupported"] for r in rows))
        groups = {}
        for row in rows:
            config = row["configuration"].copy()
            engine = config.pop("engine")
            groups.setdefault(engine, []).append((json.dumps(config,sort_keys=True),row["repetition"]))
        self.assertEqual(set(groups), {"sqlite","duckdb","duckdb-sqlite","postgres"})
        for group in groups.values():
            self.assertEqual(len(set(group)), 165)
            self.assertEqual(Counter(group), Counter(groups["postgres"]))

    def test_postgres_config(self):
        for benchmark, workload in [("tpcc","oltp"),("tpch","olap"),("ch","mixed"),
                                    ("ch","olap"),("ch","oltp")]:
            c = run.validate(dict(run.DEFAULTS, engine="postgres", benchmark=benchmark, workload=workload))
            template = "chbenchmark_mixed.xml" if benchmark == "ch" else f"sample_{benchmark}_config.xml"
            with tempfile.TemporaryDirectory() as name:
                path = Path(name)/"config.xml"
                run.make_config(c,None,path,run.HERE.parent/"config/sqlite"/template)
                root = ET.parse(path).getroot()
                self.assertEqual(root.findtext("driver"),"org.postgresql.Driver")
                self.assertEqual(root.findtext("type"),"POSTGRES")
                self.assertEqual(root.findtext("isolation"),"TRANSACTION_REPEATABLE_READ")
                self.assertEqual(root.findtext("url"),pgserver.url(read_only=workload=="olap"))
        self.assertEqual(analysis.engine_label("postgres"),"PostgreSQL (baseline)")

    def test_budget(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for key, value in {"cpu.max":"200000 100000","memory.max":str(4*1024**3),
                               "memory.swap.max":"0","cpu.stat":"usage_usec 1250000",
                               "memory.current":"1024"}.items():
                (root/key).write_text(value)
            run.validate_limits(root)
            self.assertEqual(run.cgroup_sample(root),(1.25,1024))
            for key in ["cpu.max","memory.max","memory.swap.max"]:
                original = (root/key).read_text()
                (root/key).write_text("max 100000" if key=="cpu.max" else "max")
                with self.assertRaises(RuntimeError):
                    run.validate_limits(root)
                (root/key).write_text(original)

    def test_clone_cleanup_on_interrupt(self):
        pg = pgserver.Cluster.__new__(pgserver.Cluster)
        pg.template = "canonical_123"
        pg.sql = Mock()
        with self.assertRaises(KeyboardInterrupt):
            with pg.clone():
                raise KeyboardInterrupt
        self.assertEqual(pg.sql.call_args_list[1].args[0],"CREATE DATABASE trial TEMPLATE canonical_123")
        pg.sql.assert_called_with("DROP DATABASE trial WITH (FORCE)")
