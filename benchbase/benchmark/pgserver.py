"""Private, invocation-local PostgreSQL cluster in the benchmark container."""
import contextlib
import os
from pathlib import Path
import subprocess
import tempfile


def url(database="trial", read_only=False):
    return ("jdbc:postgresql://127.0.0.1:5432/" + database +
            "?user=bench&connectTimeout=10&defaultRowFetchSize=1024" +
            ("&readOnly=true" if read_only else ""))


class Cluster:
    def __init__(self):
        import pwd
        # Keep PostgreSQL on the same local filesystem as embedded trial copies.
        # Each invocation owns only its new directory, including on resume.
        self.temporary = tempfile.TemporaryDirectory(
            prefix=".bench-pg-", dir=os.environ.get("BENCHMARK_DATA", "/benchmark-data"))
        self.root = Path(self.temporary.name)
        self.env = dict(os.environ, PGDATA=str(self.root/"data"), PGUSER="bench",
                        PGHOST="127.0.0.1", PGDATABASE="postgres", PGCONNECT_TIMEOUT="10")
        self.prefix = []
        if not os.getuid():
            self.prefix = ["runuser", "-u", "postgres", "--"]
            os.chown(self.root, pwd.getpwnam("postgres").pw_uid, -1)
        else:
            try:
                pwd.getpwuid(os.getuid())
            except KeyError:
                passwd = self.root/"passwd"
                passwd.write_text(f"bench:x:{os.getuid()}:{os.getgid()}::/tmp:/bin/sh\n")
                self.env.update(LD_PRELOAD="libnss_wrapper.so", NSS_WRAPPER_PASSWD=str(passwd),
                                NSS_WRAPPER_GROUP="/etc/group")
        self.run("initdb", "-U", "bench", "--encoding=UTF8", "--locale=C", "--auth=trust")
        self.templates = set()

    def run(self, *args):
        p = subprocess.run(self.prefix + list(args), env=self.env, cwd=self.root,
                           capture_output=True, text=True, timeout=300)
        if p.returncode:
            raise RuntimeError(f"{args[0]} failed: {p.stderr} {p.stdout}")
        return p.stdout.strip()

    def sql(self, sql):
        return self.run("psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c", sql)

    @contextlib.contextmanager
    def active(self, folder):
        log = self.root/"server.log"
        try:
            self.run("pg_ctl", "-w", "-l", str(log), "-o",
                     f"-h 127.0.0.1 -k {self.root} -c timezone=UTC", "start")
            self.run("pg_isready")
            self.sql("SELECT 1")
            yield
        finally:
            try:
                if (self.root/"data/postmaster.pid").exists():
                    self.run("pg_ctl", "-w", "-m", "fast", "stop")
            finally:
                if log.exists():
                    (folder/"postgres.log").write_bytes(log.read_bytes())
                    log.unlink()

    def prepare(self, key, load):
        self.template = "canonical_" + key
        if key not in self.templates:
            self.sql(f"DROP DATABASE IF EXISTS {self.template}")
            self.sql(f"CREATE DATABASE {self.template}")
            load(url(self.template))
            self.run("psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", self.template, "-c", "ANALYZE")
            self.sql(f"ALTER DATABASE {self.template} ALLOW_CONNECTIONS false")
            self.templates.add(key)

    @contextlib.contextmanager
    def clone(self):
        self.sql("DROP DATABASE IF EXISTS trial WITH (FORCE)")
        self.sql(f"CREATE DATABASE trial TEMPLATE {self.template}")
        try:
            yield None
        finally:
            self.sql("DROP DATABASE trial WITH (FORCE)")
