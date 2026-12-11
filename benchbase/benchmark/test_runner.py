"""Focused runner regression tests, no performance measurements or native drivers."""
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
import run
import analysis

class RunnerTests(unittest.TestCase):
    def test_cli_and_order_reproducibility(self):
        args=run.parser().parse_args(["--suite","quick"])
        a=run.plan(args)
        self.assertEqual(a,run.plan(args))
        self.assertEqual(len(a),6)
        self.assertEqual({(c['engine'],c['workload']) for c,_ in a},{(e,w) for e in ('sqlite','duckdb') for w in ('oltp','olap','mixed')})

    def test_invalid_inputs(self):
        for field,value in [('scale',0),('duration',-1),('warmup',-1),('seed',-1),('retry_attempts',0),('olap_clients',0),('rate','nan'),('tpcc_weights','1,2')]:
            with self.subTest(field=field), self.assertRaises((ValueError,TypeError)):
                run.validate(dict(run.DEFAULTS,**{field:value}))

    def test_configuration(self):
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)
            c=run.validate(copy.deepcopy(run.DEFAULTS));c.update(engine='sqlite',workload='olap',oltp_clients=3,retry_attempts=1)
            run.make_config(c,path/'database.db',path/'config.xml',Path(__file__).parents[1]/'config/sqlite/chbenchmark_mixed.xml')
            root=ET.parse(path/'config.xml').getroot()
            self.assertIn('case_sensitive_like=true',root.findtext('url'))
            self.assertEqual(root.findtext('retries'),'1')
            self.assertEqual(root.find("works/work/rate[@bench='tpcc']").text,'disabled')
            self.assertEqual(root.find("terminals[@bench='tpcc']").text,'3')

    def test_campaign_routing_and_standalone_tpch(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            templates = Path(__file__).parents[1]/"config/sqlite"
            config = run.validate(dict(run.DEFAULTS, engine="duckdb-sqlite", olap_clients=2,
                                       oltp_rate="20", olap_rate="3"))
            run.make_config(config,path/"database.db",path/"dual.xml",templates/"chbenchmark_mixed.xml")
            root = ET.parse(path/"dual.xml").getroot()
            self.assertEqual(root.findtext("type"), "DUCKDB")
            self.assertIn("sqlite:rw:", root.findtext("url"))
            self.assertTrue(root.findtext("url[@bench='chbenchmark']").startswith("jdbc:duckdb:sqlite:ro:"))
            self.assertEqual(root.findtext("works/work/rate[@bench='tpcc']"), "20")
            self.assertEqual(root.findtext("works/work/rate[@bench='chbenchmark']"), "3")
            self.assertIsNone(run.unsupported(config))
            self.assertIn("SIGBUS",run.unsupported(dict(config, engine="dual")))
            self.assertIn("requires",run.unsupported(dict(config, engine="dual", benchmark="tpcc")))
            config = run.validate(dict(run.DEFAULTS, engine="duckdb-sqlite", benchmark="tpch", scale=.01))
            run.make_config(config,path/"database.db",path/"tpch.xml",templates/"sample_tpch_config.xml")
            root = ET.parse(path/"tpch.xml").getroot()
            self.assertEqual(config["workload"],"olap")
            self.assertEqual(root.findtext("scalefactor"),"0.01")
            self.assertEqual(len(root.findall("transactiontypes/transactiontype")),22)
            self.assertIsNone(root.find("works/work/serial"))
            complete = run.validate(dict(config, tpch_complete=True, duration=60, warmup=15))
            for sweep in (False, True):
                run.make_config(complete,path/"database.db",path/"tpch.xml",
                                templates/"sample_tpch_config.xml",full_sweep=sweep)
                root = ET.parse(path/"tpch.xml").getroot()
                self.assertEqual(root.findtext("works/work/serial"),"true")
                self.assertEqual(root.findtext("works/work/time"),None if sweep else "60")
                self.assertEqual(root.findtext("works/work/warmup"),None if sweep else "15")


    def test_query_result_validation(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            reference, candidate = root/"reference", root/"candidate"
            reference.mkdir()
            candidate.mkdir()
            for query in run.QUERIES:
                run.write_json(reference/f"{query}.json", [[None, "1996", {"number":"12.34"}]])
                run.write_json(candidate/f"{query}.json", [[None, {"number":"1996"}, {"number":"12.34000001"}]])
            run.compare_queries(reference, candidate, root/"report.json")
            run.write_json(candidate/"Q15.json", [[None, {"number":"1996"}, {"number":"13.34"}]])
            with self.assertRaisesRegex(RuntimeError, "Q15"):
                run.compare_queries(reference, candidate, root/"report.json")

    def test_restore_safety_and_independence(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);source=root/'snapshot';source.write_bytes(b'pristine')
            expected=run.sha(source)
            run.restore(source,root/'first',expected)
            (root/'first').write_bytes(b'modified')
            run.restore(source,root/'second',expected)
            self.assertEqual((root/'second').read_bytes(),b'pristine')
            with self.assertRaises(RuntimeError):run.restore(source,root/'second',expected)
            (root/'snapshot-wal').write_bytes(b'pending transaction')
            with self.assertRaises(RuntimeError):run.restore(source,root/'third',expected)
            (root/'snapshot-wal').unlink();source.write_bytes(b'corrupted')
            with self.assertRaises(RuntimeError):run.restore(source,root/'third',expected)

    def test_percentiles_need_observations(self):
        self.assertIsNone(run.latency([])['mean_success_latency_ms'])
        self.assertIsNone(run.latency([1])['p95_success_latency_ms'])
        self.assertAlmostEqual(run.latency(list(range(20)))['p95_success_latency_ms'],18.05)
        self.assertIsNone(run.latency(list(range(20)))['p99_success_latency_ms'])

    def test_failed_runs_are_consolidated(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);case=root/'failure';case.mkdir()
            run.write_json(case/'metadata.json',dict(configuration=run.DEFAULTS,repetition=1,status='FAIL',error='explicit test fixture failure'))
            self.assertEqual(run.consolidate(root),1)
            with (root/'experiments.csv').open() as f: rows=list(csv.DictReader(f))
            self.assertEqual(rows[0]['status'],'FAIL')
            self.assertEqual(rows[0]['error'],'explicit test fixture failure')
            self.assertNotIn('oltp_goodput_operations_s',rows[0])
            self.assertEqual(rows[0]["timed_out"],"False")
            (case/"logs").mkdir()
            run.write_json(case/"logs/execute.process.json",{"timed_out":True})
            run.consolidate(root)
            with (root/"experiments.csv").open() as f:
                self.assertEqual(next(csv.DictReader(f))["timed_out"],"True")


    def test_suite_custom_dimensions(self):
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'suites.json'
            path.write_text(json.dumps({'custom':{'defaults':{'duration':2},'matrix':{'duration':[1,3],'engine':['sqlite','duckdb']}}}))
            args=run.parser().parse_args(['--suite','custom','--suite-file',str(path)])
            self.assertEqual(len(run.plan(args)),4)

    def test_exclusive_lock(self):
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'lock'
            with run.lock(path):
                with self.assertRaises(RuntimeError):
                    with run.lock(path):pass
            self.assertFalse(path.exists())

    def test_collection_separates_success_and_failures(self):
        # Explicit synthetic fixture for parser regression, not benchmark evidence.
        with tempfile.TemporaryDirectory() as name:
            folder=Path(name);(folder/'raw').mkdir();(folder/'logs').mkdir()
            run.write_json(folder/'raw/test.summary.json',{'Elapsed Time (nanoseconds)':2000000000,'Measured Requests':4,'Goodput (requests/second)':1.0})
            fields=['Transaction Name','Latency (microseconds)','Transaction Status']
            run.write_csv(folder/'raw/test.raw.csv',[
                dict(zip(fields,['Payment',1000,'SUCCESS'])),dict(zip(fields,['Payment',9000,'ERROR'])),
                dict(zip(fields,['NewOrder',2000,'USER_ABORTED'])),dict(zip(fields,['Q1',4000,'SUCCESS']))])
            (folder/'logs/execute.stdout.log').write_text('Completed Transactions:\n[100]\nAborted Transactions:\n[1]\nRejected Transactions (Server Retry):\n[2]\nRejected Transactions (Retry Different):\n[0]\nUnexpected SQL Errors:\n[1]\nUnknown Status Transactions:\n')
            result=run.collect(folder,run.DEFAULTS,dict(resource_samples=[],wall_seconds=4))
            self.assertEqual(result['groups']['oltp']['successful_operations'],1)
            self.assertEqual(result['groups']['oltp']['mean_success_latency_ms'],1)
            self.assertEqual(result['groups']['oltp']['terminal_errors'],1)
            self.assertEqual(result['groups']['oltp']['expected_user_aborts'],1)
            self.assertEqual(result['groups']['olap']['goodput_operations_s'],.5)
            self.assertEqual(result['full_run']['success'],100)
            self.assertEqual(result['status'],'PARTIAL')
            self.assertEqual(result['missing_queries'],run.QUERIES[1:])
            self.assertIsNone(result['resources']['sampled_rss_peak_bytes'])

    def test_linux_proc_field_positions(self):
        # /proc stat after the comm field starts at state (field3).
        fields=['S']+['0']*23
        fields[11]='100';fields[12]='50';fields[21]='20'
        text='123 (java worker) '+ ' '.join(fields)
        with patch.object(Path,'read_text',return_value=text), patch.object(run.os,'sysconf',create=True,side_effect=lambda key:100 if key=='SC_CLK_TCK' else 4096):
            self.assertEqual(run.proc_sample(123),(1.5,81920))

    def test_resume_reuses_matching_pass_and_retries_partial(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            campaigns = root/"campaigns"
            directory = campaigns/"smoke"
            output = directory/"results"
            output.mkdir(parents=True)
            run.write_json(campaigns/"latest.json", {"campaign_id":"smoke"})
            config = run.validate(dict(run.DEFAULTS, benchmark="tpcc", repetitions=2))
            env = {"jar_sha256":"same"}
            env_key = run.fingerprint(run.stable_environment(env))[:16]
            entries = [dict(index=i, configuration=config, repetition=i) for i in (1,2)]
            run.write_json(directory/"manifest.json",
                           dict(campaign_id="smoke", environment=env, cases=entries, invocations=[]))
            for i,status in ((1,"PASS"),(2,"PARTIAL")):
                folder = output/f"old-{i}"
                (folder/"raw").mkdir(parents=True)
                for file in ("configuration.xml","integrity-after.json","raw/result.raw.csv"):
                    (folder/file).touch()
                run.write_json(folder/"metadata.json",
                               dict(configuration=config,repetition=i,suite_id="smoke",
                                    status=status,case_index=i,environment_key=env_key))
                run.write_json(folder/"summary.json",
                               dict(measured_seconds=1,execute_wall_seconds=1,sqlite_busy_log_occurrences=0,
                                    resources={},groups={},full_run={},operations=[]))
            args = run.parser().parse_args(["--campaign-root",str(campaigns),"--resume"])
            def retry(runtime, config, repetition, data, output, env, suite_id, **kwargs):
                kwargs["context"].setdefault("attempts", {})[kwargs["case_index"]] = "retried"
                return "PASS"
            with patch.object(run,"preflight",return_value={}), patch.object(run,"experiment",side_effect=retry) as attempt:
                self.assertEqual(run.campaign(None,args,root,[],env),0)
            self.assertEqual(attempt.call_count,1)
            self.assertEqual(attempt.call_args.kwargs["case_index"],2)
            with self.assertRaisesRegex(RuntimeError, "matching image"):
                run.campaign(None,args,root,[],{"jar_sha256":"different"})

    def test_analysis_variability_requires_repetitions(self):
        self.assertEqual(analysis.summarize([2]),(2,None,1))
        mean,sd,n=analysis.summarize([1,3])
        self.assertEqual((mean,n),(2,2))
        self.assertAlmostEqual(sd,2**.5)

    def test_comparison_identity_matches_controls(self):
        c=copy.deepcopy(run.DEFAULTS)
        self.assertEqual(run.config_identity(c),run.config_identity(dict(c,engine='sqlite')))
        self.assertNotEqual(run.config_identity(c,data_digest='a'),run.config_identity(c,data_digest='b'))
        self.assertNotEqual(run.config_identity(c),run.config_identity(dict(c,scale=2)))
        self.assertEqual(run.config_identity(c,across_scales=True),run.config_identity(dict(c,scale=2),across_scales=True))
        with patch.object(run,'PROTOCOL','different-clock-protocol'):
            other=run.config_identity(c)
        self.assertNotEqual(run.config_identity(c),other)

if __name__=='__main__':unittest.main()
