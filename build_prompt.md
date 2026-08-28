```text
Build a production-quality but intentionally simple Python framework for continuously collecting raw Coinbase BTC-USD Level 2 order book data, converting the raw capture into correct day-level L2 Parquet files, and uploading those Parquet files to Google Drive.

The design goal is:

- robust enough for multi-day / multi-week unattended collection
- easy to understand and debug
- minimal dependencies
- no unnecessary abstractions, microservices, databases, message queues, Docker/Kubernetes, or overly generic architecture
- prioritize not losing raw data over real-time feature engineering
- preserve enough raw information that the data can be audited and reprocessed later
- produce clean day-level Parquet files suitable for downstream L2 reconstruction and quantitative research

Use the Coinbase Exchange WebSocket:

wss://ws-feed.exchange.coinbase.com

Subscribe to:

- product: BTC-USD
- channel: level2

Coinbase L2 semantics are important:

1. On subscription, Coinbase sends a `snapshot` message:

   {
     "type": "snapshot",
     "product_id": "BTC-USD",
     "bids": [["price", "size"], ...],
     "asks": [["price", "size"], ...]
   }

2. Subsequent messages are `l2update`:

   {
     "type": "l2update",
     "product_id": "BTC-USD",
     "time": "...",
     "changes": [
       ["buy", "price", "size"],
       ["sell", "price", "size"]
     ]
   }

3. The `size` in an L2 update is the NEW AGGREGATE SIZE at that price level, NOT a delta.

4. If size == 0, that price level should be removed from the reconstructed book.

5. L2 has no per-order identity:
   - no order_id
   - no maker_order_id
   - no taker_order_id
   - no ord_type

Do not invent L3 fields for L2 data.


==================================================
0. IMPLEMENTATION DIRECTORY
==================================================

Implement the entire framework inside an existing directory named:

collector/

Do not create a separate top-level project directory outside `collector/`.

The `collector/` directory already contains a Google Drive folder/mount that should be used as the upload destination.

Before coding:

1. inspect the existing contents of `collector/`
2. identify the existing Google Drive folder/path inside it
3. reuse that existing Drive location rather than creating a new arbitrary Drive path
4. preserve any unrelated existing files
5. keep all collector source code, local staging directories, logs, tests, and metadata under `collector/`

A reasonable structure is:

collector/
    coinbase_collector/
        __init__.py
        config.py
        collector.py
        writer.py
        processor.py
        uploader.py
        models.py
        main.py

    data/
        raw/
            active/
            ready/
            processed/
            failed/
        parquet/
            staging/
            ready/
            uploaded/
        metadata/
        logs/

    tests/

    <existing Google Drive folder>/
        BTC-USD/
            YYYY/
                MM/
                    BTC-USD_YYYY-MM-DD_l2.parquet
                    BTC-USD_YYYY-MM-DD_l2.meta.json

    requirements.txt
    README.md

Do not assume the name of the existing Google Drive folder before inspecting `collector/`.

Once identified, make its path the default `google_drive_destination` in configuration, while still allowing it to be overridden.

Raw JSON files should remain in local staging under:

collector/data/...

Only validated day-level Parquet files and their metadata sidecars should be copied into the existing Google Drive folder.

Do not continuously write raw JSON or active Parquet files into the Google Drive folder.

Work only inside the existing `collector/` directory.

Do not overwrite or restructure unrelated existing files.


==================================================
1. OVERALL ARCHITECTURE
==================================================

Use a simple pipeline:

Coinbase WebSocket
    |
    v
async receiver
    |
    v
bounded queue
    |
    v
raw local JSONL compressed chunks
    |
    v
daily processor
    |
    v
day-level L2 Parquet
    |
    v
local validation
    |
    v
Google Drive
    |
    v
optional local archive / raw cleanup

The collector and processor should be separate enough that a processing failure cannot stop WebSocket ingestion.

Primary priority:

never silently lose market data.

Do not reconstruct microstructure features during collection.


==================================================
2. RAW DATA PRESERVATION
==================================================

Save every received WebSocket message essentially as-is.

For every raw message, attach collector-side metadata:

- _recv_ts_ns: local receive timestamp from time.time_ns()
- _session_id: unique identifier for current WebSocket connection
- _collector_version
- _message_index: monotonic message number within the session

Do not discard unknown message types.

Save:
- subscription responses
- snapshots
- l2updates
- errors
- any other Coinbase messages

The collector's responsibility is:

Coinbase -> durable local raw capture.

Do not calculate:

- spread
- mid
- microprice
- OFI
- imbalance
- top-N book
- sampled snapshots
- features

Those belong downstream.


==================================================
3. RAW FILE FORMAT
==================================================

Use compressed JSON Lines.

Preferred:

.jsonl.gz

Use gzip unless zstandard adds clear value without complicating installation.

Rotate raw files every 5 minutes.

Example:

collector/data/raw/ready/
  BTC-USD/
    2026-08-28/
      09/
        BTC-USD_20260828_090000_session_xxx.jsonl.gz
        BTC-USD_20260828_090500_session_xxx.jsonl.gz

Each file should:

- be written locally first
- be flushed regularly
- be cleanly closed
- be atomically renamed/moved when finalized

Never write active files directly to Google Drive.


==================================================
4. L2 DAY-LEVEL PARQUET SCHEMA
==================================================

Create one Parquet file per UTC trading day.

Example:

BTC-USD_2026-08-28_l2.parquet

Use a normalized event-level L2 schema similar in spirit to an L3 dataset, but appropriate for aggregate price-level data.

Required columns:

symbol
received_at_ns
exchange_timestamp
event_timestamp
event_type
side
price
qty
session_id
message_index
change_index

Definitions:

symbol
    string
    Example:
    "BTC-USD"

received_at_ns
    int64
    Local collector timestamp from time.time_ns().
    Useful for ordering, latency diagnostics, and fallback timing.

exchange_timestamp
    timestamp[ns, UTC], nullable
    Derived from Coinbase's `time` field when available.
    Snapshot messages may not contain an exchange timestamp.

event_timestamp
    timestamp[ns, UTC]
    Preferred research timestamp.
    Use exchange_timestamp when available.
    If unavailable, use received_at_ns converted to UTC.

    Do not silently pretend receive time is exchange time.
    Preserve both columns.

event_type
    categorical/string
    Allowed primary values:
    - "snapshot"
    - "l2update"

side
    categorical/string
    Preserve Coinbase semantics:
    - "buy" = bid side
    - "sell" = ask side

price
    numeric
    Prefer float64 for simplicity/performance unless there is a strong reason to use decimal.

qty
    numeric

    IMPORTANT:
    this is the aggregate quantity AFTER the update at this price level.

    It is NOT a quantity delta.

    qty == 0 means remove this price level.

session_id
    string
    Identifies the WebSocket session.

message_index
    int64
    Monotonic message index within session.

change_index
    int32/int64
    Position of this price-level change inside the source message.

    For snapshot rows, assign a deterministic sequence index.
    For l2update, preserve the ordering of entries in `changes`.

Optional useful columns:

source_message_type
raw_file
is_snapshot

But do not add unnecessary columns.

Explicitly DO NOT include:

- order_id
- trade_id
- ord_type

unless a separate trade/L3 feed is added later.


==================================================
5. CORRECT SNAPSHOT CONVERSION
==================================================

A Coinbase snapshot looks like:

{
  "type": "snapshot",
  "product_id": "BTC-USD",
  "bids": [
    ["10101.10", "0.45054140"]
  ],
  "asks": [
    ["10102.55", "0.57753524"]
  ]
}

Explode the snapshot into one Parquet row per price level.

Example output conceptually:

BTC-USD | recv_ns | null | fallback_ts | snapshot | buy  | 10101.10 | 0.45054140 | session_x | 1 | 0
BTC-USD | recv_ns | null | fallback_ts | snapshot | sell | 10102.55 | 0.57753524 | session_x | 1 | 1

All snapshot rows may share:

- received_at_ns
- session_id
- message_index

Snapshot is the initial full state for that session.

Do not reconstruct another synthetic snapshot during conversion.


==================================================
6. CORRECT L2UPDATE CONVERSION
==================================================

Example input:

{
  "type": "l2update",
  "product_id": "BTC-USD",
  "time": "2026-08-28T13:01:02.123456Z",
  "changes": [
    ["buy", "100000.00", "0.80"],
    ["sell", "100010.00", "0"]
  ]
}

Produce two normalized rows:

BTC-USD | ... | time | time | l2update | buy  | 100000.00 | 0.80 | ... | change_index=0
BTC-USD | ... | time | time | l2update | sell | 100010.00 | 0.00 | ... | change_index=1

The qty values are absolute post-update level sizes.

Do NOT compute:

new_qty = old_qty + qty

That would be wrong.

Downstream reconstruction should instead do:

if qty > 0:
    book[side][price] = qty
else:
    delete book[side][price]


==================================================
7. MESSAGE ORDERING
==================================================

Preserve ordering carefully.

Within one raw file:
- preserve arrival order

Within one session:
- message_index must be monotonic

Within one message:
- change_index must preserve the source array order

For Parquet, preserve deterministic replay order based on:

1. received_at_ns
2. session_id where needed
3. message_index
4. change_index

Do not reorder events only by exchange_timestamp because:

- timestamps can collide
- snapshots may not have exchange timestamps
- receive ordering is useful for deterministic replay


==================================================
8. DAILY PARQUET CONSTRUCTION
==================================================

At the end of each UTC day, or after a configurable delay such as 5-10 minutes into the next UTC day:

1. identify all finalized raw files belonging to the previous UTC day
2. parse them sequentially
3. validate JSON
4. normalize Coinbase snapshot/l2update messages
5. explode messages into L2 event rows
6. preserve ordering
7. write a temporary Parquet file
8. validate the Parquet file
9. atomically finalize it
10. upload finalized Parquet to Google Drive

Use:

pyarrow

Preferred Parquet compression:

zstd

Example:

collector/data/parquet/ready/
  BTC-USD/
    BTC-USD_2026-08-28_l2.parquet

Do not upload each raw JSON chunk to Google Drive under normal operation.

Upload the day-level Parquet instead.


==================================================
9. RAW RETENTION POLICY
==================================================

Do NOT delete raw files immediately after creating Parquet.

Use this lifecycle:

raw/ready/
    |
    v
daily conversion
    |
    v
validated Parquet
    |
    v
successful Drive upload
    |
    v
mark raw files as processed

Only after:

- Parquet validation succeeds
- Drive upload succeeds
- destination verification succeeds

may raw files become eligible for deletion.

Make raw retention configurable.

Example:

retain_raw_days = 3 or 7

Recommended:
keep raw JSON locally for several days as a recovery buffer.

Never delete the only recoverable raw copy before verifying the Parquet upload.


==================================================
10. PARQUET VALIDATION
==================================================

Before upload, validate:

- file opens successfully with pyarrow
- expected schema exists
- row count > 0
- symbol is BTC-USD
- side is only buy/sell for normalized L2 rows
- qty >= 0
- price > 0
- received_at_ns is non-null
- session_id is non-null
- message_index is non-null
- change_index is non-null

Check that the daily file contains at least one snapshot for every WebSocket session that successfully subscribed to level2.

If a session has l2updates but no snapshot:

- flag the session/day as potentially invalid
- do not silently treat it as reconstructable
- write a data-quality warning

Generate a daily metadata sidecar:

BTC-USD_2026-08-28_l2.meta.json

Include:

date
symbol
row_count
snapshot_rows
update_rows
session_count
session_ids
raw_file_count
first_received_at_ns
last_received_at_ns
disconnect_count
reconnect_count
malformed_message_count
parquet_size_bytes
sha256
processing_status
upload_status
warnings


==================================================
11. GOOGLE DRIVE UPLOAD
==================================================

The project is already located inside:

collector/

and `collector/` already contains a Google Drive folder/mount.

Before implementation:

- inspect the existing directory structure
- locate that Drive folder
- configure it as the default upload target

Do not create another Google Drive directory unless the existing one cannot be identified.

The intended flow is:

collector/data/raw/...
        |
        v
collector/data/parquet/ready/...
        |
        v
validate + checksum
        |
        v
collector/<existing_google_drive_folder>/BTC-USD/YYYY/MM/

Example destination:

collector/<existing_google_drive_folder>/BTC-USD/2026/08/
    BTC-USD_2026-08-28_l2.parquet
    BTC-USD_2026-08-28_l2.meta.json

Do not write Parquet directly into the Drive folder.

Instead:

- fully build locally
- close
- validate
- checksum
- copy

After copy:

- confirm destination exists
- verify file size
- preferably verify checksum if practical

Only then mark upload as successful.

If Drive is unavailable:

- collection continues
- processing continues if local disk space permits
- Parquet remains in ready/
- uploader retries later

Google Drive failure must never stop live WebSocket ingestion.


==================================================
12. CONNECTION MANAGEMENT
==================================================

Implement robust reconnection.

On each connection:

- create a NEW session_id
- reset message_index to 0
- subscribe to BTC-USD level2
- save all received messages

On disconnect:

create a synthetic local collector event such as:

{
  "_collector_event": "disconnect",
  "_recv_ts_ns": ...,
  "_session_id": "...",
  "_message_index": ...,
  "error_type": "...",
  "error_message": "..."
}

Reconnect automatically.

Use exponential backoff:

1s
2s
4s
8s
16s
30s max

Reset backoff after a reasonably stable connection.

Every reconnect creates a new session.

The new session must wait for and preserve its new Coinbase snapshot.

Do not assume book continuity across sessions.


==================================================
13. DISCONTINUITY SEMANTICS
==================================================

This is critical.

The offline dataset must make gaps obvious.

A valid reconstructable interval is:

snapshot
-> l2update
-> l2update
-> ...
-> disconnect

After disconnect:

old book state is INVALID.

Then:

reconnect
-> new session_id
-> new snapshot
-> l2update
-> ...

Never bridge two sessions by carrying the old reconstructed book into the new one.

The Parquet session_id must make these boundaries explicit.

Optionally produce:

collector/data/metadata/sessions.parquet

Columns:

symbol
session_id
connected_at_ns
first_message_ns
snapshot_received_at_ns
last_message_ns
disconnect_at_ns
messages_received
disconnect_reason
reconnect_attempts
valid_snapshot
raw_files
date


==================================================
14. TIMEOUT / DEAD CONNECTION DETECTION
==================================================

Configure WebSocket ping/pong.

Reasonable defaults:

ping_interval = 20 seconds
ping_timeout = 20 seconds

If no market message arrives for an unusually long time:

- log warning
- inspect connection health

Do not reconnect aggressively solely because trading activity is low.

A dead socket / failed ping should reconnect.


==================================================
15. GRACEFUL SHUTDOWN
==================================================

Handle:

- Ctrl+C
- SIGTERM where supported

On shutdown:

1. stop receiving
2. drain writer queue
3. flush current raw file
4. close gzip stream
5. fsync finalized file if practical
6. atomically move active file to ready/
7. stop uploader cleanly
8. stop processor cleanly
9. log final counters

Do not leave partially written finalized files.


==================================================
16. LOGGING
==================================================

Use standard Python logging.

Log to:

- console
- rotating log file

Important events:

startup
connection attempt
connected
subscription sent
snapshot received
session ID
raw file opened
raw file rotated
messages written
disconnect
reconnect
JSON parse issue
processing started
processing finished
Parquet validated
Drive upload success/failure
shutdown
critical filesystem failure

Do NOT log every market message.


==================================================
17. HEALTH METRICS
==================================================

Keep simple in-process counters:

total_messages
session_messages
bytes_written
reconnect_count
raw_files_completed
parquet_days_completed
upload_successes
upload_failures
processing_failures
last_message_receive_time
writer_queue_size

Every 60 seconds print/log one concise health line.

Example:

HEALTH session=abc123 msgs=1234567 session_msgs=123456 reconnects=2 queue=12 raw_ready=3 parquet_ready=1 last_msg_age=0.03s

No Prometheus server.


==================================================
18. ERROR HANDLING
==================================================

Differentiate:

- WebSocket disconnect
- WebSocket timeout
- JSON decode error
- local disk write error
- raw file corruption
- Parquet processing error
- Parquet validation failure
- Google Drive copy failure
- unexpected fatal exception

Malformed JSON:

- do not crash collector
- preserve raw string in an error record if possible
- continue

Local disk write failure:

- CRITICAL
- do not silently drop data
- stop collector cleanly if durable writing is no longer possible

Disk nearly full:

- monitor free disk space periodically
- warn at configurable threshold, e.g. 20 GB
- critical at lower threshold, e.g. 5 GB
- never delete unprocessed raw data automatically just to continue collecting unless explicitly configured

Drive failure:

- non-critical
- retry later

Processing failure:

- non-critical to live collector
- move/mark failed processing state
- keep raw files
- retry later


==================================================
19. CONCURRENCY MODEL
==================================================

Use asyncio.

Recommended tasks:

1. WebSocket receiver
2. raw writer
3. uploader
4. health logger

Daily processor may be:

- a lightweight scheduled asyncio task
or
- a separate callable invoked after day rollover

Use a bounded asyncio.Queue between receiver and writer.

Architecture:

WebSocket recv
    |
    v
bounded Queue
    |
    v
single writer

The queue protects socket reception from short disk stalls.

Do NOT silently drop messages if queue fills.

If queue remains full beyond a timeout:

- log CRITICAL
- shut down rather than silently losing data

Keep only one task writing the active raw file.


==================================================
20. ATOMIC FILE HANDLING
==================================================

Use file lifecycle names such as:

.active
.tmp
final .jsonl.gz

Example:

BTC-USD_20260828_090000_session_abc.jsonl.gz.active

On successful close:

flush
close
optional fsync

rename atomically to:

BTC-USD_20260828_090000_session_abc.jsonl.gz

Then move to ready/.

Parquet similarly:

BTC-USD_2026-08-28_l2.parquet.tmp

After successful write + validation:

rename to:

BTC-USD_2026-08-28_l2.parquet

Never let the uploader upload:

- `.active`
- `.tmp`

files.


==================================================
21. CONFIGURATION
==================================================

Use one explicit dataclass-based config.

Example fields:

websocket_url
product_id
channels
rotation_minutes

local_data_root

google_drive_destination
upload_enabled

retain_raw_days
retain_uploaded_parquet_locally

writer_queue_maxsize
writer_queue_timeout

flush_interval_seconds
health_log_interval_seconds

ping_interval
ping_timeout

reconnect_initial_seconds
reconnect_max_seconds

disk_warning_free_gb
disk_critical_free_gb

daily_processing_delay_minutes

log_level

Avoid YAML unless clearly necessary.

The default Google Drive destination should be derived from the existing Drive folder discovered inside `collector/`, but allow configuration override.


==================================================
22. PROJECT STRUCTURE
==================================================

Keep the codebase small.

Preferred:

collector/
    coinbase_collector/
        __init__.py
        config.py
        collector.py
        writer.py
        processor.py
        uploader.py
        models.py
        main.py

    data/
        raw/
            active/
            ready/
            processed/
            failed/
        parquet/
            staging/
            ready/
            uploaded/
        metadata/
        logs/

    tests/
        test_writer.py
        test_processor.py
        test_uploader.py
        test_reconnect.py

    <existing Google Drive folder>/

    requirements.txt
    README.md

Do not create more modules unless justified.


==================================================
23. PROCESSOR IMPLEMENTATION DETAILS
==================================================

The processor must be streaming/chunked.

Do not load an entire potentially huge day of raw JSON into RAM.

Process raw files sequentially.

Accumulate normalized rows in reasonably sized batches.

Write Parquet using:

pyarrow.parquet.ParquetWriter

Suggested normalized-row batch size:

100k-1M rows

Use a stable Arrow schema from the first batch.

Be careful that one snapshot can contain thousands of levels.

Do not assume one WebSocket message maps to one Parquet row.

Mapping:

snapshot:
1 message -> many price-level rows

l2update:
1 message -> len(changes) rows


==================================================
24. NUMERIC REPRESENTATION
==================================================

Choose one approach and document it.

Preferred for simplicity/performance:

float64 for price and qty

Alternative:

Arrow decimal types

For this research collector, float64 is acceptable if implemented consistently.

Do NOT repeatedly parse price into float and then format back to strings.

Keep raw JSON as the audit source for exact original decimal strings during the raw retention period.


==================================================
25. TIMESTAMP HANDLING
==================================================

All timestamps must be UTC internally.

received_at_ns:

int64 Unix epoch nanoseconds.

exchange_timestamp:

parse Coinbase ISO-8601 `time` to UTC.

event_timestamp:

exchange_timestamp if available,
otherwise receive timestamp.

Never use local machine timezone in stored research timestamps.

Directory/day partitioning must use UTC.


==================================================
26. DATA-QUALITY CHECKS
==================================================

For each day, compute:

- total WebSocket messages
- normalized L2 rows
- snapshots
- l2updates
- sessions
- sessions with snapshot
- sessions missing snapshot
- disconnect count
- malformed messages
- first/last timestamp
- duplicate raw message indices
- non-monotonic message index
- negative qty
- invalid price
- unknown side

Do not "fix" questionable data silently.

Record warnings in metadata.


==================================================
27. RECOVERY AFTER CRASH
==================================================

On startup:

scan raw/active/ for abandoned `.active` files.

Try to determine whether gzip content is recoverable.

Do not blindly append to an abandoned compressed file.

Preferred:

- quarantine abandoned active file
- log it
- preserve it
- start a new file/session

Do not silently delete it.

Also scan:

- raw/ready/
- parquet/ready/

Resume pending processing/uploads.


==================================================
28. TESTING
==================================================

Write lightweight unit tests for the most important failure modes.

Raw writer:

- JSON serialization
- rotation
- active -> finalized rename
- graceful close

Processor:

- snapshot explosion
- l2update explosion
- multiple changes in one message
- qty == 0 preserved correctly
- buy/sell mapping
- timestamp parsing
- missing snapshot time fallback
- no L3-only fields invented
- large input handled incrementally
- change_index ordering preserved

Reconnect:

- new session ID
- backoff
- disconnect event recording

Uploader:

- failed copy does not delete local file
- successful copy verifies destination
- only finalized files uploaded

Crash recovery:

- abandoned active file preserved


==================================================
29. INTEGRATION TEST
==================================================

Provide an optional script:

python -m coinbase_collector.integration_test

It should:

- connect live for ~30-60 seconds
- receive Coinbase level2 data
- verify initial snapshot was received
- receive updates
- write raw file
- close it
- convert it to Parquet
- verify Parquet schema
- replay normalized rows into a small in-memory book
- check best bid < best ask
- print summary

This test should not require Google Drive.


==================================================
30. OPTIONAL L2 RECONSTRUCTION VALIDATOR
==================================================

Implement a small validator separate from ingestion.

Given one session's normalized rows:

1. initialize book from snapshot rows
2. apply l2updates sequentially
3. qty > 0:
       set aggregate price-level size
4. qty == 0:
       remove level
5. periodically validate:
       best_bid < best_ask
       no negative sizes
       no zero-sized stored levels

This is for data validation only.

Do not make live ingestion depend on reconstruction.


==================================================
31. README
==================================================

Write a clear README covering:

- architecture
- why raw JSON is staged locally
- Coinbase L2 semantics
- snapshot vs l2update
- why qty is absolute size, not delta
- why L2 has no order IDs
- installation
- configuration
- running
- graceful shutdown
- file layout
- day-level Parquet schema
- session semantics
- reconnect behavior
- Google Drive upload
- raw retention
- crash recovery
- data-quality checks
- limitations

Include this diagram:

Coinbase level2 WS
        |
        v
receiver
        |
        v
bounded queue
        |
        v
raw JSONL.gz writer
        |
        v
5-min local chunks
        |
        v
daily processor
        |
        v
day-level Parquet
        |
        v
local validation
        |
        v
existing Google Drive folder inside collector/
        |
        v
raw retention / cleanup


==================================================
32. IMPORTANT DESIGN PHILOSOPHY
==================================================

Do NOT build an enterprise ingestion system.

This is a research-grade market-data collector intended to run continuously for days/weeks and remain understandable by one quantitative researcher.

Priorities:

1. never silently lose data
2. preserve Coinbase's original raw messages
3. correctly represent L2 semantics
4. survive network disconnects
5. make discontinuities explicit
6. survive temporary Google Drive failures
7. produce reliable day-level Parquet
8. allow deterministic offline replay
9. remain easy to diagnose
10. keep runtime overhead reasonable

Before introducing architecture beyond the above design, explain why it is necessary and prefer the simpler alternative when both are adequate.


==================================================
33. BEFORE IMPLEMENTATION
==================================================

Before writing code, briefly explain:

A. exact architecture
B. bounded queue design
C. raw compression choice
D. file atomicity strategy
E. day-boundary processing strategy
F. exact Parquet schema and dtypes
G. snapshot normalization logic
H. l2update normalization logic
I. how reconnects/session boundaries are represented
J. how Drive failures are isolated from collection
K. disk-full behavior
L. crash recovery strategy
M. raw retention/cleanup strategy
N. which existing folder inside `collector/` was identified as the Google Drive destination

Then implement.


==================================================
34. FINAL DELIVERABLES
==================================================

Provide:

1. complete runnable code
2. README
3. requirements.txt
4. tests
5. example configuration
6. example raw directory layout
7. example Parquet directory layout
8. exact Arrow/Parquet schema
9. commands to install/run
10. integration-test command
11. "Failure modes and expected behavior" section
12. short explanation of how to replay one session's Parquet rows into an L2 book

IMPORTANT:

- Work only inside the existing `collector/` directory.
- Inspect its contents before implementation.
- Reuse the Google Drive folder that already exists inside `collector/`.
- Do not overwrite or restructure unrelated existing files.
- Do not overengineer.
- Do not hide state transitions.
- Keep all important failure handling visible and understandable.
```
