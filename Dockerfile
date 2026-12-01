
# Stage 1: Compile the TPC-C data generator
FROM python:3.12.12-slim-bookworm AS tpcc-builder

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

COPY tpcd-c/generate_data/tpcc_load.c .

RUN gcc -std=c11 -O2 -Wall -Wextra -pedantic \
    tpcc_load.c -o /usr/local/bin/tpcc_load


# Stage 2: Python benchmark environment
FROM python:3.12.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BENCHMARK_DATA_DIR=/benchmark-data \
    DUCKDB_PATH=/benchmark-data/duckdb/tpcc.duckdb \
    SQLITE_PATH=/benchmark-data/sqlite/tpcc.db

WORKDIR /workspace

# Install Python dependencies
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Copy compiled C generator
COPY --from=tpcc-builder /usr/local/bin/tpcc_load /usr/local/bin/tpcc_load

# Copy benchmark scripts
COPY scripts ./scripts

# Create persistent data directories
RUN mkdir -p \
    /benchmark-data/duckdb \
    /benchmark-data/sqlite \
    /benchmark-data/csv

CMD ["python", "scripts/check_environment.py"]
