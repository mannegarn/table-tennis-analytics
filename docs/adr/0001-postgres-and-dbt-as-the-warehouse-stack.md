# 0001. Postgres and dbt as the warehouse and transform stack

## Status

Accepted (September 2026).

## Context

The original project and its datasets were built by hand in 2024, using SQLite,
hand-written transform SQL and file-based raw storage. It worked for a personal script,
but it mixed transformation logic across Python and SQL with no clear ownership.

The current version, in PostgreSQL and dbt, was built with modern LLM workflows.

The target is a portfolio-grade platform that demonstrates real analytics engineering:
a relational warehouse, a declarative transform layer with lineage and tests, and
ingestion that stays thin.

## Decision

- **PostgreSQL 16** is the warehouse, run locally in Docker. Two reasons: JSONB stores
  API payloads as sent and lets SQL read them, and a PostgreSQL database is easier to
  host later. Nothing is hosted today: the live app reads Parquet files (ADR 0014).
- **dbt** owns the transformations after raw landing. The exceptions are the narrow
  unpack SQL that feeds the download queues (ADR 0003) and the Glicko-2 ratings
  (ADR 0015).
- **Python** fetches from the source APIs, lands raw payloads, computes ratings and
  exports the dashboard files.
- **Polars** is used for notebooks, the dashboard and the Parquet export, not for
  collecting or transforming data.

## Consequences

**Positive**

- dbt brings lineage, documentation, tests and re-runnable transformations for free.
- Raw payloads are kept as sent, so a transform bug is fixable by re-running a model.
  The newest download replaces the old one, and older versions are not kept. An empty
  download never replaces real data.
- The dbt project is retargetable to BigQuery or Snowflake later by swapping the
  adapter and profile, with minor dialect changes.
- The stack is widely used in analytics engineering.

**Negative**

- Two languages and two tools to learn and maintain.
- dbt-postgres does not support Python models, so Polars cannot be used inside dbt.
  This is the direct reason for the ingestion and transform split.
- Local development requires Docker running.
