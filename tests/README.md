# DEV-004B offline workflow tests

This checkpoint characterises AIARE at
`038dd2a52835ea70b12fddc123895dc6eb6aa8ce`. It covers isolation and a scripted
smoke scenario. REG-001–010 and production corrections are outside its scope.
The coordinator accepted B02.1–B02.5 and reconciliation R1. The [R2 publication report](DEV-004B-02.md) maps the log aliases to original hashes. Git publication and formal closure remain pending. The following commands require the original four revisions and untracked tests described in section K.

From AIARE on macOS, use the [operator procedure](dev004b/container/README.md#b022b025-coordinator-procedure)
to retain evidence. The full command is
`./tests/dev004b/container/run-offline.sh smoke`. For host checks alone use
`(cd tests/dev004b/container && python3 -I -B -S check_offline.py)`.

The approved linux/arm64 image is `astir-aiare-regression:dev004b-v1`,
ID `sha256:c3aa336ef6f7314a6149420787d645f5d837d9f04d9f1a97988b338e4524679b`.
The 42-package lock has SHA-256
`c2b1d640d8a7bf583f2fc37f25a92ca3296be7dd3d3a9ae95ad143d8acf92a54`.
Python 3.13.18 runs pytest 9.2.0, Pydantic 2.14.4, LangGraph 1.3.2 and
LangChain Core 1.9.4. No installation or image build is needed.

## Import and isolation

Docker restrictions apply from process creation. The stdlib probe keeps
`python -I -B -S` throughout. After boundary checks it adds only /workspace
and enters bootstrap.py. guards.py installs import, socket, subprocess and
audit checks before any third-party import. doubles.py installs module
substitutes under the production names. Empty namespace parents cover absent
directories. Test modules are flat in the snapshot, so no test package
initialiser runs. Bootstrap lists installed .pth names and appends the single
image site-packages directory directly. It never calls site.main or addsitedir.
This skips .pth execution, user sites and automatic customisation.
The first coordinator run reported an empty .pth inventory.

## DEV-004B-02 runtime compatibility correction 01

The first run exited with status 1 before isolation collection completed
(see `run-01`). Pytest’s default file descriptor capture
opened a temporary file and the storage guard denied the write. The shared
isolation and smoke invocation now uses `--capture=no` to avoid those temporary
files. The controller retains container output in the coordinator log.
Filesystem permissions and guards remain unchanged.

The process starts with an empty environment plus the controller allowlist.
Tracing, telemetry, online model features, security-agent inference and pytest
plugin autoload are disabled. The fixture supplies the plan so router inference
is unnecessary. pytest uses explicit files, plain assertions and no cache.
conftest.py checks the ledger around tests and rejects ordinary native collection.

ISO-NEG-001 in test_isolation.py checks model routing, schema binding, token
access, provider import, transport, configuration, storage, process creation,
script exhaustion and swallowed exceptions. It also checks ingestion,
persistence and unscheduled retrieval. Synthetic destinations and mocked
lower-level DNS and process calls prevent live delegation. recorder.py logs
the thread and operation before raising. A probe acknowledges exactly one
event only after independent validation fails. Unexpected events remain fatal
across test, import and workflow boundaries. Ordinary writes are confined to
temporary storage with /dev/null available for discarded output. Python hooks
cover the relevant APIs, not arbitrary native code. Docker remains mandatory.

For COMP-02 through COMP-04, including the simulated negative IPv6 result,
see the [container history](dev004b/container/README.md#comp-04).

## INFRA-SMOKE-001

fixtures/smoke.json supplies one synthetic stamp catalogue document, one
elicitation stage, three low-risk display requirements and a scripted PASS.
The retriever returns ordered LangChain Documents. get_llm binds the exact
production schema and JSON mode, records actual messages and validates the
ordered outputs with Pydantic. Unexpected fallback, authentication, extra
calls or unused responses fail the run.

workflow_runner.py checks source locations and dependency identities. It
observes app_workflow.stream with updates and values, retaining node deltas,
intermediate states, plans, retry changes and final records. For this sequential
graph it distinguishes stage execution from a plan-removing visit without a
response. Test observations carry no production revision identity.
test_workflow_smoke.py checks actual call counts, Judge message content,
completion, final candidate, Markdown, decision and retry count. Technical
errors and generic Judge parsing failures fail the test.

The comparison includes full ordered calls, messages, state and transitions,
expected probes and violation counts. Timings, process identifiers, temporary
paths and framework execution metadata stay outside the record. No text is
redacted or normalised for comparison. A pass establishes only deterministic
execution for this input. It cannot establish retrieval quality, model accuracy,
Judge effectiveness or historical pilot causes.
