"""Sequential, persistent CH-benCHmark experiments. Python standard library only."""
import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import itertools
import json
import math
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULTS = dict(engine="duckdb", workload="mixed", scale=1, duration=60, warmup=10,
                repetitions=1, oltp_clients=1, olap_clients=1, rate="unlimited", seed=42,
                retry_attempts=1, tpcc_weights=[45, 43, 4, 4, 4], query_weights=[3, 2, 3, 2]+[5]*18)
TRANSACTIONS = ["NewOrder", "Payment", "OrderStatus", "Delivery", "StockLevel"]
QUERIES = [f"Q{i}" for i in range(1, 23)]
PROTOCOL = "canonical-v2-typed-floats-like-sensitive-nullif-delivery-decimal"

def write_json(path, data):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()

def unique_id():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12]

def weights(value, length):
    if isinstance(value, str):
        value = value.split(",")
    value = [float(x) for x in value]
    if len(value) != length or any(not math.isfinite(x) or x < 0 for x in value) or sum(value) <= 0:
        raise ValueError(f"weights require {length} finite nonnegative numbers with a positive sum")
    if not math.isclose(sum(value), 100):
        raise ValueError("BenchBase weights must sum to 100")
    return value

def validate(c):
    unknown = set(c) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown experiment fields: {sorted(unknown)}")
    if c["engine"] not in ("sqlite", "duckdb") or c["workload"] not in ("oltp", "olap", "mixed"):
        raise ValueError("engine must be sqlite/duckdb; workload must be oltp/olap/mixed")
    for key in ("scale", "duration", "repetitions", "oltp_clients", "olap_clients", "retry_attempts"):
        if type(c[key]) is not int or c[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    if type(c["warmup"]) is not int or c["warmup"] < 0:
        raise ValueError("warmup must be a nonnegative integer")
    if type(c["seed"]) is not int or not 0 <= c["seed"] <= 2147483647:
        raise ValueError("seed must be an integer in 0..2147483647")
    if c["olap_clients"] != 1:
        raise ValueError("olap_clients must be 1: Q15 uses a shared view; vary OLTP concurrency instead")
    rate = str(c["rate"]).lower()
    if rate != "unlimited" and (not rate.isdigit() or int(rate) < 1):
        raise ValueError("rate must be unlimited or a positive integer (per active workload)")
    c["rate"] = rate
    c["tpcc_weights"] = weights(c["tpcc_weights"], 5)
    c["query_weights"] = weights(c["query_weights"], 22)
    return c

def plan(args):
    overrides = {k: getattr(args, k) for k in DEFAULTS if getattr(args, k, None) is not None}
    if args.suite:
        suites = load_json(args.suite_file)
        if args.suite not in suites:
            raise ValueError(f"Unknown suite {args.suite!r}; available: {', '.join(suites)}")
        suite = suites[args.suite]
        if set(suite) - {"defaults", "matrix", "order_seed"}:
            raise ValueError("Suite fields are defaults, matrix, order_seed")
        matrix = suite.get("matrix", {})
        if any(not isinstance(v, list) or not v for v in matrix.values()):
            raise ValueError("Every suite matrix field needs a nonempty list")
        configurations = [{**DEFAULTS, **suite.get("defaults", {}), **dict(zip(matrix, values))}
                          for values in itertools.product(*matrix.values())]
        for c in configurations:
            c.update(overrides)
        order_seed = suite.get("order_seed", 42)
    else:
        configurations = [dict(DEFAULTS, **overrides)]
        order_seed = overrides.get("seed", 42)
    # CLI override can collapse matrix dimensions; don't silently repeat duplicates.
    configurations = list({json.dumps(validate(c), sort_keys=True): c for c in configurations}.values())
    cases = []
    rng = random.Random(order_seed)
    for rep in range(1, max(c["repetitions"] for c in configurations) + 1):
        block = [(c.copy(), rep) for c in configurations if rep <= c["repetitions"]]
        rng.shuffle(block)
        cases.extend(block)
    return cases

def make_config(c, database, path, template):
    root = ET.parse(template).getroot()
    def set_value(name, value, bench=None):
        attr = {} if bench is None else {"bench": bench}
        matches = [e for e in root.findall(name) if e.attrib == attr]
        node = matches[0] if matches else ET.SubElement(root, name, attr)
        node.text = str(value)
    engine = c["engine"]
    set_value("type", engine.upper())
    set_value("driver", "org.sqlite.JDBC" if engine == "sqlite" else "org.duckdb.DuckDBDriver")
    url = jdbc(engine, database)
    set_value("url", url)
    set_value("isolation", "TRANSACTION_SERIALIZABLE" if engine == "sqlite" else "TRANSACTION_REPEATABLE_READ")
    for key, value in [("scalefactor", c["scale"]), ("randomSeed", c["seed"]), ("loaderThreads", 1),
                       ("batchsize", 128), ("retries", c["retry_attempts"]), ("terminals", 1)]:
        set_value(key, value)
    set_value("terminals", c["oltp_clients"], "tpcc")
    set_value("terminals", c["olap_clients"], "chbenchmark")
    work = root.find("works/work")
    for rate in list(work.findall("rate")):
        work.remove(rate)
    ET.SubElement(work, "rate").text = c["rate"]
    if c["workload"] != "mixed":
        ET.SubElement(work, "rate", {"bench": "chbenchmark" if c["workload"] == "oltp" else "tpcc"}).text = "disabled"
    work.find("time").text = str(c["duration"])
    work.find("warmup").text = str(c["warmup"])
    for node in work.findall("weights"):
        key = "tpcc_weights" if node.get("bench") == "tpcc" else "query_weights"
        node.text = ",".join(str(x) for x in c[key])
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return url

def jdbc(engine, path):
    url = "jdbc:" + engine + ":" + Path(path).resolve().as_posix()
    if engine == "sqlite":
        url += "?foreign_keys=on&date_class=TEXT&case_sensitive_like=true&busy_timeout=3000"
    return url

def sidecars(path):
    return [Path(str(path)+suffix) for suffix in ("-wal", "-shm", "-journal", ".wal")]

def check_quiescent(path):
    pending = [str(p) for p in sidecars(path) if p.exists() and p.stat().st_size]
    if pending:
        raise RuntimeError(f"Refusing snapshot/copy with nonempty journal/WAL state: {pending}")

def restore(source, dest, expected):
    check_quiescent(source)
    if Path(dest).exists() or any(p.exists() for p in sidecars(dest)):
        raise RuntimeError(f"Refusing to overwrite database: {dest}")
    if sha(source) != expected:
        raise RuntimeError(f"Snapshot hash mismatch: {source}; preserved, not repaired/overwritten")
    shutil.copyfile(source, dest)
    if sha(dest) != expected:
        raise RuntimeError("Restored database hash mismatch")

@contextlib.contextmanager
def lock(path):
    path = Path(path)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise RuntimeError(f"Runner lock exists: {path}. Check for an active run before removing a stale lock.") from None
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"pid": os.getpid(), "host": platform.node(), "started": unique_id()}))
        yield
    finally:
        path.unlink()

