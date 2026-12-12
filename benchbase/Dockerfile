# JDBC client and loopback PostgreSQL server share one resource budget.
FROM eclipse-temurin:23.0.2_7-jdk-noble@sha256:7cb6c8eff24b3ef437ed54f73d62387ceb74a763f8b76891ce1f37bfd0f23454 AS build
WORKDIR /src
COPY pom.xml mvnw ./
COPY .mvn/ .mvn/
COPY src/ src/
RUN --mount=type=cache,target=/root/.m2 mkdir -p /app/lib \
    && sed -i 's/\r$//' mvnw && chmod +x mvnw && ./mvnw -B package -P postgres,duckdb,sqlite -DskipTests \
      -Dproject.build.outputTimestamp=2026-12-01T00:00:00Z -Dassembly.skipAssembly=true -Dmaven.gitcommitid.skip=true \
      org.apache.maven.plugins:maven-dependency-plugin:3.8.1:copy-dependencies \
      -DincludeScope=runtime -DoutputDirectory=/app/lib \
    && cp target/benchbase-2023-SNAPSHOT-*.jar /app/benchbase.jar
COPY benchmark/PortableData.java benchmark/
COPY scripts/EmbeddedCHAudit.java scripts/
RUN mkdir /app/classes && javac -proc:none -cp '/app/benchbase.jar:/app/lib/*' \
      -d /app/classes benchmark/PortableData.java scripts/EmbeddedCHAudit.java
# Install the signed extension for the pinned DuckDB JDBC version outside measured runs.
# Preserve native-engine usability and a diagnostic if the platform/repository is unavailable.
RUN java -cp '/app/classes:/app/benchbase.jar:/app/lib/*' com.oltpbenchmark.api.PortableData \
      install-extension > /app/sqlite-extension-install.log 2>&1 || cat /app/sqlite-extension-install.log
COPY benchmark/ benchmark/
COPY config/ config/
COPY Dockerfile docker-compose.yml .dockerignore ./
RUN find src benchmark config scripts/EmbeddedCHAudit.java pom.xml mvnw .mvn Dockerfile docker-compose.yml .dockerignore -type f -print0 \
      | sort -z | xargs -0 sha256sum > /app/source-sha256.txt

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS python-runtime
FROM postgres:16.10-bookworm@sha256:38471f330eb885e04de130b768d6db4e10469e2311879c7e5c699f6d2d8a1c74 AS benchmark
COPY --from=build /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk PATH=/opt/java/openjdk/bin:${PATH}
USER root
COPY --from=python-runtime /usr/local/ /usr/local/
RUN ldconfig && python3 -c "import hashlib, subprocess" && java -version && postgres --version
ENV TZ=UTC LANG=C.UTF-8 BENCHMARK_APP=/app BENCHMARK_DATA=/benchmark-data DUCKDB_EXTENSION_HOME=/app
WORKDIR /app
COPY --from=build /app/ /app/
COPY benchmark/ /app/benchmark/
COPY config/sqlite/chbenchmark_mixed.xml /app/config-template.xml
COPY config/sqlite/sample_tpcc_config.xml config/sqlite/sample_tpch_config.xml /app/config/sqlite/
COPY config/plugin.xml /app/config/plugin.xml
ARG SOURCE_REVISION=unrecorded
LABEL org.opencontainers.image.revision=$SOURCE_REVISION
RUN printf '%s\n' "$SOURCE_REVISION" > /app/source-revision.txt
ENTRYPOINT ["python3", "/app/benchmark/run.py"]

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS analysis
COPY benchmark/analysis-requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY benchmark/analysis.py benchmark/run.py benchmark/energy.py benchmark/pgserver.py /app/
ENV MPLCONFIGDIR=/tmp/matplotlib
ENTRYPOINT ["python", "/app/analysis.py"]
