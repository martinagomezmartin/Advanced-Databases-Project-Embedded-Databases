"""Sequential embedded and PostgreSQL experiments. Python standard library only."""
import argparse
import contextlib
import csv
import datetime as dt
from decimal import Decimal
import errno
import hashlib
import itertools
import json
import math
import os
import platform
import random
import re
import shutil
import signal
import statistics
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import energy
import pgserver

HERE = Path(__file__).resolve().parent
DEFAULTS = dict(engine="duckdb", benchmark="ch", workload="mixed", scale=1, duration=60, warmup=10,
                repetitions=1, oltp_clients=1, olap_clients=1, rate="unlimited", tpch_complete=False, seed=42,
                retry_attempts=1, oltp_rate=None, olap_rate=None, tpch_weights=[100 / 22] * 22, tpcc_weights=[45, 43, 4, 4, 4], query_weights=[3, 2, 3, 2]+[5]*18)
TRANSACTIONS = ["NewOrder", "Payment", "OrderStatus", "Delivery", "StockLevel"]
QUERIES = [f"Q{i}" for i in range(1, 23)]
PROTOCOL = "canonical-v4-tpcc-ch-tpch-sqlite-wal"
ENGINES = ("sqlite", "duckdb", "duckdb-sqlite", "postgres", "dual")
PLUGINS = {"tpcc": "tpcc", "tpch": "tpch", "ch": "tpcc,chbenchmark"}
STABLE_ENVIRONMENT = (
    "platform", "machine", "processor", "cpu_model", "physical_memory_bytes", "logical_cpus",
    "cgroup_cpu_max", "cgroup_memory_max", "cgroup_v1_cpu_quota", "cgroup_v1_memory_limit",
    "requested_cpus", "requested_memory", "java_version", "python_version", "jar_sha256",
    "dependencies", "container", "source_manifest_sha256", "helpers", "extensions",
    "storage_environment", "energy_settings", "cgroup_swap_max", "postgres_version",
)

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
    if c["engine"] not in ENGINES or c["benchmark"] not in PLUGINS:
        raise ValueError(f"Unknown engine or benchmark: {c['engine']}, {c['benchmark']}")
    if c["benchmark"] != "ch":
        c["workload"] = {"tpcc": "oltp", "tpch": "olap"}[c["benchmark"]]
    if c["workload"] not in ("oltp", "olap", "mixed"):
        raise ValueError("workload must be oltp/olap/mixed")
    scale = c["scale"]
    if c["benchmark"] == "tpch":
        if type(scale) not in (int, float) or not math.isfinite(scale) or scale < 0.01:
            raise ValueError("TPC-H scale must be a finite number >= 0.01")
        c["scale"] = float(scale)
    elif type(scale) is not int or scale < 1:
        raise ValueError("TPC-C and CH scales must be positive integer warehouse counts")
    for key in ("duration", "repetitions", "oltp_clients", "olap_clients", "retry_attempts"):
        if type(c[key]) is not int or c[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    if type(c["warmup"]) is not int or c["warmup"] < 0:
        raise ValueError("warmup must be a nonnegative integer")
    if type(c["seed"]) is not int or not 0 <= c["seed"] <= 2147483647:
        raise ValueError("seed must be an integer in 0..2147483647")
    for key in ("rate", "oltp_rate", "olap_rate"):
        if c[key] is None and key != "rate":
            continue
        rate = str(c[key]).lower()
        if rate != "unlimited" and (not rate.isdigit() or int(rate) < 1):
            raise ValueError(f"{key} must be unlimited or a positive integer")
        c[key] = rate
    c["tpcc_weights"] = weights(c["tpcc_weights"], 5)
    c["query_weights"] = weights(c["query_weights"], 22)
    c["tpch_weights"] = weights(c["tpch_weights"], 22)
    if type(c["tpch_complete"]) is not bool:
        raise ValueError("tpch_complete must be a boolean")
    if c["tpch_complete"] and (c["benchmark"] != "tpch" or c["olap_clients"] != 1
                               or any(weight == 0 for weight in c["tpch_weights"])):
        raise ValueError("Complete TPC-H requires standalone TPC-H, one client and all queries enabled")
    return c

def plan(args):
    overrides = {k: getattr(args, k) for k in DEFAULTS if getattr(args, k, None) is not None}
    if args.suite:
        suites = load_json(args.suite_file)
        if args.suite not in suites:
            raise ValueError(f"Unknown suite {args.suite!r}; available: {', '.join(suites)}")
        suite = suites[args.suite]
        if set(suite) - {"defaults", "matrix", "configurations", "order_seed"}:
            raise ValueError("Unknown suite fields")
        matrix = suite.get("matrix", {})
        if any(not isinstance(v, list) or not v for v in matrix.values()):
            raise ValueError("Every suite matrix field needs a nonempty list")
        if "configurations" in suite:
            if matrix or not suite["configurations"]:
                raise ValueError("Provide either an explicit nonempty configuration list or a matrix")
            variants = suite["configurations"]
        else:
            variants = [dict(zip(matrix, values)) for values in itertools.product(*matrix.values())]
        configurations = [{**DEFAULTS, **suite.get("defaults", {}), **variant} for variant in variants]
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

def make_config(c, database, path, template, full_sweep=False):
    root = ET.parse(template).getroot()
    def set_value(name, value, bench=None):
        attr = {} if bench is None else {"bench": bench}
        matches = [e for e in root.findall(name) if e.attrib == attr]
        node = matches[0] if matches else ET.SubElement(root, name, attr)
        node.text = str(value)
    benchmark = c["benchmark"]
    engine = c["engine"]
    url = jdbc(engine, database, read_only=c["workload"] == "olap")
    set_value("type", sql_engine(engine).upper())
    set_value("driver", driver(engine))
    set_value("url", url)
    set_value("isolation", isolation(engine))
    if engine == "duckdb-sqlite" and benchmark == "ch" and c["workload"] == "mixed":
        set_value("url", jdbc(engine, database, read_only=True), "chbenchmark")
    clients = c["olap_clients"] if benchmark == "tpch" else c["oltp_clients"]
    for key, value in [("scalefactor", c["scale"]), ("randomSeed", c["seed"]), ("loaderThreads", 1),
                       ("batchsize", 128), ("retries", c["retry_attempts"]), ("terminals", clients)]:
        set_value(key, value)
    work = root.find("works/work")
    for node in list(work):
        work.remove(node)
    if c.get("tpch_complete"):
        ET.SubElement(work, "serial").text = "true"
    if not full_sweep:
        ET.SubElement(work, "time").text = str(c["duration"])
        ET.SubElement(work, "warmup").text = str(c["warmup"])
    ET.SubElement(work, "rate").text = c["rate"]
    if benchmark == "ch":
        set_value("terminals", c["oltp_clients"], "tpcc")
        set_value("terminals", c["olap_clients"], "chbenchmark")
        for plugin, kind, key in [("tpcc", "oltp", "tpcc_weights"), ("chbenchmark", "olap", "query_weights")]:
            rate = c[kind+"_rate"] if c["workload"] in (kind, "mixed") else "disabled"
            if rate is not None:
                ET.SubElement(work, "rate", {"bench": plugin}).text = rate
            ET.SubElement(work, "weights", {"bench": plugin}).text = ",".join(map(str, c[key]))
    else:
        ET.SubElement(work, "rate", {"bench": benchmark}).text = c[c["workload"]+"_rate"] or c["rate"]
        ET.SubElement(work, "weights").text = ",".join(map(str, c[benchmark+"_weights"]))
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return url

def storage_engine(engine):
    return engine if engine in ("postgres", "duckdb") else "sqlite"

def sql_engine(engine):
    return engine if engine in ("postgres", "sqlite") else "duckdb"

def driver(engine):
    return {"postgres": "org.postgresql.Driver", "sqlite": "org.sqlite.JDBC", "duckdb": "org.duckdb.DuckDBDriver"}[sql_engine(engine)]

def isolation(engine):
    return "TRANSACTION_SERIALIZABLE" if sql_engine(engine) == "sqlite" else "TRANSACTION_REPEATABLE_READ"

def jdbc(engine, path, read_only=False):
    if engine == "postgres":
        return pgserver.url(read_only=read_only)
    path = Path(path).resolve().as_posix()
    if engine == "duckdb-sqlite":
        return "jdbc:duckdb:sqlite:" + ("ro:" if read_only else "rw:") + path
    if sql_engine(engine) == "sqlite":
        return ("jdbc:sqlite:" + path
                + "?foreign_keys=on&date_class=TEXT&case_sensitive_like=true&busy_timeout=3000"
                + "&journal_mode=WAL&synchronous=FULL")
    return "jdbc:duckdb:" + path

def unsupported(config, capabilities=None):
    if config["engine"] == "dual":
        if (config["benchmark"], config["workload"]) != ("ch", "mixed"):
            return "Dual engine requires the two concurrent CH workloads"
        return "Dual engine is unavailable: concurrent SQLite JDBC and DuckDB SQLite scanning crashed the JVM (native SQLite SIGBUS)"
    if capabilities is not None:
        key = ("extension-read" if config["engine"] == "duckdb-sqlite" and config["workload"] == "olap"
               else config["engine"])
        return capabilities.get(key)
    return None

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

@contextlib.contextmanager
def campaign_lock(path):
    import fcntl
    with path.open("a") as stream:
        try:
            fcntl.flock(stream,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES,errno.EAGAIN):
                raise
            raise RuntimeError(f"Another campaign is using {path.parent}") from exc
        yield

def validate_limits(root):
    quota, period = (root/"cpu.max").read_text().split()
    if (quota == "max" or int(quota) != 2 * int(period)
            or (root/"memory.max").read_text().strip() != str(4 * 1024**3)
            or (root/"memory.swap.max").read_text().strip() != "0"):
        raise RuntimeError("Expected cgroup v2 limits of 2 CPUs, 4 GiB RAM and zero swap")
    cgroup_sample(root)

def cgroup_sample(root=Path("/sys/fs/cgroup")):
    stat = dict(line.split() for line in (root/"cpu.stat").read_text().splitlines())
    return int(stat["usage_usec"])/1e6, int((root/"memory.current").read_text())

def proc_sample(pid):
    """Linux process CPU seconds and RSS bytes. Missing support stays None."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        cpu = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
        rss = int(stat[21]) * os.sysconf("SC_PAGE_SIZE")
        return cpu, rss
    except (OSError, ValueError, IndexError, AttributeError):
        return None, None

class StageFailure(RuntimeError):
    def __init__(self, label, code, timed_out, logs):
        super().__init__(f"{label} failed (exit {code}, timeout {timed_out}); see {logs}")
        self.timed_out = timed_out


def stage_timed_out(error):
    while error is not None:
        if isinstance(error, StageFailure):
            return error.timed_out
        error = error.__cause__
    return False


def invoke(command, directory, label, cwd, timeout=3600, sample=False, database=None):
    directory = Path(directory)
    logs = directory / "logs"
    logs.mkdir(exist_ok=True)
    command = [command[0], f"-XX:ErrorFile={logs.resolve()}/hs_err_pid%p.log",
               "-XX:-CreateCoredumpOnCrash", *command[1:]]
    write_json(logs / (label + ".command.json"), {"argv": command, "cwd": str(cwd), "timeout_seconds": timeout})
    started = time.monotonic()
    samples = []
    timed_out = False
    interrupted = False
    energy_config = energy.settings() if label == "execute" else None
    sample_offset = 0
    if energy_config:
        try:
            sample_offset = max(0, Path(energy_config["sample_path"]).stat().st_size - 2048)
        except OSError:
            pass
    with (logs/(label+".stdout.log")).open("w", encoding="utf-8") as out, (logs/(label+".stderr.log")).open("w", encoding="utf-8") as err:
        child_env = dict(os.environ, BENCHMARK_SPILL_DIR=str(directory.resolve()))
        if energy_config:
            child_env["BENCHMARK_ENERGY_TRACE"] = "1"
        baseline = None
        if sample:
            try:
                baseline, _ = cgroup_sample()
            except (OSError, KeyError, ValueError):
                if os.environ.get("BENCHMARK_CPUS"):
                    raise
        process_start_ns = time.time_ns()
        process = subprocess.Popen(command, cwd=cwd, stdout=out, stderr=err, env=child_env)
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
                    if baseline is not None:
                        usage, memory = cgroup_sample()
                        row.update(cgroup_cpu_seconds=usage-baseline,cgroup_memory_bytes=memory)
                    if database:
                        row.update(storage_sizes(database))
                    samples.append(row)
                time.sleep(.5)
            code = process.wait()
        except KeyboardInterrupt:
            process.kill()
            code = process.wait()
            interrupted = True
        except BaseException:
            process.kill()
            process.wait()
            raise
        process_end_ns = time.time_ns()
    result = dict(exit_code=code, timed_out=timed_out, interrupted=interrupted, wall_seconds=time.monotonic()-started,
                  command=command, resource_samples=samples)
    write_json(logs/(label+".process.json"), result)
    if sample:
        write_csv(directory/"metrics.csv",samples)
    if energy_config:
        record = energy.summarize(energy_config, sample_offset, logs/(label+".stdout.log"),
                                  process_start_ns, process_end_ns, directory.name == "tpch-sweep")
        record.update(trial_id=directory.parent.name if directory.name == "tpch-sweep" else directory.name,
                      process_status="interrupted" if interrupted else "timeout" if timed_out else "failed" if code else "completed")
        write_json(directory/"energy.json", record)
    if interrupted:
        raise KeyboardInterrupt
    if code != 0 or timed_out:
        raise StageFailure(label, code, timed_out, logs)
    return result

def storage_sizes(database):
    database = Path(database)
    def size(path):
        try:
            return path.stat().st_size
        except FileNotFoundError:
            return None
    return dict(database_bytes=size(database), journal_wal_bytes=sum(size(p) or 0 for p in sidecars(database)))

def environment(app, java):
    def content(path):
        try: return Path(path).read_text().strip()
        except OSError: return None
    cpuinfo=content("/proc/cpuinfo")
    memoryinfo=content("/proc/meminfo")
    cpu_model=sorted({line.strip() for line in (cpuinfo or "").splitlines()
                      if line.split(':',1)[0].strip().lower() in ('model name','vendor_id','cpu implementer','cpu architecture','hardware')})
    memory_total=re.search(r'^MemTotal:\s+(\d+)\s+kB',memoryinfo or '',re.MULTILINE)
    energy_settings = energy.settings()
    if energy_settings:
        energy_settings.pop("sample_path")
    return dict(energy_settings=energy_settings, platform=platform.platform(), machine=platform.machine(), logical_cpus=os.cpu_count(),
                processor=platform.processor(),cpu_model=cpu_model,physical_memory_bytes=int(memory_total.group(1))*1024 if memory_total else None,
                cpuinfo=cpuinfo, memoryinfo=memoryinfo,
                cgroup_swap_max=content("/sys/fs/cgroup/memory.swap.max"),
                postgres_version=subprocess.check_output(["postgres","--version"],text=True).strip() if shutil.which("postgres") else None,
                cgroup_cpu_max=content("/sys/fs/cgroup/cpu.max"), cgroup_memory_max=content("/sys/fs/cgroup/memory.max"),
                cgroup_v1_cpu_quota=content("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
                cgroup_v1_memory_limit=content("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
                requested_cpus=os.environ.get("BENCHMARK_CPUS"), requested_memory=os.environ.get("BENCHMARK_MEMORY"),
                java_version=subprocess.run([java,"-version"],capture_output=True,text=True,check=True).stderr.strip(),
                python_version=platform.python_version(), source_revision=content(app/"source-revision.txt"),
                source_manifest_sha256=sha(app/"source-sha256.txt") if (app/"source-sha256.txt").exists() else None,
                jar_sha256=sha(app/"benchbase.jar"),
                dependencies={p.name:sha(p) for p in sorted((app/"lib").glob("*.jar"))},
                helpers={str(p.relative_to(app)):sha(p) for p in sorted((app/"classes").rglob("*.class"))},
                extensions={str(p.relative_to(app)):sha(p) for p in sorted((app/".duckdb/extensions").rglob("*.duckdb_extension"))},
                storage_environment=os.environ.get("BENCHMARK_STORAGE_ENVIRONMENT"),
                container=Path("/.dockerenv").exists(), resource_scope="Container cgroup v2 including client, server, runner and page cache; JVM /proc separately; startup/warmup/drain included, 0.5s sampling")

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
    def config_path(self, benchmark):
        if benchmark == "ch":
            return self.template
        return self.app / "config/sqlite" / f"sample_{benchmark}_config.xml"

    def audit(self, directory, engine, url, benchmark):
        return invoke(self.base+["com.oltpbenchmark.api.EmbeddedCHAudit", "transactions", sql_engine(engine),
                                  url, str(directory), benchmark], directory, "transactions", self.app)

    def helper(self, directory, label, *args):
        return invoke(self.base+["com.oltpbenchmark.api.PortableData"]+list(map(str,args)), directory,label,self.app)
    def bench(self, directory, label, config, benchmarks, stage, sample=False, database=None, timeout=3600):
        command = self.base+["com.oltpbenchmark.DBWorkload", "-b",benchmarks,"-c",str(config),"--"+stage+"=true"]
        if stage == "execute":
            command += ["-d",str(Path(directory)/"raw")]
        return invoke(command,directory,label,self.app,timeout,sample,database)

def snapshot(runtime, data, config):
    identity = dict(protocol=PROTOCOL, benchmark=config["benchmark"], scale=config["scale"],seed=config["seed"],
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
    # Failed preparations remain inspectable and never poison future resume attempts.
    published = folder
    if published.exists():
        raise RuntimeError(f"Unpublished database at {published}; existing files preserved")
    folder = folder.with_name(f"{key}-attempt-{unique_id()}")
    folder.mkdir(parents=True)
    print(f"Preparing shared initial snapshots {key}; the first import can take several minutes.",flush=True)
    c = dict(config,engine="sqlite")
    sqlite, duck = folder/"sqlite.db", folder/"duckdb.db"
    make_config(c,sqlite,folder/"configuration.xml",runtime.config_path(c["benchmark"]))
    timings = {}
    plugins = PLUGINS[c["benchmark"]]
    stages = [("create", plugins, "create")]
    stages.extend((f"load-{name}", name, "load") for name in plugins.split(","))
    for label,benchmarks,stage in stages:
        print(f"  Initial data: {label}",flush=True)
        timings[label] = runtime.bench(folder,label,folder/"configuration.xml",benchmarks,stage)["wall_seconds"]
    print("  Initial data: canonicalize, import identical rows into DuckDB, and check logical digests",flush=True)
    timings["canonicalize_and_import_duckdb"] = runtime.helper(folder,"canonicalize","pair",jdbc("sqlite",sqlite),jdbc("duckdb",duck),c["scale"],folder/"integrity.json",c["benchmark"])["wall_seconds"]
    for file in (sqlite,duck): check_quiescent(file)
    result = dict(identity=identity,key=key,integrity=load_json(folder/"integrity.json"),
                  file_sha256={engine:sha(folder/(engine+".db")) for engine in ("sqlite","duckdb")},
                  preparation_seconds=timings, loading_method="SQLite-generated shared logical data; canonicalize, then JDBC import into DuckDB (not a load-speed comparison)")
    write_json(folder/"snapshot.json",result)
    folder.rename(published)
    return published,result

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
    benchmark = config.get("benchmark", "ch")
    tx_types = [] if benchmark == "tpch" else TRANSACTIONS
    query_types = [] if benchmark == "tpcc" else QUERIES
    by_name = {name:[] for name in tx_types+query_types}
    for sample in samples:
        if None in sample or sample.get("Transaction Status") not in ("SUCCESS","ERROR","USER_ABORTED","UNKNOWN"):
            raise RuntimeError("Malformed raw CSV or nonterminal/unknown outcome encoding")
        name = sample["Transaction Name"]
        if name not in by_name: raise RuntimeError(f"Unexpected transaction name: {name}")
        by_name[name].append(sample)
    def aggregate(names):
        subset=[s for name in names for s in by_name[name]]
        successes=[float(s["Latency (microseconds)"])/1000 for s in subset if s["Transaction Status"]=="SUCCESS"]
        errors=[s.get("Failure Category") for s in subset if s["Transaction Status"]=="ERROR"]
        return dict(concurrency_errors=errors.count("concurrency"),timeouts=errors.count("timeout"),
                    other_errors=len(errors)-errors.count("concurrency")-errors.count("timeout"),
                    measured_operations=len(subset),successful_operations=len(successes),
                    terminal_errors=sum(s["Transaction Status"]=="ERROR" for s in subset),
                    expected_user_aborts=sum(s["Transaction Status"]=="USER_ABORTED" for s in subset),
                    unknown_outcomes=sum(s["Transaction Status"]=="UNKNOWN" for s in subset),
                    throughput_operations_s=len(subset)/seconds,goodput_operations_s=len(successes)/seconds,
                    measured_sql_attempts=len(subset) if config["retry_attempts"]==1 else None,
                    **latency(successes))
    types=[dict(name=name,kind="oltp" if name in TRANSACTIONS else "olap",**aggregate([name])) for name in by_name]
    missing_queries = [row["name"] for row in types if row["kind"] == "olap"
                       and row["successful_operations"] == 0] if config["workload"] != "oltp" else []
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
    cg=[r for r in process["resource_samples"] if "cgroup_memory_bytes" in r]
    if cg:
        resources.update(cgroup_cpu_seconds=cg[-1]["cgroup_cpu_seconds"],
                         cgroup_cpu_percent=100*cg[-1]["cgroup_cpu_seconds"]/max(cg[-1]["elapsed_s"],1e-9),
                         cgroup_memory_mean_bytes=statistics.mean(r["cgroup_memory_bytes"] for r in cg),
                         cgroup_memory_peak_bytes=max(r["cgroup_memory_bytes"] for r in cg))
    groups=dict(oltp=aggregate(tx_types),olap=aggregate(query_types))
    status="PASS"
    if (any(v is None for v in full.values()) or full["terminal_errors"]
            or any(x["unknown_outcomes"] or x["terminal_errors"] for x in types)):
        status="PARTIAL"
    for kind in ("oltp","olap"):
        if config["workload"] in (kind,"mixed") and groups[kind]["successful_operations"]==0: status="PARTIAL"
    if config.get("tpch_complete") and missing_queries:
        status = "PARTIAL"
    return dict(status=status,missing_queries=missing_queries,measured_seconds=seconds,execute_wall_seconds=process["wall_seconds"],groups=groups,operations=types,full_run=full,resources=resources,
                sqlite_busy_log_occurrences=log.count("org.sqlite.SQLiteException: [SQLITE_BUSY]"),
                sql_exception_log_lines=len(re.findall(r"(?:java\.sql\.SQLException|org\.sqlite\.SQLiteException):",log)),
                actual_reexecutions=0 if config["retry_attempts"]==1 else None,
                retry_measurement="Full-run failed retryable attempts include warmup/drain; actual re-executions and measured SQL attempts unavailable when retry_attempts>1")

def write_csv(path, rows, fields=None):
    rows=list(rows)
    if fields is None: fields=list(dict.fromkeys(k for row in rows for k in row))
    path = Path(path)
    temporary = path.with_suffix(path.suffix+".tmp")
    with temporary.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)

RATE_COUNTS = {
    "success_rate_pct": "successful_operations",
    "expected_abort_rate_pct": "expected_user_aborts",
    "terminal_error_rate_pct": "terminal_errors",
    "concurrency_error_rate_pct": "concurrency_errors",
    "sql_timeout_rate_pct": "timeouts",
    "other_error_rate_pct": "other_errors",
}


def rates(group, kind):
    total = group["measured_operations"]
    return {field: 100 * group[count] / total if total and group.get(count) is not None else None
            for field, count in RATE_COUNTS.items()
            if kind == "oltp" or count != "expected_user_aborts"}


def add_outcomes(row, summary):
    for kind, group in summary["groups"].items():
        if row["workload"] in (kind, "mixed"):
            row.update({kind+"_"+k: v for k,v in rates(group, kind).items()})
    if row["workload"] in ("olap", "mixed"):
        completed = sum(op["successful_operations"] > 0 for op in summary["operations"]
                        if op["kind"] == "olap")
        row.update(olap_distinct_queries=completed, olap_coverage_pct=100*completed/len(QUERIES))
    sweep = summary.get("tpch_sweep_completed")
    if sweep is not None:
        row["tpch_sweep_coverage_pct"] = 100*sweep/len(QUERIES)


MIXED_CONDITION = ["engine", "scale", "oltp_clients", "olap_clients", "duration_s",
                   "warmup_s", "environment_key", "configuration_key"]
INTERFERENCE_FIELDS = MIXED_CONDITION + ["component",
                       "query", "unit", "isolated_n", "mixed_n", "isolated_mean", "mixed_mean",
                       "interference_pct", "latency_inflation_pct"]


def match_keys(meta, common):
    """Match only known canonical inputs and ignore the inactive client placeholder."""
    digest = meta.get("snapshot", {}).get("integrity", {}).get("logicalSha256")
    if common["benchmark"] != "ch" or not digest or not common["environment_key"]:
        return {}
    keys = {}
    for kind, opposite in (("oltp", "olap_clients"), ("olap", "oltp_clients")):
        controls = {k:v for k,v in meta["configuration"].items()
                    if k not in ("workload", opposite, "repetitions")}
        keys[kind] = fingerprint([kind, controls, digest, common["data_protocol"],
                                  common["environment_key"], meta.get("suite_id")])
    return keys


def interference(experiments, queries, matches):
    """Match controls before averaging. A missing baseline stays visible as an empty ratio."""
    by_trial = {}
    for q in queries:
        if q["successful_operations"] and q.get("mean_success_latency_ms") is not None:
            by_trial.setdefault(q["experiment_id"], {})[q["name"]] = q["mean_success_latency_ms"]
    groups = {}
    mixed = {}
    for row in experiments:
        trial = row["experiment_id"]
        if (trial not in matches or row["superseded"] or row["status"] not in ("PASS", "PARTIAL")
                or not row.get("measured_seconds")):
            continue
        for kind, match in matches[trial].items():
            if row["workload"] not in (kind, "mixed"):
                continue
            condition = row["configuration_key"] if row["workload"] == "mixed" else None
            if condition:
                mixed[match, condition] = (row, kind)
            values = groups.setdefault((match, condition), {})
            goodput = row.get(kind+"_goodput_operations_s")
            if goodput is not None:
                values.setdefault("", []).append(goodput)
            if kind == "olap":
                for name, latency_ms in by_trial.get(trial, {}).items():
                    values.setdefault(name, []).append(latency_ms)
    for (match, condition), (row, kind) in mixed.items():
        isolated = groups.get((match, None), {})
        concurrent = groups[match, condition]
        for query in ([""] + QUERIES if kind == "olap" else [""]):
            a, b = isolated.get(query, []), concurrent.get(query, [])
            baseline = statistics.mean(a) if a else None
            observed = statistics.mean(b) if b else None
            result = {k: row[k] for k in MIXED_CONDITION}
            result.update(component=kind, query=query, unit="ms" if query else ("queries/s" if kind=="olap" else "transactions/s"),
                          isolated_n=len(a), mixed_n=len(b), isolated_mean=baseline, mixed_mean=observed)
            if baseline is not None and baseline > 0 and observed is not None:
                if query:
                    result["latency_inflation_pct"] = 100*(observed/baseline-1)
                else:
                    result["interference_pct"] = 100*(1-observed/baseline)
            yield result


def consolidate(output):
    matches = {}
    experiments, transactions, queries, resources = [],[],[],[]
    for metadata_file in sorted(Path(output).glob("*/metadata.json")):
        folder=metadata_file.parent
        meta=load_json(metadata_file)
        common=dict(experiment_id=folder.name,engine=meta["configuration"]["engine"],benchmark=meta["configuration"].get("benchmark","ch"),case_index=meta.get("case_index"),workload=meta["configuration"]["workload"],
                    scale=meta["configuration"]["scale"],repetition=meta["repetition"],status=meta["status"],
                    oltp_clients=meta["configuration"]["oltp_clients"],olap_clients=meta["configuration"]["olap_clients"],
                    rate=meta["configuration"]["rate"],seed=meta["configuration"]["seed"],
                    retry_attempts=meta["configuration"]["retry_attempts"],duration_s=meta["configuration"]["duration"],warmup_s=meta["configuration"]["warmup"],
                    configuration_key=meta.get("configuration_key"),comparison_key=meta.get("comparison_key"),environment_key=meta.get("environment_key"),
                    data_protocol=meta.get("data_protocol") or meta.get("snapshot",{}).get("identity",{}).get("protocol"))
        common["engine_label"] = "PostgreSQL (baseline)" if common["engine"] == "postgres" else common["engine"]
        processes = [folder/"logs/execute.process.json", folder/"tpch-sweep/logs/execute.process.json"]
        row=dict(common,energy_status="unavailable",energy_scope="cpu_package",estimated_gco2e=None,error=meta.get("error"),superseded=False,
                 timed_out=meta.get("timed_out", False) or any(
                     load_json(path).get("timed_out", False) for path in processes if path.is_file()))
        if (folder/"summary.json").exists():
            summary=load_json(folder/"summary.json")
            add_outcomes(row, summary)
            matches[folder.name] = match_keys(meta, common)
            row.update(measured_seconds=summary["measured_seconds"],execute_wall_seconds=summary["execute_wall_seconds"],
                       missing_queries=",".join(summary.get("missing_queries", [])),
                       tpch_sweep_completed=summary.get("tpch_sweep_completed"),
                       sqlite_busy_log_occurrences=summary["sqlite_busy_log_occurrences"],**summary.get("storage",{}),**summary["resources"])
            for kind,values in summary["groups"].items(): row.update({kind+"_"+k:v for k,v in values.items()})
            row.update({"full_run_"+k:v for k,v in summary["full_run"].items()})
            for op in summary["operations"]:
                (transactions if op["kind"]=="oltp" else queries).append(dict(common, **op, **rates(op, op["kind"])))
        if (folder/"energy.json").exists():
            row.update(energy.csv_fields(load_json(folder/"energy.json"), "measurement"))
            joules = row.get("energy_j")
            workload = common["workload"]
            if joules is not None and workload != "mixed":
                kind, unit = ("oltp", "transaction") if workload == "oltp" else ("olap", "query")
                successes = row.get(kind+"_successful_operations", 0)
                if successes:
                    row[f"energy_j_per_successful_{unit}"] = joules/successes
        elif meta.get("environment", {}).get("energy_settings"):
            row.update(meta["environment"]["energy_settings"], energy_status="not_executed")
        if (folder/"tpch-sweep/energy.json").exists():
            row.update(energy.csv_fields(load_json(folder/"tpch-sweep/energy.json"), "sweep", "sweep_"))
        experiments.append(row)
        if (folder/"metrics.csv").exists():
            with (folder/"metrics.csv").open(encoding="utf-8") as f:
                resources.extend(dict(common,**x) for x in csv.DictReader(f))
    latest_measured = {}
    for row in experiments:
        if row["case_index"] is not None and row["status"] in ("PASS", "PARTIAL"):
            latest_measured[row["case_index"]] = row["experiment_id"]
    for row in experiments:
        best = latest_measured.get(row["case_index"])
        row["superseded"] = bool(best and best != row["experiment_id"])
    write_csv(Path(output)/"interference.csv", interference(experiments, queries, matches), INTERFERENCE_FIELDS)
    for name,rows in [("experiments",experiments),("transactions",transactions),("queries",queries),("resources",resources)]:
        write_csv(Path(output)/(name+".csv"),rows,fields=None if rows else ["experiment_id","status"])
    return len(experiments)

def stable_environment(env):
    return {key: env.get(key) for key in STABLE_ENVIRONMENT}

def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

@contextlib.contextmanager
def verification_copy(source, expected, target):
    restore(source, target, expected)
    yield target
    if sha(target) != expected:
        raise RuntimeError(f"Read-only validation changed the data: {target}")
    # Attaching a WAL database may create shared-memory bookkeeping on the disposable copy.
    for path in sidecars(target):
        if path.name.endswith("-shm"):
            path.unlink(missing_ok=True)
    check_quiescent(target)
    target.unlink()
    for path in sidecars(target):
        path.unlink(missing_ok=True)

def verified_queries(runtime, folder, engine, source, expected, config):
    folder.mkdir()
    with (runtime.pg.clone() if engine == "postgres" else
          verification_copy(source, expected, folder/"validation.db")) as database:
        runtime.helper(folder, "queries", "queries", sql_engine(engine),
                       jdbc(engine, database, read_only=True), config["benchmark"],
                       config["scale"], config["seed"], folder)
    outcomes = load_json(folder/"queries.json")["queries"]
    failures = [row for row in outcomes if row["status"] != "PASS"]
    if failures or {row["query"] for row in outcomes} != set(QUERIES):
        raise RuntimeError(f"Incomplete query validation at {folder}: {failures}")
    if not any(row["query"] == "Q1" and row["rows"] > 0 for row in outcomes):
        raise RuntimeError(f"Q1 unexpectedly returned no groups for the loaded dataset at {folder}")
    return folder

def query_cell(value):
    if isinstance(value, dict):
        number = Decimal(value["number"])
        return (1, number) if number.is_finite() else (3, value["number"])
    if value is None:
        return 0, ""
    # SQLite strftime returns text for CH year expressions and stores timestamps as ISO text.
    if value.isascii() and len(value) == 4 and value.isdigit() and 1900 <= int(value) <= 2100:
        return 1, Decimal(value)
    if re.fullmatch(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?", value):
        value = dt.datetime.fromisoformat(value).isoformat()
    return 2, value

def compare_queries(reference, candidate, report):
    comparisons = []
    for query in QUERIES:
        def rows(folder):
            return sorted(tuple(map(query_cell, row)) for row in load_json(folder/f"{query}.json"))
        expected, actual = rows(reference), rows(candidate)
        equal = len(expected) == len(actual)
        for left, right in zip(expected, actual):
            equal &= len(left) == len(right)
            for (kind, a), (other, b) in zip(left, right):
                if kind != other or kind == 3:
                    equal = False
                elif kind == 1:
                    equal &= (a.is_finite() and b.is_finite()
                              and abs(a-b) <= Decimal("0.000001") + max(abs(a),abs(b))*Decimal("1e-12"))
                else:
                    equal &= a == b
        comparisons.append(dict(query=query, expected_rows=len(expected), actual_rows=len(actual), equal=equal))
    write_json(report, comparisons)
    mismatches = [row["query"] for row in comparisons if not row["equal"]]
    if mismatches:
        raise RuntimeError(f"Cross-engine query results differ for {', '.join(mismatches)}; see {report}")

def verify_case(runtime, config, snapshot_dir, snap, output, context):
    engine, benchmark = config["engine"], config["benchmark"]
    validate_oltp = config["workload"] != "olap"
    validate_olap = config["workload"] != "oltp"
    identity = (snap["key"], engine, validate_oltp, validate_olap)
    if identity in context["verified"]:
        return context["verified"][identity]

    folder = output/"validation"/unique_id()
    folder.mkdir(parents=True)
    evidence = dict(directory=str(folder), benchmark=benchmark, engine=engine, snapshot_key=snap["key"],
                    transactional=validate_oltp, analytical=validate_olap, checks={})
    phases = context.setdefault("phases", {})
    data_key = (snap["key"], "attached-digest")
    query_key = (snap["key"], engine, "analytical")
    tx_key = (snap["key"], sql_engine(engine), storage_engine(engine), "transactional")
    write_json(folder/"validation.json", dict(evidence,status="RUNNING"))
    try:
        uses_attachment = engine == "duckdb-sqlite"
        if uses_attachment and data_key not in phases:
            with verification_copy(snapshot_dir/"sqlite.db", snap["file_sha256"]["sqlite"],
                                   folder/"attached-input.db") as database:
                runtime.helper(folder, "attached-digest", "attached-digest",
                               jdbc("duckdb-sqlite", database, read_only=True),
                               jdbc("duckdb", snapshot_dir/"duckdb.db"), benchmark, folder/"attached-digest.json")
            if load_json(folder/"attached-digest.json")["logicalSha256"] != snap["integrity"]["logicalSha256"]:
                raise RuntimeError("DuckDB SQLite attachment changed the logical data digest")
            phases[data_key] = str(folder/"attached-digest.json")
        if uses_attachment:
            evidence["checks"]["attached_data"] = phases[data_key]
        if validate_olap and query_key not in phases:
            reference_key = snap["key"]
            reference = context["query_references"].get(reference_key)
            if reference is None:
                reference = verified_queries(runtime, folder/"reference-sqlite", "sqlite", snapshot_dir/"sqlite.db",
                                             snap["file_sha256"]["sqlite"], config)
                context["query_references"][reference_key] = reference
            evidence["reference"] = str(reference)
            if engine != "sqlite":
                reader = engine
                storage = storage_engine(reader)
                candidate = verified_queries(runtime, folder/"candidate", reader, snapshot_dir/(storage+".db"),
                                             snap["file_sha256"].get(storage), config)
                compare_queries(reference, candidate, folder/"comparison.json")
            phases[query_key] = str(reference if engine == "sqlite" else folder/"comparison.json")
        if validate_olap:
            evidence["checks"]["analytical"] = phases[query_key]
        if validate_oltp and tx_key not in phases:
            storage = storage_engine(engine)
            database = folder/"transaction-verification.db"
            if engine == "postgres":
                with runtime.pg.clone():
                    runtime.audit(folder,engine,jdbc(engine,None),benchmark)
            else:
                restore(snapshot_dir/(storage+".db"),database,snap["file_sha256"][storage])
                runtime.audit(folder,engine,jdbc(engine,database),benchmark)
                check_quiescent(database)
                database.unlink()
            outcomes = load_json(folder/"transactions.json")
            if len(outcomes) != len(TRANSACTIONS) or any(row["status"] != "PASS" for row in outcomes):
                raise RuntimeError(f"Transaction correctness checks failed; see {folder/'transactions.json'}")
            if load_json(folder/"expected-abort.json")["status"] != "PASS":
                raise RuntimeError("Expected-abort rollback check failed")
            phases[tx_key] = str(folder/"transactions.json")
        if validate_oltp:
            evidence["checks"]["transactional"] = phases[tx_key]
        evidence["status"] = "PASS"
        context["verified"][identity] = evidence
        return evidence
    except Exception as exc:
        evidence.update(status="FAIL", error=str(exc))
        # Preserve evidence and keep processing other configurations.
        raise RuntimeError(f"{exc}; validation evidence: {folder}") from exc
    finally:
        write_json(folder/"validation.json",evidence)

def experiment(runtime, config, repetition, data, output, env, suite_id, *, context=None,
               case_index=None, verify_only=False):
    folder=output/(unique_id()+f"-{config['engine']}-{config['benchmark']}-{config['workload']}-s{config['scale']}-r{repetition}")
    folder.mkdir()
    print(f"Starting {folder.name}",flush=True)
    config_key=config_identity(config)
    comparison_key=config_identity(config,across_scales=True)
    meta=dict(configuration=config,repetition=repetition,environment=env,suite_id=suite_id,
              case_index=case_index,status="RUNNING",configuration_key=config_key,comparison_key=comparison_key,
              data_protocol=PROTOCOL,environment_key=fingerprint(stable_environment(env))[:16],
              retry_policy=dict(maximum_attempts=config['retry_attempts'],sqlite_busy_timeout_ms=3000,
                                optional_retries="DuckDB recognized row conflicts retry; SQLite BUSY does not. No backoff."))
    write_json(folder/"metadata.json",meta)
    if context is not None and case_index is not None:
        context.setdefault("attempts", {})[case_index] = folder.name
    try:
        reason = unsupported(config, context["capabilities"] if context else None)
        if reason:
            meta.update(status="UNSUPPORTED", error=reason)
        else:
            run_case(runtime, config, folder, meta, data, output, context, verify_only)
    except KeyboardInterrupt:
        meta.update(status="INTERRUPTED",error="Interrupted by user")
        raise
    except Exception as exc:
        meta.update(status="FAIL",error=str(exc) or "Interrupted",timed_out=stage_timed_out(exc))
    finally:
        write_json(folder/"metadata.json",meta)
        consolidate(output)
    print(f"{meta['status']}: {folder.name}" + (f" — {meta['error']}" if meta.get("error") else ""),flush=True)
    return meta["status"]

def run_case(runtime, config, folder, meta, data, output, context, verify_only):
    snapshot_key = (config["benchmark"], config["scale"], config["seed"])
    failures = context.setdefault("snapshot_failures", {}) if context is not None else {}
    if snapshot_key in failures:
        raise RuntimeError(f"Shared snapshot preparation already failed in this invocation: {failures[snapshot_key]}") from failures[snapshot_key]
    try:
        snapshot_dir,snap=snapshot(runtime,data,config)
    except Exception as exc:
        failures[snapshot_key] = exc
        raise
    meta["snapshot"]=snap
    meta["configuration_key"]=config_identity(config,data_digest=snap['integrity']['logicalSha256'])
    if config["engine"] == "postgres":
        if not hasattr(runtime, "pg"):
            runtime.pg = pgserver.Cluster()
        with runtime.pg.active(folder):
            def load(url):
                report = folder/"postgres-import.json"
                runtime.helper(folder, "postgres-import", "postgres", jdbc("sqlite",snapshot_dir/"sqlite.db"),
                               jdbc("duckdb",snapshot_dir/"duckdb.db"),url,config["scale"],report,config["benchmark"])
                imported = load_json(report)
                if (imported["logicalSha256"] != snap["integrity"]["logicalSha256"] or
                        imported["counts"] != snap["integrity"]["sqlite"]["counts"]):
                    raise RuntimeError("PostgreSQL canonical data mismatch")
            runtime.pg.prepare(snap["key"], load)
            meta["postgres_template"] = runtime.pg.template
            meta["postgres_logical_sha256"] = snap["integrity"]["logicalSha256"]
            verify_and_execute(runtime,config,folder,meta,output,context,verify_only,snapshot_dir,snap)
    else:
        verify_and_execute(runtime,config,folder,meta,output,context,verify_only,snapshot_dir,snap)

def verify_and_execute(runtime,config,folder,meta,output,context,verify_only,snapshot_dir,snap):
    if context is not None:
        meta["validation"] = verify_case(runtime,config,snapshot_dir,snap,output,context)
    if verify_only:
        meta["status"] = "VERIFIED"
        return
    if config["engine"] == "postgres":
        with runtime.pg.clone():
            execute_restored(runtime,config,folder,meta,None)
        return
    database=folder/"database.db"
    storage=storage_engine(config["engine"])
    source=snapshot_dir/(storage+".db")
    restore(source,database,snap["file_sha256"][storage])
    execute_restored(runtime,config,folder,meta,database)
    check_quiescent(source)
    if sha(source) != snap["file_sha256"][storage]:
        raise RuntimeError("Initial snapshot changed during experiment")
    if config["workload"] == "olap" and sha(database) != snap["file_sha256"][storage]:
        raise RuntimeError("Read-only workload changed its restored database")

def execute_restored(runtime,config,folder,meta,database):
    storage=storage_engine(config["engine"])
    meta["restoration_verified"]=True
    make_config(config,database,folder/"configuration.xml",runtime.config_path(config["benchmark"]))
    inspect_url=jdbc(storage,database)
    runtime.helper(folder,"inspect-before","inspect",storage,inspect_url,config["scale"],
                   folder/"integrity-before.json","true",config["benchmark"])
    meta["database_settings"]=load_json(folder/"integrity-before.json")
    write_json(folder/"metadata.json",meta)
    process=runtime.bench(folder,"execute",folder/"configuration.xml",PLUGINS[config["benchmark"]],"execute",True,database,
                          timeout=config["duration"]+config["warmup"]+600)
    summary=collect(folder,config,process)
    summary["storage"]=storage_sizes(database) if database else {}
    write_json(folder/"summary.json",summary)
    if config.get("tpch_complete"):
        sweep = folder/"tpch-sweep"
        sweep.mkdir()
        make_config(config,database,sweep/"configuration.xml",runtime.config_path("tpch"),full_sweep=True)
        sweep_process = runtime.bench(sweep,"execute",sweep/"configuration.xml","tpch","execute",
                                      timeout=3600)
        sweep_summary = collect(sweep,config,sweep_process)
        write_json(sweep/"summary.json",sweep_summary)
        summary["tpch_sweep_completed"] = len(QUERIES) - len(sweep_summary["missing_queries"])
        if sweep_summary["status"] != "PASS":
            summary["status"] = "PARTIAL"
        write_json(folder/"summary.json",summary)
    runtime.helper(folder,"inspect-after","inspect",storage,inspect_url,config["scale"],
                   folder/"integrity-after.json","false",config["benchmark"])
    if storage == "postgres":
        summary["storage"]["database_bytes"] = load_json(folder/"integrity-after.json")["database_bytes"]
        write_json(folder/"summary.json",summary)
    meta["status"]=summary["status"]

def preflight(runtime, directory, cases):
    directory.mkdir(parents=True)
    runtime.helper(directory,"probe","probe",directory/"drivers.json")
    report = load_json(directory/"drivers.json")
    selected = {c["engine"] for c,_ in cases if not unsupported(c)}
    failures = {}
    if "postgres" in selected:
        try:
            validate_limits(Path("/sys/fs/cgroup"))
            runtime.pg = pgserver.Cluster()
            with runtime.pg.active(directory):
                runtime.helper(directory,"pg-probe","pg-probe",pgserver.url("postgres"),directory/"pg.json")
                report["postgres"] = load_json(directory/"pg.json")
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            failures["postgres"] = str(exc)
            report["postgres"] = {"status":"FAIL","error":str(exc)}
    if "duckdb-sqlite" in selected:
        install_log = runtime.app/"sqlite-extension-install.log"
        if install_log.exists():
            shutil.copyfile(install_log,directory/install_log.name)
    probes = {
        "sqlite": ("sqlite", "sqlite", "sqlite"),
        "duckdb": ("native-duckdb", "duckdb", "duckdb"),
        "extension-read": ("read-only", "duckdb", "duckdb-sqlite"),
        "duckdb-sqlite": ("duckdb", "duckdb", "duckdb-sqlite"),
    }
    for engine,(writer,reader,configuration) in probes.items():
        if configuration not in selected:
            continue
        try:
            runtime.helper(directory,engine,"attachment",directory/(engine+".db"),writer,reader)
            checks = ["direct read via a read-only attachment"] if writer == "read-only" else [
                "uncommitted write isolation", "rollback", "commit visibility", "persistence"]
            if engine in ("sqlite", "duckdb"):
                checks.append("competing-write conflict")
            report[engine] = {"status": "PASS", "checks": checks}
        except RuntimeError as exc:
            failures[engine] = f"{engine} capability probe failed: {exc}"
            report[engine] = {"status": "FAIL", "error": failures[engine]}
    write_json(directory/"capabilities.json",report)
    return failures

def campaign(runtime, args, data, cases, env):
    root = args.campaign_root.resolve()
    root.mkdir(parents=True,exist_ok=True)
    pointer = root/"latest.json"
    if args.resume:
        campaign_id = load_json(pointer)["campaign_id"]
        directory = root/campaign_id
        manifest = load_json(directory/"manifest.json")
        if stable_environment(env) != stable_environment(manifest["environment"]):
            raise RuntimeError("Resume requires matching image, host and resource limits; start a new campaign for changed conditions")
        cases = [(validate(dict(entry["configuration"])),entry["repetition"]) for entry in manifest["cases"]]
        for invocation in manifest["invocations"]:
            if invocation["status"] == "RUNNING":
                invocation.update(status="INTERRUPTED",error="Previous runner exited before recording its final status")
    else:
        campaign_id = unique_id()
        directory = root/campaign_id
        directory.mkdir()
        entries = [dict(index=i,configuration=c,repetition=rep,status="PENDING") for i,(c,rep) in enumerate(cases,1)]
        manifest = dict(campaign_id=campaign_id,suite=args.suite,environment=env,protocol=PROTOCOL,
                        verification_only=args.verify_only,cases=entries,invocations=[])
        write_json(directory/"manifest.json",manifest)
        if not args.verify_only:
            write_json(pointer,{"campaign_id":campaign_id})
    if manifest.get("verification_only") and args.resume:
        raise RuntimeError("Verification-only runs have no measurement campaign to resume")
    output = directory/"results"
    output.mkdir(exist_ok=True)
    attempt = {"id":unique_id(),"resumed":args.resume,"status":"RUNNING"}
    manifest["invocations"].append(attempt)
    write_json(directory/"manifest.json",manifest)
    done = {}
    for path in output.glob("*/metadata.json"):
        previous = load_json(path)
        index = previous.get("case_index")
        if index is None or not 1 <= index <= len(cases):
            continue
        proposed = cases[index-1]
        if args.resume and previous["status"] == "RUNNING":
            previous.update(status="INTERRUPTED",error="Previous runner exited before recording its final status")
            write_json(path,previous)
        if (previous["status"] == "PASS" and previous.get("suite_id") == campaign_id
                and (previous["configuration"],previous["repetition"]) == proposed
                and previous["environment_key"] == fingerprint(stable_environment(env))[:16]
                and all((path.parent / name).is_file() for name in ("summary.json", "integrity-after.json", "configuration.xml"))
                and list((path.parent/"raw").glob("*.raw.csv"))):
            done[index] = "PASS"
    try:
        context = dict(verified={},query_references={},capabilities=preflight(
            runtime,directory/"preflight"/attempt["id"],[(c,rep) for i,(c,rep) in enumerate(cases,1) if i not in done]))
        for index,(config,repetition) in enumerate(cases,1):
            if index in done:
                print(f"Resume: retained successful case {index}",flush=True)
            else:
                result = experiment(runtime,config,repetition,data,output,env,campaign_id,
                                    case_index=index,context=context,verify_only=args.verify_only)
                done[index] = result
                manifest["cases"][index-1].setdefault("attempts", []).append(context["attempts"][index])
            manifest["cases"][index-1]["status"] = done[index]
            write_json(directory/"manifest.json",manifest)
        expected = "VERIFIED" if args.verify_only else "PASS"
        totals = {status:list(done.values()).count(status) for status in
                  ("PASS","VERIFIED","PARTIAL","FAIL","UNSUPPORTED")}
        attempt.update(status="PASS" if all(status == expected for status in done.values()) else "INCOMPLETE",
                       totals=totals)
        print(f"Campaign {campaign_id}: {totals}\nResults: {output}",flush=True)
        return 0 if attempt["status"] == "PASS" else 2
    except BaseException as exc:
        attempt.update(status="INTERRUPTED" if isinstance(exc, KeyboardInterrupt) else "FAIL", error=str(exc))
        raise
    finally:
        write_json(directory/"manifest.json",manifest)
        consolidate(output)

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite",help="Name from --suite-file (quick or standard by default)")
    p.add_argument("--suite-file",type=Path,default=HERE/"suites.json")
    for key in DEFAULTS:
        options={"default":None}
        if key == "tpch_complete":
            options["action"] = argparse.BooleanOptionalAction
        if key == "scale":
            options["type"] = lambda value: int(value) if re.fullmatch(r"[+-]?\d+",value) else float(value)
        if key in ("duration","warmup","repetitions","oltp_clients","olap_clients","seed","retry_attempts"): options["type"]=int
        p.add_argument("--"+key.replace("_","-"),**options)
    p.add_argument("--data-dir",type=Path,default=Path(os.environ.get("BENCHMARK_DATA","/benchmark-data")))
    p.add_argument("--output",type=Path,help="Results root, default DATA/results; use the named volume in Docker")
    p.add_argument("--app-dir",type=Path,default=Path(os.environ.get("BENCHMARK_APP","/app")),help=argparse.SUPPRESS)
    p.add_argument("--java",default=str(Path(os.environ["JAVA_HOME"])/"bin"/("java.exe" if os.name=="nt" else "java")) if os.environ.get("JAVA_HOME") else "java",help=argparse.SUPPRESS)
    p.add_argument("--dry-run",action="store_true",help="Print validated plan and estimate without Java or database work")
    p.add_argument("--check",action="store_true",help="Probe both JDBC engines without loading data")
    p.add_argument("--campaign-root",type=Path,help="Managed campaign directory with ordered manifests")
    p.add_argument("--resume",action="store_true",help="Resume the latest managed campaign")
    p.add_argument("--verify-only",action="store_true",help="Validate managed cases without timed trials")
    p.add_argument("--consolidate",action="store_true",help="Rebuild CSVs only, preserving failed runs")
    return p

def main(argv=None):
    p=parser()
    args=p.parse_args(argv)
    try:
        if (args.resume or args.verify_only) and not args.campaign_root:
            raise ValueError("--resume and --verify-only require --campaign-root")
        cases=[] if args.resume else plan(args)
        seconds=sum(c["duration"]+c["warmup"] for c,_ in cases if not unsupported(c))
        if args.verify_only and not args.dry_run:
            print(f"Validating {len(cases)} configurations without timed trials.",flush=True)
        elif args.resume and not args.dry_run:
            print("Resuming the saved campaign order.",flush=True)
        elif args.check and not args.dry_run:
            print("Checking both embedded JDBC drivers; no workload will execute.",flush=True)
        elif args.consolidate and not args.dry_run:
            print("Consolidating retained results; no workload will execute.",flush=True)
        else:
            print(f"{len(cases)} sequential experiment(s); configured warmup + measurement: {seconds}s ({seconds/60:.1f}min). Additional time: first-time load/import, validation, copies, JVM startup and query drain.",flush=True)
        if args.dry_run:
            print(json.dumps([dict(trial_id=i,configuration=c,repetition=rep, unsupported=unsupported(c)) for i,(c,rep) in enumerate(cases,1)],indent=2))
            return 0
        data=args.data_dir.resolve()
        output=(args.output or data/"results").resolve()
        data.mkdir(parents=True,exist_ok=True)
        if args.consolidate or not args.campaign_root:
            output.mkdir(parents=True,exist_ok=True)
        with (campaign_lock(data/".campaign-lock") if args.campaign_root else lock(data/".runner-lock")):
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
            if args.campaign_root:
                return campaign(runtime,args,data,cases,env)
            suite_id=unique_id()
            write_json(output/("plan-"+suite_id+".json"),dict(cases=[dict(configuration=c,repetition=rep) for c,rep in cases],
                                                             configured_seconds=seconds,environment=env))
            context = None
            if any(c["benchmark"] != "ch" or c["engine"] not in ("sqlite","duckdb") for c,_ in cases):
                context = dict(verified={}, query_references={},
                               capabilities=preflight(runtime,output/("preflight-"+suite_id),cases))
            statuses=[experiment(runtime,c,rep,data,output,env,suite_id,context=context) for c,rep in cases]
            print("Summary: "+", ".join(f"{s}={statuses.count(s)}" for s in ("PASS","PARTIAL","FAIL","UNSUPPORTED")),flush=True)
            # Partial results remain usable, but cannot silently pass automated checks.
            return 0 if all(s=="PASS" for s in statuses) else 2
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
        p.exit(2,f"error: {exc}\n")
    except KeyboardInterrupt:
        p.exit(130,"Interrupted; logs and incomplete databases preserved.\n")

if __name__=="__main__":
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    sys.exit(main())
