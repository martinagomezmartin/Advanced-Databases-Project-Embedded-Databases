# One Java build, both embedded JDBC drivers. No database server.
FROM eclipse-temurin:23.0.2_7-jdk-noble@sha256:7cb6c8eff24b3ef437ed54f73d62387ceb74a763f8b76891ce1f37bfd0f23454 AS build
WORKDIR /src
COPY . .
RUN sed -i 's/\r$//' mvnw && chmod +x mvnw && ./mvnw -B package -P duckdb,sqlite -DskipTests \
      -Dassembly.skipAssembly=true -Dmaven.gitcommitid.skip=true \
      org.apache.maven.plugins:maven-dependency-plugin:3.8.1:copy-dependencies \
      -DincludeScope=runtime -DoutputDirectory=/app/lib \
    && cp target/benchbase-2023-SNAPSHOT-duckdb.jar /app/benchbase.jar
RUN mkdir /app/classes && javac -proc:none -cp '/app/benchbase.jar:/app/lib/*' \
      -d /app/classes benchmark/PortableData.java
RUN find src benchmark config pom.xml mvnw .mvn Dockerfile docker-compose.yml .dockerignore -type f -print0 \
      | sort -z | xargs -0 sha256sum > /app/source-sha256.txt

FROM eclipse-temurin:23.0.2_7-jdk-noble@sha256:7cb6c8eff24b3ef437ed54f73d62387ceb74a763f8b76891ce1f37bfd0f23454 AS benchmark
RUN apt-get update && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
ENV TZ=UTC LANG=C.UTF-8 BENCHMARK_APP=/app BENCHMARK_DATA=/benchmark-data
WORKDIR /app
COPY --from=build /app/ /app/
COPY benchmark/ /app/benchmark/
COPY config/sqlite/chbenchmark_mixed.xml /app/config-template.xml
COPY config/plugin.xml /app/config/plugin.xml
ARG SOURCE_REVISION=unrecorded
LABEL org.opencontainers.image.revision=$SOURCE_REVISION
RUN printf '%s\n' "$SOURCE_REVISION" > /app/source-revision.txt
ENTRYPOINT ["python3", "/app/benchmark/run.py"]

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS analysis
COPY benchmark/analysis-requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY benchmark/analysis.py /app/analysis.py
ENV MPLCONFIGDIR=/tmp/matplotlib
ENTRYPOINT ["python", "/app/analysis.py"]
