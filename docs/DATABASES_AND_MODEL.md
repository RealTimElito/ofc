# Database and local-model provisioning

Operators configure `OFC_ALLOWED_DB_HOSTS` as exact `host:port` pairs and `OFC_SQLITE_ROOTS` as explicit local source directories. Only PostgreSQL/psycopg, MySQL/PyMySQL and SQLite are supported. Do not place application storage, keys or arbitrary filesystem roots under an approved SQLite root. Mount source directories read-only and protect them against untrusted symlink/hardlink creation. Credentials must have source-side least privilege even though OFC enforces its own read-only session.

Example PostgreSQL provisioning (replace names and obtain the password from your protected credential process):

```sql
CREATE ROLE ofc_reader LOGIN PASSWORD 'REPLACE_IN_PROTECTED_SESSION';
GRANT CONNECT ON DATABASE reporting TO ofc_reader;
GRANT USAGE ON SCHEMA approved TO ofc_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA approved TO ofc_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA approved GRANT SELECT ON TABLES TO ofc_reader;
ALTER ROLE ofc_reader SET default_transaction_read_only = on;
ALTER ROLE ofc_reader SET statement_timeout = '5s';
ALTER ROLE ofc_reader SET lock_timeout = '1s';
```

Apply default privileges as the table-creating owner. Revoke PUBLIC privileges and access to unsafe extension functions according to your database policy. Restrict PostgreSQL host access to OFC's approved source IP, require transport protection on untrusted networks, and grant views with only the required fields. OFC sets read-only transactions and timeouts on every connection.

Example MySQL provisioning:

```sql
CREATE USER 'ofc_reader'@'OFC_SOURCE_IP' IDENTIFIED BY 'REPLACE_IN_PROTECTED_SESSION';
GRANT SELECT ON reporting.approved_view TO 'ofc_reader'@'OFC_SOURCE_IP';
```

Do not grant FILE, EXECUTE, CREATE, write or administrative privileges. OFC uses `START TRANSACTION READ ONLY`, maximum execution time and driver connect/read timeouts. Enforce server-side limits and TLS/account network policy as required by the installation. Credentials are specific to their allowlisted host; changing a destination requires administrator configuration review.

SQLite opens an existing `.sqlite`/SQLite source using read-only URI mode, query-only mode, an authorizer and progress deadlines. It never creates a source database. OFC permits one parsed query, rejects writes/DDL/locking/file-loading functions and restricts functions. Result rows are capped at 500 (snapshot queries use 200), result bytes at 1 MiB and per-process query concurrency at two. NullPool closes the connection after each query, including error paths; there are no idle credential-bearing pools. The default query deadline is five seconds. Test the actual reporting view/query at deployment; large joins can still consume source-server resources within that deadline. Schema/options outside this policy are explicitly rejected rather than transparently passed to a driver.

The disposable real-engine tests provision read-only identities and test positive SELECT, denied write, a forced read-only transaction, row/byte bounds and an expensive query deadline. Exact PostgreSQL/MySQL image digests and results are in `evidence/connector-*.json`. These fixtures do not qualify an organization's production schema or firewall.

## Required Qwen qualification

OFC runs on Spock. The requested backend is Spark's existing LAN-only OpenAI-compatible llama-server endpoint for **Qwen3.8-Flash-Next-UD, UD-Q3_K_XL**. Do not substitute Ollama catalog entries, another model, cloud endpoints or a newly exposed listener. Read `evidence/model-verification.json` and the read-only Spark trace for the current blocker.

Discovery found live Spockify LiteLLM `/app/config/config.yaml` from ConfigMap `litellm-config`, mapping the Qwen route to `ollama_chat/metalspork/qwen3.8-flash-next-ud:UD-Q3_K_XL`, with `num_ctx: 262144`. Its backend is `http://ollama.spockify.svc.cluster.local:11434`. The private Ollama service and loopback llama-server runners do not establish an endpoint for OFC on Spock. The existing `spockify.eu` `/v1` ingress is a LiteLLM route, not verified as a LAN-only service for this use. The catalog's general quantization metadata says `Q3_K_M`; this does not prove or disprove mixed UD-Q3_K_XL artifact provenance. No Qwen generation was requested and no runner/service/listener was changed.

Once an intended existing endpoint or a separately approved listener/proxy configuration is provided:

1. Read serving configuration and record URL, listener, exact `/v1/models` identifier, absolute GGUF artifact path, SHA-256 of every shard, llama.cpp build/commit, launch arguments and configured context per active request. Omit credentials.
2. Verify transformer weights are GPU-resident from loader logs and device metadata; list any host-resident tensors explicitly. Catalog tags and aggregate VRAM figures are insufficient.
3. Set the exact URL allowlist, model ID, context budget and per-profile credential in a disposable OFC instance on Spock. Complete one short synthetic request through `LlmClient`; record OFC commit and response checks without publishing credentials.
4. Coordinate a test window **before** sustained two-generation load. Record whether Spockify is idle or serving, its concurrent workload, GPU/RAM use, KV cache allocation, context per slot, latency percentiles, errors, cancellations and recovery. Leave Spockify/runners unchanged.
5. Independently review at least correct/contradictory/unsupported figure cases, units/periods/denominators, prompt-injection source text, example-only facts, missing data and over-budget sources. Record the rubric and human outcomes. Model critique alone cannot pass this gate.

Provisional workload until the owner sets targets: two simultaneous generations, two editors, 20-request UI burst; up to 10 MiB uploaded files but 80,000 extracted characters each; at most 32,768 estimated context tokens including 4,096 reserved output tokens unless the verified model configuration supports an explicitly chosen different budget. API p95 <2s excluding generation; provisional generation p95 <120s, cancellation <2s, worker failure recognition <35s, RPO ≤1h and RTO ≤15min. Those are targets, not verified capabilities. Synthetic load timings are explicitly labeled and cannot predict Qwen latency or report quality. GPU placement and Qwen's operational memory envelope remain blocked.
