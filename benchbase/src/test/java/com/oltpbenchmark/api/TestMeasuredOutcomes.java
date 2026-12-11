package com.oltpbenchmark.api;

import static org.junit.Assert.*;

import com.oltpbenchmark.*;
import com.oltpbenchmark.types.*;
import com.oltpbenchmark.util.ResultWriter;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;
import org.apache.commons.cli.*;
import org.apache.commons.configuration2.XMLConfiguration;
import org.junit.Test;

public class TestMeasuredOutcomes {
  public static class Probe extends Procedure {}

  private Results measuredResults() {
    List<LatencyRecord.Sample> samples = new ArrayList<>();
    for (TransactionStatus status :
        new TransactionStatus[] {
          TransactionStatus.SUCCESS,
          TransactionStatus.ERROR,
          TransactionStatus.USER_ABORTED,
          TransactionStatus.UNKNOWN
        }) {
      samples.add(new LatencyRecord.Sample(1, System.nanoTime(), 10, 0, 1, status));
    }
    return new Results(
        State.EXIT,
        0,
        1000000000L,
        samples.size(),
        DistributionStatistics.computeStatistics(new int[] {10, 10, 10, 10}),
        samples);
  }

  @Test
  public void goodputUsesMeasuredSuccessfulOutcomesOnly() {
    Results results = measuredResults();
    results.getSuccess().put(TransactionType.INVALID, 100); // full-run/warmup histogram
    assertEquals(4.0, results.requestsPerSecondThroughput(), 0);
    assertEquals(1.0, results.requestsPerSecondGoodput(), 0);
    assertEquals(TransactionStatus.UNKNOWN, new LatencyRecord.Sample(1, 0, 10, 0, 1).getStatus());
  }

  @Test
  public void latencyRecordRetainsOutcome() {
    LatencyRecord record = new LatencyRecord(1000);
    record.addLatency(1, 2000, 12000, 0, 1, TransactionStatus.ERROR);
    assertEquals(TransactionStatus.ERROR, record.iterator().next().getStatus());
  }

  @Test
  public void rawCsvIsLocaleIndependentAndContainsOutcome() throws Exception {
    Locale previous = Locale.getDefault();
    try {
      Locale.setDefault(Locale.GERMANY);
      XMLConfiguration conf = new XMLConfiguration();
      conf.setProperty("type", "SQLITE");
      CommandLine cli =
          new DefaultParser()
              .parse(new Options().addOption("b", true, "benchmark"), new String[] {"-b", "tpcc"});
      ByteArrayOutputStream bytes = new ByteArrayOutputStream();
      ResultWriter writer = new ResultWriter(measuredResults(), conf, cli);
      try (PrintStream output = new PrintStream(bytes, true, StandardCharsets.UTF_8)) {
        writer.writeRaw(List.of(new TransactionType(Probe.class, 1, false, 0, 0)), output);
      }
      String[] lines = bytes.toString(StandardCharsets.UTF_8).split("\\R");
      assertTrue(lines[0].endsWith("Transaction Status"));
      for (String line : lines) assertEquals(7, line.split(",").length);
      assertTrue(lines[1].endsWith(",SUCCESS"));
      assertTrue(lines[2].endsWith(",ERROR"));
      assertTrue(lines[3].endsWith(",USER_ABORTED"));
      assertTrue(lines[1].split(",")[2].trim().matches("-?\\d+\\.\\d+"));
    } finally {
      Locale.setDefault(previous);
    }
  }

  @Test
  public void exhaustedRetriesRollBackAndRecordOneTerminalError() throws Exception {
    Class.forName("org.hsqldb.jdbc.JDBCDriver");
    String url = "jdbc:hsqldb:mem:retry-audit-" + UUID.randomUUID();
    try (Connection c = DriverManager.getConnection(url);
        Statement stmt = c.createStatement()) {
      stmt.execute("CREATE TABLE probe(value INTEGER)");
      stmt.execute("INSERT INTO probe VALUES(0)");
      WorkloadConfiguration cfg = new WorkloadConfiguration();
      cfg.setDatabaseType(DatabaseType.HSQLDB);
      cfg.setBenchmarkName("tpcc");
      cfg.setUrl(url);
      cfg.setMaxRetries(3);
      TransactionType type = new TransactionType(Probe.class, 1, false, 0, 0);
      cfg.setTransTypes(new TransactionTypes(new ArrayList<>(List.of(type))));
      cfg.initializeState(new BenchmarkState(1));
      class FailingWorker extends Worker<com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark> {
        int attempts;

        FailingWorker() {
          super(new com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark(cfg), 0);
        }

        @Override
        protected TransactionStatus executeWork(Connection connection, TransactionType transaction)
            throws SQLException {
          attempts++;
          try (Statement update = connection.createStatement()) {
            update.executeUpdate("UPDATE probe SET value=value+1");
          }
          throw new SQLException("Injected serialization failure", "40001", 0);
        }
      }
      FailingWorker worker = new FailingWorker();
      try {
        worker.doWork(DatabaseType.HSQLDB, type);
        assertEquals(3, worker.attempts);
        assertEquals(3, worker.getTransactionRetryHistogram().getSampleCount());
        assertEquals(1, worker.getTransactionErrorHistogram().getSampleCount());
        assertEquals(0, worker.getTransactionSuccessHistogram().getSampleCount());
        assertEquals(TransactionStatus.ERROR, worker.getLastTransactionStatus());
        try (ResultSet rs = stmt.executeQuery("SELECT value FROM probe")) {
          assertTrue(rs.next());
          assertEquals(0, rs.getInt(1));
        }
      } finally {
        worker.tearDown();
      }
      stmt.execute("SHUTDOWN");
    }
  }
}