def proc_sample(pid):
    """Linux process CPU seconds and RSS bytes. Missing support stays None."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        cpu = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
        rss = int(stat[21]) * os.sysconf("SC_PAGE_SIZE")
        return cpu, rss
    except (OSError, ValueError, IndexError, AttributeError):
        return None, None

def invoke(command, directory, label, cwd, timeout=3600, sample=False, database=None):
    directory = Path(directory)
    logs = directory / "logs"
    logs.mkdir(exist_ok=True)
    write_json(logs / (label + ".command.json"), {"argv": command, "cwd": str(cwd), "timeout_seconds": timeout})
    started = time.monotonic()
    samples = []
    timed_out = False
    with (logs/(label+".stdout.log")).open("w", encoding="utf-8") as out, (logs/(label+".stderr.log")).open("w", encoding="utf-8") as err:
        process = subprocess.Popen(command, cwd=cwd, stdout=out, stderr=err)
        try:
            previous = (0., 0.)
            while process.poll() is None:
                now = time.monotonic() - started
                if now > timeout:
                    timed_out = True
                    process.kill()
                    break
                if sample:
                    cpu, rss = proc_sample(process.pid)
                    percent = None if cpu is None else 100 * (cpu-previous[1]) / max(now-previous[0], 1e-9)
                    if cpu is not None:
                        previous = now, cpu
                    row = dict(elapsed_s=now, cpu_seconds=cpu, cpu_percent_one_core=percent, rss_bytes=rss)
                    if database:
                        row.update(storage_sizes(database))
                    samples.append(row)
                time.sleep(.5)
            code = process.wait()
        except BaseException:
            process.kill()
            process.wait()
            raise
    result = dict(exit_code=code, timed_out=timed_out, wall_seconds=time.monotonic()-started,
                  command=command, resource_samples=samples)
    write_json(logs/(label+".process.json"), result)
    if code != 0 or timed_out:
        raise RuntimeError(f"{label} failed (exit {code}, timeout {timed_out}); see {logs}")
    return result

def storage_sizes(database):
    database = Path(database)
    return dict(database_bytes=database.stat().st_size if database.exists() else None,
                journal_wal_bytes=sum(p.stat().st_size for p in sidecars(database) if p.exists()))

def environment(app, java):
    def content(path):
        try: return Path(path).read_text().strip()
        except OSError: return None
    cpuinfo=content("/proc/cpuinfo")
    memoryinfo=content("/proc/meminfo")
    cpu_model=sorted({line.strip() for line in (cpuinfo or "").splitlines()
                      if line.split(':',1)[0].strip().lower() in ('model name','vendor_id','cpu implementer','cpu architecture','hardware')})
    memory_total=re.search(r'^MemTotal:\s+(\d+)\s+kB',memoryinfo or '',re.MULTILINE)
    return dict(platform=platform.platform(), machine=platform.machine(), logical_cpus=os.cpu_count(),
                processor=platform.processor(),cpu_model=cpu_model,physical_memory_bytes=int(memory_total.group(1))*1024 if memory_total else None,
                cpuinfo=cpuinfo, memoryinfo=memoryinfo,
                cgroup_cpu_max=content("/sys/fs/cgroup/cpu.max"), cgroup_memory_max=content("/sys/fs/cgroup/memory.max"),
                cgroup_v1_cpu_quota=content("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
                cgroup_v1_memory_limit=content("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
                requested_cpus=os.environ.get("BENCHMARK_CPUS"), requested_memory=os.environ.get("BENCHMARK_MEMORY"),
                java_version=subprocess.run([java,"-version"],capture_output=True,text=True,check=True).stderr.strip(),
                python_version=platform.python_version(), source_revision=content(app/"source-revision.txt"),
                source_manifest_sha256=sha(app/"source-sha256.txt") if (app/"source-sha256.txt").exists() else None,
                jar_sha256=sha(app/"benchbase.jar"),
                dependencies={p.name:sha(p) for p in sorted((app/"lib").glob("*.jar"))},
                container=Path("/.dockerenv").exists(), resource_scope="Whole Java process, including startup/warmup/drain; Linux /proc sampling every 0.5s")

def config_identity(config, across_scales=False, data_digest=None):
    excluded={'engine','repetitions'} | ({'scale'} if across_scales else set())
    identity=dict(configuration={k:v for k,v in config.items() if k not in excluded},data_protocol=PROTOCOL)
    if data_digest and not across_scales:identity['logical_data_sha256']=data_digest
    return hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:16]

class Runtime:
    def __init__(self, app, java):
        self.app = Path(app).resolve()
        self.java = java
        self.cp = os.pathsep.join(str(self.app/p) for p in ("classes", "benchbase.jar", "lib/*"))
        self.base = [java, "-Xms128m", "-Xmx512m", "-Duser.language=en", "-Duser.country=US", "-Duser.timezone=UTC", "-cp", self.cp]
        self.template = self.app/"config-template.xml"
        if not (self.app/"benchbase.jar").is_file() or not self.template.is_file() or not (self.app/"config/plugin.xml").is_file():
            raise RuntimeError(f"Incomplete runtime at {self.app}; build the Docker benchmark image first")
    def helper(self, directory, label, *args):
        return invoke(self.base+["com.oltpbenchmark.api.PortableData"]+list(map(str,args)), directory,label,self.app)
    def bench(self, directory, label, config, benchmarks, stage, sample=False, database=None, timeout=3600):
        command = self.base+["com.oltpbenchmark.DBWorkload", "-b",benchmarks,"-c",str(config),"--"+stage+"=true"]
        if stage == "execute":
            command += ["-d",str(Path(directory)/"raw")]
        return invoke(command,directory,label,self.app,timeout,sample,database)

def snapshot(runtime, data, config):
    identity = dict(protocol=PROTOCOL, scale=config["scale"],seed=config["seed"],
                    jar=sha(runtime.app/"benchbase.jar"),helper=sha(runtime.app/"classes/com/oltpbenchmark/api/PortableData.class"))
    key = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:24]
    folder = Path(data)/"snapshots"/key
    manifest = folder/"snapshot.json"
    if manifest.exists():
        recorded = load_json(manifest)
        if recorded["identity"] != identity:
            raise RuntimeError("Snapshot compatibility metadata differs")
        for engine in ("sqlite","duckdb"):
            file = folder/(engine+".db")
            check_quiescent(file)
            if sha(file) != recorded["file_sha256"][engine]:
                raise RuntimeError(f"Corrupt snapshot {file}; no files overwritten")
        print(f"Reusing checked snapshot {key}",flush=True)
        return folder, recorded
    if folder.exists():
        raise RuntimeError(f"Incomplete snapshot preserved at {folder}; inspect it, then use a new --data-dir if needed")
    folder.mkdir(parents=True)
    print(f"Preparing shared initial snapshots {key}; the first import can take several minutes.",flush=True)
    c = dict(config,engine="sqlite")
    sqlite, duck = folder/"sqlite.db", folder/"duckdb.db"
    make_config(c,sqlite,folder/"configuration.xml",runtime.template)
    timings = {}
    for label,benchmarks,stage in [("create","tpcc,chbenchmark","create"),("load-tpcc","tpcc","load"),("load-ch","chbenchmark","load")]:
        print(f"  Initial data: {label}",flush=True)
        timings[label] = runtime.bench(folder,label,folder/"configuration.xml",benchmarks,stage)["wall_seconds"]
    print("  Initial data: canonicalize, import identical rows into DuckDB, and check logical digests",flush=True)
    timings["canonicalize_and_import_duckdb"] = runtime.helper(folder,"canonicalize","pair",jdbc("sqlite",sqlite),jdbc("duckdb",duck),c["scale"],folder/"integrity.json")["wall_seconds"]
    for file in (sqlite,duck): check_quiescent(file)
    result = dict(identity=identity,key=key,integrity=load_json(folder/"integrity.json"),
                  file_sha256={engine:sha(folder/(engine+".db")) for engine in ("sqlite","duckdb")},
                  preparation_seconds=timings, loading_method="SQLite-generated shared logical data; canonicalize, then JDBC import into DuckDB (not a load-speed comparison)")
    write_json(manifest,result)
    return folder,result

def percentile(values, p):
    if not values: return None
    values = sorted(values)
    i = (len(values)-1)*p
    lo, hi = math.floor(i), math.ceil(i)
    return values[lo]+(values[hi]-values[lo])*(i-lo)

def latency(values):
    return dict(mean_success_latency_ms=statistics.mean(values) if values else None,
                median_success_latency_ms=statistics.median(values) if values else None,
                p95_success_latency_ms=percentile(values,.95) if len(values)>=20 else None,
                p99_success_latency_ms=percentile(values,.99) if len(values)>=100 else None)

def histogram(log, first, last):
    begin = log.find(first)
    end = log.find(last,begin+len(first))
    if begin < 0 or end < 0: return None
    return sum(int(x) for x in re.findall(r"\[\s*(\d+)\]",log[begin+len(first):end]))

def collect(folder, config, process):
    summaries = list((folder/"raw").glob("*.summary.json"))
    raws = list((folder/"raw").glob("*.raw.csv"))
    if len(summaries)!=1 or len(raws)!=1:
        raise RuntimeError("Expected one BenchBase summary and raw CSV; inspect preserved outputs")
    raw_summary = load_json(summaries[0])
    seconds = float(raw_summary["Elapsed Time (nanoseconds)"])/1e9
    if seconds <= 0: raise RuntimeError("Nonpositive measurement duration")
    with raws[0].open(encoding="utf-8") as f: samples=list(csv.DictReader(f))
    if len(samples) != raw_summary["Measured Requests"]:
        raise RuntimeError("Raw sample count disagrees with BenchBase measured requests")
    by_name = {name:[] for name in TRANSACTIONS+QUERIES}
    for sample in samples:
        if None in sample or sample.get("Transaction Status") not in ("SUCCESS","ERROR","USER_ABORTED","UNKNOWN"):
            raise RuntimeError("Malformed raw CSV or nonterminal/unknown outcome encoding")
        name = sample["Transaction Name"]
        if name not in by_name: raise RuntimeError(f"Unexpected transaction name: {name}")
        by_name[name].append(sample)
    def aggregate(names):
        subset=[s for name in names for s in by_name[name]]
        successes=[float(s["Latency (microseconds)"])/1000 for s in subset if s["Transaction Status"]=="SUCCESS"]
        return dict(measured_operations=len(subset),successful_operations=len(successes),
                    terminal_errors=sum(s["Transaction Status"]=="ERROR" for s in subset),
                    expected_user_aborts=sum(s["Transaction Status"]=="USER_ABORTED" for s in subset),
                    unknown_outcomes=sum(s["Transaction Status"]=="UNKNOWN" for s in subset),
                    throughput_operations_s=len(subset)/seconds,goodput_operations_s=len(successes)/seconds,
                    measured_sql_attempts=len(subset) if config["retry_attempts"]==1 else None,
                    **latency(successes))
    types=[dict(name=name,kind="oltp" if name in TRANSACTIONS else "olap",**aggregate([name])) for name in by_name]
    all_success=sum(x["successful_operations"] for x in types)
    if not math.isclose(all_success/seconds,raw_summary["Goodput (requests/second)"],rel_tol=1e-9,abs_tol=1e-9):
        raise RuntimeError("Goodput disagrees with measured SUCCESS samples")
    log=re.sub(r"\x1b\[[0-9;]*m","",(folder/"logs/execute.stdout.log").read_text(encoding="utf-8"))
    full=dict(success=histogram(log,"Completed Transactions:","Aborted Transactions:"),
              user_aborts=histogram(log,"Aborted Transactions:","Rejected Transactions (Server Retry):"),
              retryable_failed_attempts=histogram(log,"Rejected Transactions (Server Retry):","Rejected Transactions (Retry Different):"),
              retry_different_failed_attempts=histogram(log,"Rejected Transactions (Retry Different):","Unexpected SQL Errors:"),
              terminal_errors=histogram(log,"Unexpected SQL Errors:","Unknown Status Transactions:"))
    cpu=[s["cpu_percent_one_core"] for s in process["resource_samples"] if s["cpu_percent_one_core"] is not None]
    rss=[s["rss_bytes"] for s in process["resource_samples"] if s["rss_bytes"] is not None]
    resources=dict(cpu_percent_one_core_mean=statistics.mean(cpu) if cpu else None,
                   sampled_rss_mean_bytes=statistics.mean(rss) if rss else None,sampled_rss_peak_bytes=max(rss) if rss else None,
                   sample_count=len(process["resource_samples"]))
    groups=dict(oltp=aggregate(TRANSACTIONS),olap=aggregate(QUERIES))
    status="PASS"
    if any(v is None for v in full.values()) or full["terminal_errors"] or any(x["unknown_outcomes"] for x in types): status="PARTIAL"
    for kind in ("oltp","olap"):
        if config["workload"] in (kind,"mixed") and groups[kind]["successful_operations"]==0: status="PARTIAL"
    return dict(status=status,measured_seconds=seconds,execute_wall_seconds=process["wall_seconds"],groups=groups,operations=types,full_run=full,resources=resources,
                sqlite_busy_log_occurrences=log.count("org.sqlite.SQLiteException: [SQLITE_BUSY]"),
                sql_exception_log_lines=len(re.findall(r"(?:java\.sql\.SQLException|org\.sqlite\.SQLiteException):",log)),
                actual_reexecutions=0 if config["retry_attempts"]==1 else None,
                retry_measurement="Full-run failed retryable attempts include warmup/drain; actual re-executions and measured SQL attempts unavailable when retry_attempts>1")

def write_csv(path, rows, fields=None):
    rows=list(rows)
    if fields is None: fields=list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def consolidate(output):
    experiments, transactions, queries, resources = [],[],[],[]
    for metadata_file in sorted(Path(output).glob("*/metadata.json")):
        folder=metadata_file.parent
        meta=load_json(metadata_file)
        common=dict(experiment_id=folder.name,engine=meta["configuration"]["engine"],workload=meta["configuration"]["workload"],
                    scale=meta["configuration"]["scale"],repetition=meta["repetition"],status=meta["status"],
                    oltp_clients=meta["configuration"]["oltp_clients"],olap_clients=meta["configuration"]["olap_clients"],
                    rate=meta["configuration"]["rate"],seed=meta["configuration"]["seed"],
                    retry_attempts=meta["configuration"]["retry_attempts"],duration_s=meta["configuration"]["duration"],warmup_s=meta["configuration"]["warmup"],
                    configuration_key=meta.get("configuration_key"),comparison_key=meta.get("comparison_key"),environment_key=meta.get("environment_key"),
                    data_protocol=meta.get("data_protocol") or meta.get("snapshot",{}).get("identity",{}).get("protocol"))
        row=dict(common,error=meta.get("error"))
        if (folder/"summary.json").exists():
            summary=load_json(folder/"summary.json")
            row.update(measured_seconds=summary["measured_seconds"],execute_wall_seconds=summary["execute_wall_seconds"],
                       sqlite_busy_log_occurrences=summary["sqlite_busy_log_occurrences"],**summary.get("storage",{}),**summary["resources"])
            for kind,values in summary["groups"].items(): row.update({kind+"_"+k:v for k,v in values.items()})
            row.update({"full_run_"+k:v for k,v in summary["full_run"].items()})
            for op in summary["operations"]:
                (transactions if op["kind"]=="oltp" else queries).append(dict(common,**op))
        experiments.append(row)
        if (folder/"metrics.csv").exists():
            with (folder/"metrics.csv").open(encoding="utf-8") as f:
                resources.extend(dict(common,**x) for x in csv.DictReader(f))
    for name,rows in [("experiments",experiments),("transactions",transactions),("queries",queries),("resources",resources)]:
        write_csv(Path(output)/(name+".csv"),rows,fields=None if rows else ["experiment_id","status"])
    return len(experiments)

def experiment(runtime, config, repetition, data, output, env, suite_id):
    folder=output/(unique_id()+f"-{config['engine']}-{config['workload']}-s{config['scale']}-r{repetition}")
    folder.mkdir()
    print(f"Starting {folder.name}",flush=True)
    config_key=config_identity(config)
    comparison_key=config_identity(config,across_scales=True)
    stable_environment={k:env.get(k) for k in ('platform','machine','processor','cpu_model','physical_memory_bytes','logical_cpus','cgroup_cpu_max','cgroup_memory_max','requested_cpus','requested_memory','java_version','jar_sha256','dependencies','container')}
    meta=dict(configuration=config,repetition=repetition,environment=env,suite_id=suite_id,status="RUNNING",
              configuration_key=config_key,comparison_key=comparison_key,data_protocol=PROTOCOL,environment_key=hashlib.sha256(json.dumps(stable_environment,sort_keys=True).encode()).hexdigest()[:16],
              retry_policy=dict(maximum_attempts=config['retry_attempts'],default="One attempt, no framework re-execution for either engine",sqlite_busy_timeout_ms=3000,
                                optional_retries="DuckDB recognized row conflicts retry; SQLite BUSY does not. No backoff."))
    write_json(folder/"metadata.json",meta)
    try:
        snapshot_dir,snap=snapshot(runtime,data,config)
        meta["snapshot"]=snap
        meta["configuration_key"]=config_identity(config,data_digest=snap['integrity']['logicalSha256'])
        database=folder/"database.db"
        restore(snapshot_dir/(config["engine"]+".db"),database,snap["file_sha256"][config["engine"]])
        meta["restoration_verified"]=True
        url=make_config(config,database,folder/"configuration.xml",runtime.template)
        runtime.helper(folder,"inspect-before","inspect",config["engine"],url,config["scale"],folder/"integrity-before.json")
        meta["database_settings"]=load_json(folder/"integrity-before.json")
        meta["status"]="RUNNING"
        write_json(folder/"metadata.json",meta)
        process=runtime.bench(folder,"execute",folder/"configuration.xml","tpcc,chbenchmark","execute",True,database,
                              timeout=config["duration"]+config["warmup"]+600)
        write_csv(folder/"metrics.csv",process["resource_samples"])
        summary=collect(folder,config,process)
        summary["storage"]=storage_sizes(database)
        write_json(folder/"summary.json",summary)
        runtime.helper(folder,"inspect-after","inspect",config["engine"],url,config["scale"],folder/"integrity-after.json","false")
        check_quiescent(snapshot_dir/(config["engine"]+".db"))
        if sha(snapshot_dir/(config["engine"]+".db")) != snap["file_sha256"][config["engine"]]:
            raise RuntimeError("Initial snapshot changed during experiment")
        meta["status"]=summary["status"]
    except KeyboardInterrupt:
        meta.update(status="FAIL",error="Interrupted by user")
        raise
    except Exception as exc:
        meta.update(status="FAIL",error=str(exc) or "Interrupted")
    finally:
        write_json(folder/"metadata.json",meta)
        consolidate(output)
    print(f"{meta['status']}: {folder.name}" + (f" — {meta['error']}" if meta.get("error") else ""),flush=True)
    return meta["status"]

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite",help="Name from --suite-file (quick or standard by default)")
    p.add_argument("--suite-file",type=Path,default=HERE/"suites.json")
    for key in DEFAULTS:
        options={"default":None}
        if key in ("scale","duration","warmup","repetitions","oltp_clients","olap_clients","seed","retry_attempts"): options["type"]=int
        p.add_argument("--"+key.replace("_","-"),**options)
    p.add_argument("--data-dir",type=Path,default=Path(os.environ.get("BENCHMARK_DATA","/benchmark-data")))
    p.add_argument("--output",type=Path,help="Results root, default DATA/results; use the named volume in Docker")
    p.add_argument("--app-dir",type=Path,default=Path(os.environ.get("BENCHMARK_APP","/app")),help=argparse.SUPPRESS)
    p.add_argument("--java",default=str(Path(os.environ["JAVA_HOME"])/"bin"/("java.exe" if os.name=="nt" else "java")) if os.environ.get("JAVA_HOME") else "java",help=argparse.SUPPRESS)
    p.add_argument("--dry-run",action="store_true",help="Print validated plan and estimate without Java or database work")
    p.add_argument("--check",action="store_true",help="Probe both JDBC engines without loading data")
    p.add_argument("--consolidate",action="store_true",help="Rebuild CSVs only, preserving failed runs")
    return p

def main(argv=None):
    p=parser()
    args=p.parse_args(argv)
    try:
        cases=plan(args)
        seconds=sum(c["duration"]+c["warmup"] for c,_ in cases)
        if args.check and not args.dry_run:
            print("Checking both embedded JDBC drivers; no workload will execute.",flush=True)
        elif args.consolidate and not args.dry_run:
            print("Consolidating retained results; no workload will execute.",flush=True)
        else:
            print(f"{len(cases)} sequential experiment(s); configured warmup + measurement: {seconds}s ({seconds/60:.1f}min). Additional time: first-time load/import, validation, copies, JVM startup and query drain.",flush=True)
        if args.dry_run:
            print(json.dumps([dict(configuration=c,repetition=rep) for c,rep in cases],indent=2))
            return 0
        data=args.data_dir.resolve()
        output=(args.output or data/"results").resolve()
        data.mkdir(parents=True,exist_ok=True)
        output.mkdir(parents=True,exist_ok=True)
        with lock(data/".runner-lock"):
            if args.consolidate:
                print(f"Consolidated {consolidate(output)} experiment(s)")
                return 0
            runtime=Runtime(args.app_dir,args.java)
            if args.check:
                directory=data/("check-"+unique_id())
                directory.mkdir()
                runtime.helper(directory,"probe","probe",directory/"drivers.json")
                print(json.dumps(load_json(directory/"drivers.json"),indent=2))
                return 0
            env=environment(runtime.app,args.java)
            suite_id=unique_id()
            write_json(output/("plan-"+suite_id+".json"),dict(cases=[dict(configuration=c,repetition=rep) for c,rep in cases],
                                                             configured_seconds=seconds,environment=env))
            statuses=[experiment(runtime,c,rep,data,output,env,suite_id) for c,rep in cases]
            print("Summary: "+", ".join(f"{s}={statuses.count(s)}" for s in ("PASS","PARTIAL","FAIL")),flush=True)
            # Partial results remain usable, but cannot silently pass automated checks.
            return 0 if all(s=="PASS" for s in statuses) else 2
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
        p.exit(2,f"error: {exc}\n")
    except KeyboardInterrupt:
        p.exit(130,"Interrupted; logs and incomplete databases preserved.\n")

if __name__=="__main__":
    sys.exit(main())
