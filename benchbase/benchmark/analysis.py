"""Plot measured outcomes. No pooled percentiles or silently discarded failures."""
import argparse
import csv
import datetime as dt
import itertools
import math
from pathlib import Path
import statistics
import uuid

import energy

def engine_label(engine):
    return "PostgreSQL (baseline)" if engine == "postgres" else engine

def read(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))

def number(row, field):
    value=row.get(field)
    if value in (None, ""): return None
    result=float(value)
    return result if math.isfinite(result) else None

def summarize(values):
    return (statistics.mean(values), statistics.stdev(values) if len(values)>1 else None,len(values))

def metric_maps(plt, source, output, valid, statistics_rows):
    """Show zeros explicitly and leave unavailable comparisons grey."""
    import numpy as np

    def draw(name, title, columns, rows, signed=False):
        if not rows:
            return
        labels = sorted(rows)
        data = np.array([[rows[key].get(column) for column in columns] for key in labels], dtype=float)
        if not np.isfinite(data).any():
            return
        width = max(8, len(columns)*.74)
        fig, ax = plt.subplots(figsize=(width+5, max(3, len(labels)*.28+2)))
        cmap = plt.get_cmap("RdBu_r" if signed else "Blues").copy()
        cmap.set_bad("#eeeeee")
        limit = max(1, np.nanmax(abs(data))) if signed else 100
        im = ax.imshow(data, aspect="auto", cmap=cmap, vmin=-limit if signed else 0, vmax=limit)
        ax.set_xticks(range(len(columns)), columns)
        ax.xaxis.tick_top()
        ax.set_yticks(range(len(labels)), labels, fontsize=8)
        for (i,j), v in np.ndenumerate(data):
            if np.isfinite(v):
                text = "<0.01" if 0 < v < .01 else ">99.99" if 99.99 < v < 100 else f"{v:.2f}"
                ax.text(j,i,text if not signed else f"{v:.3g}",ha="center",va="center",fontsize=8,
                        color="white" if abs(v) > .58*limit else "black")
        ax.set_title(title+" (%)   •   grey = unavailable", pad=15)
        fig.colorbar(im,ax=ax,shrink=.75,label="%")
        fig.tight_layout()
        for ext in ("png","svg"):
            fig.savefig(output/(name+"."+ext), dpi=160)
        plt.close(fig)

    outcomes = {"Success":"success_rate_pct", "Abort":"expected_abort_rate_pct",
                "Error":"terminal_error_rate_pct", "Conflict":"concurrency_error_rate_pct",
                "Timeout":"sql_timeout_rate_pct", "Other":"other_error_rate_pct",
                "Coverage":"coverage_pct", "Sweep":"tpch_sweep_coverage_pct"}
    def key(r):
        return r["benchmark"], r["workload"], r["engine"], r["configuration_key"], r["environment_key"]
    tables = {}
    for (benchmark,mode,engine,_,_), group in itertools.groupby(sorted(valid,key=key),key):
        group = list(group)
        r = group[0]
        for kind in ("oltp","olap"):
            if mode not in (kind,"mixed"):
                continue
            category = f"{benchmark}-{mode}" + (f"-{kind}" if mode == "mixed" else "")
            label = condition_label(r)
            cells = tables.setdefault(category, {}).setdefault(label, {})
            for column, metric in outcomes.items():
                field = metric if column=="Sweep" else kind+"_"+metric
                values = [number(x,field) for x in group]
                values = [v for v in values if v is not None]
                if values:
                    mean, sd, n = summarize(values)
                    cells[column] = mean
                    statistics_rows.append(dict(plot="outcomes-"+category, group=label, engine=engine,
                                                metric=field, mean=mean, sd=sd, valid_repetitions=n, unit="%"))
    for category, rows in tables.items():
        columns = [c for c in outcomes if any(c in row for row in rows.values())]
        if columns:
            title = category.upper()+" outcomes" + (" and query coverage" if "Coverage" in columns else "")
            draw("outcomes-"+category, title, columns, rows)

    if (source/"interference.csv").exists():
        rates, latencies = {}, {}
        for row in read(source/"interference.csv"):
            label = condition_label(row)
            if row["query"]:
                latencies.setdefault(label,{})[row["query"]] = number(row,"latency_inflation_pct")
            else:
                rates.setdefault(label,{})[row["component"].upper()] = number(row,"interference_pct")
        draw("ch-interference","CH goodput loss in mixed execution",["OLTP","OLAP"],rates,True)
        draw("ch-query-inflation","CH query latency inflation in mixed execution",
             [f"Q{i}" for i in range(1,23)],latencies,True)


def condition_label(row):
    t = 0 if row.get("workload") == "olap" else row["oltp_clients"]
    a = 0 if row.get("workload") == "oltp" else row["olap_clients"]
    return (f"s{row['scale']} T{t}/A{a}  "
            f"{engine_label(row['engine'])}  {row['configuration_key'][:5]}/{row['environment_key'][:4]}")


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=Path("/benchmark-data/results"))
    p.add_argument("--output",type=Path,default=Path("/benchmark-data/plots"))
    args=p.parse_args(argv)
    if not (args.input/"experiments.csv").is_file():
        p.error("No experiments.csv; run a benchmark or --consolidate first.")
    experiments=read(args.input/"experiments.csv")
    if not experiments:
        p.error("No consolidated experiments. Run a benchmark or --consolidate first.")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    output=args.output/(dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-")+uuid.uuid4().hex[:8])
    output.mkdir(parents=True,exist_ok=False)
    inclusion=[]
    for row in experiments:
        superseded = row.get("superseded") == "True"
        included = (not superseded and row["status"] in ("PASS","PARTIAL")
                    and number(row,"measured_seconds") is not None)
        inclusion.append(dict(experiment_id=row["experiment_id"],engine=row["engine"],engine_label=engine_label(row["engine"]),status=row["status"],included=included,
                              reason="Completed measurement; PARTIAL errors/coverage retained" if included else ("Superseded by another measured attempt of this case" if superseded else row.get("error") or "No valid completed measurement")))
    with (output/"inclusions.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(inclusion[0]));w.writeheader();w.writerows(inclusion)
    allowed={x["experiment_id"] for x in inclusion if x["included"]}
    valid=[r for r in experiments if r["experiment_id"] in allowed]
    statistics_rows=[]
    all_engines = ("sqlite", "duckdb", "duckdb-sqlite", "postgres", "dual")
    engines = [engine for engine in all_engines if any(row["engine"] == engine for row in experiments)]
    bar_width = .8 / max(len(engines), 1)
    def shift(index):
        return (index - (len(engines) - 1) / 2) * bar_width
    def label(row):
        return f"{row.get('benchmark', 'ch')} {row['workload']} s{row['scale']} T{row['oltp_clients']}/A{row['olap_clients']} {row['configuration_key'][:5]} env{row['environment_key'][:4]}"
    def bars(rows,field,title,unit,name,transform=None):
        groups={}
        for row in rows:
            v=transform(row) if transform else number(row,field)
            if v is not None:
                groups.setdefault((label(row),row["engine"]),[]).append(v)
        fig,ax=plt.subplots(figsize=(max(8,min(24,len(groups)*.8)),5))
        labels=sorted({key[0] for key in groups})
        for n,engine in enumerate(engines):
            xs=[];ys=[];sd=[];ns=[]
            for i,category in enumerate(labels):
                values=groups.get((category,engine),[])
                if not values: continue
                mean,spread,count=summarize(values)
                xs.append(i+shift(n));ys.append(mean);sd.append(spread if spread is not None else 0);ns.append(count)
                statistics_rows.append(dict(plot=name,group=category,engine=engine,metric=field,mean=mean,sd=spread,valid_repetitions=count,unit=unit))
            ax.bar(xs,ys,width=bar_width,label=engine_label(engine))
            errors=[(x,y,s) for x,y,s,nrep in zip(xs,ys,sd,ns) if nrep>1]
            if errors:ax.errorbar(*zip(*errors),fmt="none",ecolor="black",capsize=3)
            for x,y,nrep in zip(xs,ys,ns):ax.annotate(f"n={nrep}",(x,y),xytext=(0,5),textcoords="offset points",ha="center",fontsize=8)
        ax.set_xticks(range(len(labels)),labels,rotation=35,ha="right")
        ax.set_title(title);ax.set_ylabel(unit)
        ax.set_ylim(bottom=0)
        if groups:ax.legend()
        else:ax.text(.5,.5,"No observed successful/available measurements",transform=ax.transAxes,ha="center")
        fig.tight_layout()
        for ext in ("png","svg"):fig.savefig(output/(name+"."+ext),dpi=160)
        plt.close(fig)
    transactional=[r for r in valid if r["workload"] in ("oltp","mixed")]
    analytical=[r for r in valid if r["workload"] in ("olap","mixed")]
    bars(transactional,"oltp_goodput_operations_s","Transactional goodput (successful measured operations)","operations/s","oltp-goodput")
    bars(transactional,"oltp_mean_success_latency_ms","Transactional latency: mean of per-repetition successful means","ms","oltp-latency")
    bars(analytical,"olap_goodput_operations_s","Analytical completions under each workload","queries/s","olap-goodput")
    bars([r for r in valid if r["workload"]=="mixed"],"oltp_goodput_operations_s","Mixed workload: OLTP successful completions","operations/s","mixed-oltp")
    bars([r for r in valid if r["workload"]=="mixed"],"olap_goodput_operations_s","Mixed workload: analytical successful completions","queries/s","mixed-olap")
    def failure(row):
        n=sum(number(row,k+"_measured_operations") or 0 for k in ("oltp","olap"))
        return sum(number(row,k+"_terminal_errors") or 0 for k in ("oltp","olap"))/n if n else None
    bars(valid,"measured_terminal_error_fraction","Terminal error fraction (expected aborts separate)","fraction of measured operations","terminal-errors",failure)
    bars(valid,"full_run_retryable_failed_attempts","Recognized retryable failed attempts (full run, including warmup)","failed attempts/run","retryable-conflicts")
    bars(valid,"sqlite_busy_log_occurrences","SQLite BUSY occurrences in full-run warning logs (not measured-only)","log occurrences/run","sqlite-busy")
    if any(number(r,"cgroup_cpu_percent") is not None for r in valid):
        bars(valid,"cgroup_cpu_percent","Container CPU including database and client","% of one core","cpu")
        bars(valid,"cgroup_memory_mean_bytes","Mean container memory including cache","bytes","memory-mean")
        bars(valid,"cgroup_memory_peak_bytes","Sampled peak container memory including cache","bytes","memory-peak")
    else:
        bars(valid,"cpu_percent_one_core_mean","Sampled Java CPU, whole process (100% = one logical core)","% of one core","cpu")
        bars(valid,"sampled_rss_mean_bytes","Sampled Java resident memory, whole process","bytes","memory-mean")
        bars(valid,"sampled_rss_peak_bytes","Sampled Java peak resident memory, whole process","bytes","memory-peak")
    bars(valid,"database_bytes","Database size after normal process exit","bytes","database-size")
    for field, title, unit, filename in (
        ("energy_j", "CPU package energy in measurement window", "J", "package-energy"),
        ("average_package_power_w", "Average CPU package power in measurement window", "W", "package-power"),
        ("energy_j_per_successful_transaction", "CPU package energy per successful transaction", "J/transaction", "energy-per-transaction"),
        ("energy_j_per_successful_query", "CPU package energy per successful query", "J/query", "energy-per-query"),
        ("estimated_gco2e", "Estimated CPU package operational emissions", "gCO₂e", "package-estimated-emissions"),
        ("sweep_energy_j", "CPU package energy for the full TPC-H sweep process", "J", "tpch-sweep-energy"),
    ):
        rows = [r for r in valid if field != "estimated_gco2e" or energy.has_grid_metadata(r)]
        if any(number(row, field) is not None for row in rows):
            bars(rows, field, title, unit, filename)
    query_rows=[r for r in read(args.input/"queries.csv") if r["experiment_id"] in allowed and r["workload"] in ("olap","mixed")]
    # One plot per exact condition; engines share the condition key, sizes don't.
    conditions=sorted({(r["configuration_key"],r["environment_key"]) for r in query_rows})
    for condition,env in conditions:
        rows=[r for r in query_rows if (r["configuration_key"],r["environment_key"])==(condition,env)]
        fig,ax=plt.subplots(figsize=(13,5))
        for offset,engine in enumerate(engines):
            xs=[];means=[];spreads=[]
            for q in range(1,23):
                values=[number(r,"mean_success_latency_ms") for r in rows if r["engine"]==engine and r["name"]==f"Q{q}"]
                values=[v for v in values if v is not None]
                if not values:continue
                mean,sd,n=summarize(values);xs.append(q+shift(offset));means.append(mean);spreads.append(sd)
                statistics_rows.append(dict(plot="query-"+condition,group=f"Q{q}",engine=engine,metric="mean_success_latency_ms",mean=mean,sd=sd,valid_repetitions=n,unit="ms"))
            ax.bar(xs,means,width=bar_width,label=engine_label(engine))
            errors=[(x,y,s) for x,y,s in zip(xs,means,spreads) if s is not None]
            if errors:ax.errorbar(*zip(*errors),fmt="none",ecolor="black",capsize=2)
        ax.set_xticks(range(1,23),[f"Q{q}" for q in range(1,23)],rotation=45)
        ax.set_ylabel("ms; mean of per-repetition successful query means ± SD")
        ax.set_ylim(bottom=0)
        ax.set_title("Per-query time: "+label(rows[0]));ax.legend();fig.tight_layout()
        ax.text(.01,.98,"Missing bars: no successful measured samples",transform=ax.transAxes,va="top",fontsize=9)
        for ext in ("png","svg"):fig.savefig(output/("queries-"+condition+"-"+env[:4]+"."+ext),dpi=160)
        plt.close(fig)
    # Equal settings across scale only: don't pool different weights/clients/resources.
    for comparison,env in sorted({(r["comparison_key"],r["environment_key"]) for r in analytical}):
        rows=[r for r in analytical if (r["comparison_key"],r["environment_key"])==(comparison,env)]
        fig,ax=plt.subplots(figsize=(7,5))
        any_values=False
        for engine in engines:
            xs=[];ys=[];sd=[]
            for size in sorted({float(r["scale"]) for r in rows}):
                values=[number(r,"olap_mean_success_latency_ms") for r in rows if r["engine"]==engine and float(r["scale"])==size]
                values=[v for v in values if v is not None]
                if not values:continue
                mean,spread,n=summarize(values);xs.append(size);ys.append(mean);sd.append(spread);any_values=True
                statistics_rows.append(dict(plot="olap-scale-"+comparison,group=str(size),engine=engine,metric="olap_mean_success_latency_ms",mean=mean,sd=spread,valid_repetitions=n,unit="ms"))
            if xs:
                ax.plot(xs,ys,marker="o",label=engine_label(engine))
                errors=[(x,y,s) for x,y,s in zip(xs,ys,sd) if s is not None]
                if errors:ax.errorbar(*zip(*errors),fmt="none",ecolor="black",capsize=3)
        ax.set_xlabel("TPC-H scale factor" if rows[0].get("benchmark") == "tpch" else "warehouses");ax.set_ylabel("ms, successful query mean per repetition ± SD")
        ax.set_ylim(bottom=0)
        ax.set_title("Analytical time across sizes (sampled query mix)")
        if any_values:ax.legend()
        else:ax.text(.5,.5,"No successful analytical measurements",transform=ax.transAxes,ha="center")
        fig.tight_layout()
        for ext in ("png","svg"):fig.savefig(output/("olap-scale-"+comparison+"-"+env[:4]+"."+ext),dpi=160)
        plt.close(fig)
    metric_maps(plt, args.input, output, valid, statistics_rows)
    with (output/"statistics.csv").open("w",newline="",encoding="utf-8") as f:
        for row in statistics_rows:
            row["engine_label"] = engine_label(row["engine"])
        fields=["engine_label","plot","group","engine","metric","mean","sd","valid_repetitions","unit"]
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(statistics_rows)
    (output/"README.txt").write_text(
        f"Input experiments: {len(experiments)}; completed measurements included: {len(valid)}.\n"
        "PASS and PARTIAL measurements retained; failed, unsupported, interrupted and superseded attempts excluded with explicit reasons in inclusions.csv.\n"
        "CH interference and latency inflation are ratios of means in interference.csv. Other aggregated values use the mean of available repetition-level metrics, error bars are sample SD, n is in statistics.csv.\n"
        "With one repetition, SD is missing in statistics.csv and no error bar is drawn; it is not evidence of zero variability.\n"
        "No percentiles are pooled or calculated from aggregated percentiles. Missing latencies/resources are omitted, not zero.\n"
        "CH queries are weighted and timed TPC-H cycles serially, not guaranteed to execute in a short run. Missing query bars mean unobserved, not fast.\n"
        "Disabled workloads are omitted from their throughput/query plots; active workloads with zero observed completions retain their measured zero goodput.\n"
        "Container metrics include server, JVM, runner and cache during execution including warmup/drain. Legacy plots use JVM CPU/RSS. Retry conflicts are full-run counts.\n"
        "SQLite BUSY is not a framework retry in the pinned driver; the separate log plot prevents interpreting retry-count zero as no contention.\n"
        "Different setting/environment keys are separate categories. Cross-size aggregate query means depend on observed query mix; use matched per-query plots for comparisons.\n",
        encoding="utf-8")
    print(f"Plots and variability table: {output}")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
