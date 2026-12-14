# DEV-004B container gate

This R2 guide accompanies the [publication report](../../DEV-004B-02.md) derived from R1. Section F identifies the historical logs by digest. Use the original repository state in section K for authorised reproduction. A published checkpoint changes HEAD and fails the existing gate.

Run from the AIARE root on the coordinator's macOS machine with Docker Desktop
in desktop-linux context and Python 3.13 available as python3. Use a Docker
configuration without automatic proxy injection. The runner rejects unexpected
container variables. Keep logs outside the checkout and record exit codes.

## B02.1d offline verification

The coordinator reported that container configuration passed but the original
`socket.if_nameindex() == [(1, "lo")]` assertion failed. Docker Desktop exposed
an active lo (operstate unknown) and nine unnumbered kernel fallback links,
all administratively and operationally down. Only lo had addresses (127.0.0.1
and ::1). IPv4 had no routes, IPv6 routes used lo, and /etc/hosts had no
host.docker.internal entry. The coordinator observed errno 101 on the IPv4
TCP attempt. These observations predate the corrected probe.

The only optional names are tunl0, gre0, gretap0, erspan0, ip_vti0, ip6_vti0,
sit0, ip6tnl0 and ip6gre0. Each must be down in both senses and unnumbered.
The probe compares interface inventories without assuming an index, reads
Linux getifaddrs via ctypes (including secondary addresses), and checks sysfs
operstate. It requires an UP loopback with both standard addresses and accepts
only loopback addresses on lo. It rejects missing or malformed route data,
routes on other interfaces and the Docker host alias in /etc/hosts.
Only after those checks does it attempt TCP port 443 on 192.0.2.1 and
2001:db8::1 with a two-second timeout per address. Only ENETUNREACH passes.
No DNS or provider endpoint is used.

Approved local linux/arm64 image ID
`sha256:c3aa336ef6f7314a6149420787d645f5d837d9f04d9f1a97988b338e4524679b`.
Approved requirements.lock SHA-256
`c2b1d640d8a7bf583f2fc37f25a92ca3296be7dd3d3a9ae95ad143d8acf92a54`.
The tag locates the image. The controller checks its ID, platform, local lock
and image lock label before creation, then uses the ID with pulls disabled.
Any rebuild requires recording and reviewing the new identity before use.

From the AIARE root, run the host checks with Python 3.13, then the coordinator
gate in a local Docker Desktop session. Stop on failure.

    (
      set -eu
      cd tests/dev004b/container
      python3 -I -B check_offline.py
      test "$(docker context show)" = desktop-linux
      ./run-offline.sh
    )
    echo "Verification exit status: $?"

The host checks use synthetic network and image records and a real disposable
Git snapshot. They cannot validate the Linux ABI, Docker mounts, actual image
or kernel behaviour. The runtime gate requires readable Linux procfs and sysfs,
IPv6 loopback and a nonempty IPv6 route table. An incompatible namespace or
different socket error stops verification. These are point-in-time checks.
The coordinator reported exit 0 for the corrected standalone B02.1d gate,
including both ENETUNREACH results, 14 verified files, write denial and cleanup.
The extended modes subsequently passed. See the [review report](../../DEV-004B-02.md).

## Provisioning (separate approval only, skip for B02.1d)


The pinned digest in Dockerfile must already resolve locally. Stop on any
failure. Only run resolve-approved or fetch-approved with separate package
download approval. Both use the base image's pip and configured default index
with network access. No application source is supplied. The input file and
empty output directory are disposable binds. Only binary wheels are accepted.

    cd tests/dev004b/container
    docker context show
    docker image inspect "$(awk '/^FROM / {print $2}' Dockerfile)" --format '{{.Os}}/{{.Architecture}} {{.Id}}'
    ./build-image.sh resolve-approved

The last command prints wheel filenames with compatibility tags, a candidate
lock and a CACHE assignment. Paste that assignment into the same shell.
Review the complete candidate, index provenance and package versions before
acceptance. The hashes identify downloaded bytes and do not authenticate the
publisher. If a target is missing or incompatible, record pip's error and
stop for a version decision. After review only, run

    cat "$CACHE/requirements.lock"
    cp "$CACHE/requirements.lock" requirements.lock
    CACHE="$CACHE" ./build-image.sh build

For a later approved download with an existing reviewed lock use
`./build-image.sh fetch-approved` instead of resolution. Use the new CACHE
assignment and skip the copy. Cache directories are temporary and outside Git.
Preserve the reviewed lock for subsequent builds.

The build validates the exact wheel set against the lock. Its temporary context
contains Dockerfile, requirements.lock and wheels/*.whl only. BuildKit binds
these inputs during installation. pip uses no index, verifies hashes and runs
pip check. Docker's build network flag applies to RUN steps. Use the local
Desktop builder with the base cached and registry egress blocked if offline
provisioning is required. Stop if the builder requests remote metadata or a pull.

## Scope and evidence

pytest supports the planned tests. backend/agents/workflows.py imports
langgraph.graph, langchain_core.documents and pydantic. backend/models/schemas.py
also imports pydantic. The application bootstrap supplies backend.rag.retrievers
and backend.models.llm_factory before importing workflows. Neither implementation
is copied. The reviewed lock is pinned above.

boundary.py exports fixed Git blobs at the pinned baseline and adds probe.py and
snapshot-sentinel.txt (14 files total).
It prints the image ID and snapshot SHA-256 values, creates a stopped container,
checks its configuration, attaches to its execution and removes only that
container. Limits are one CPU, 512 MiB memory, 64 processes, a 64 MiB /tmp and
60 seconds for attached execution. Control commands have separate timeouts.
No checkout, cache, socket or home directory is mounted. The host-only sentinel
is outside the bind. The snapshot sentinel contains fixed synthetic bytes and
is the sole snapshot write target. Inventory and hashes are checked before and
after the write-denial checks. The probe checks the complete tree, process privileges,
environment, routes, interfaces and filesystem behaviour using only the numeric
documentation destinations above. It relies on the trusted base and reviewed wheels for image
contents. It does not scan credentials or import third-party packages.

A zero exit covers this boundary only. Retain the output, image and lock hashes
and command status for review. Stop before workflow work if any check fails.
Application verification uses the separate modes below.

## B02.2–B02.5 coordinator procedure

Use the approved local tag `astir-aiare-regression:dev004b-v1` and identities above.
Skip all provisioning. Use the four sibling checkouts at the revisions in
`boundary.py` and AIARE branch `astir-dev-004b-regression-baseline`. The current
checkpoint permits only untracked tests in AIARE. Run from its root in macOS
Terminal with the desktop-linux context and no Docker host overrides.

    (
      set -eu
      umask 077
      log=$(mktemp "${TMPDIR:-/tmp}/dev004b.XXXXXX")
      echo "Log $log"
      rc=0
      ./tests/dev004b/container/run-offline.sh smoke >"$log" 2>&1 || rc=$?
      echo "Exit $rc" >>"$log"
      cat "$log"
      exit "$rc"
    )

The command includes all prerequisites. For a shorter diagnostic run use
`./tests/dev004b/container/run-offline.sh isolation` or replace isolation with
`import`. No argument or `boundary` selects only the original standalone gate.
Never invoke application pytest files directly.

1. Extended modes check revisions, status and branch, run check_offline.py
   and verify Docker context. The host checks include synthetic controller
   failures, a mock schema and simulated audit events. These do not test Docker.
2. Each step independently verifies the approved image and lock, creates a
   fresh disposable snapshot and container, checks its configuration and runs
   the complete probe. Boundary uses 14 files. Isolation uses eight files,
   with no production code. Import uses 21 files and smoke uses 23. The latter
   two include only the pinned workflow, schemas and prompt blobs from Git,
   alongside the probe, sentinel and explicitly listed local tests.
3. Isolation requires all 18 probes. Import repeats them in process before
   checking the compiled graph and dependencies. Each of two smoke containers
   repeats both gates before executing one test. No test result is reused.
4. Save the complete log including manifests, pytest summaries, container
   removal IDs, B02_RESULT lines and exit status. Compare the two smoke JSON
   records and manifests automatically, sorting object keys only. A successful
   run prints the identical-observations line and final repository verification.
   The controller compares revisions, branch names, tags, status and a fresh
   snapshot of the selected inputs. Keep results outside the repositories.

A nonzero exit, timeout, skipped probe, missing evidence, unexpected operation,
changed input or mismatch stops the sequence. Inspect the first failure and
retain both records if comparison failed. Do not retry with relaxed controls.
On interruption check cleanup for the specific created container only. Docker
Desktop must expose /private/tmp to the daemon. The host, reviewed local test
files and pinned image are trusted. Hashes identify the local inputs used,
without authenticating uncommitted changes. See [test design](../../README.md).

## DEV-004B-02 runtime compatibility correction 02

Correction 01 resolved the capture failure. With explicit `--capture=no`,
the second coordinator run collected all 18 tests, then exited 1 in the first
clean-ledger setup. No test completed and workflow import and smoke never ran.

Host reproduction with defaulted getattr recorded all four events without
calling retrieve. The log does not identify each caller. FixedRetriever
now raises AttributeError for missing `_mock_name`, `__wrapped__`, `__bases__`
and `__test__` only. Defined attributes resolve normally. Every other missing
attribute still triggers denial on lookup, before any method can run.
Model already uses ordinary attribute lookup.

Run `python3 -I -B check_offline.py` here. All 33 original rejections passed.
Both substitutes passed four absence checks each and inspect.unwrap with
and without a temporary unittest.mock patch. Unscripted retrieval, ingestion,
persistence, search, private delegation and an unrelated dunder each raised
Forbidden and independently failed ledger validation before acknowledgement.
The subsequent isolation run passed as recorded below.

Original coordinator logs and SHA-256 digests (kept outside Git):

- `run-01` — `d623b32f596bf6cec1d45f59a11698d7d6381c13241ca73794e6c0d99646222a`
- `run-02` — `8f025341194dc587b981f4e0cbb9c112553abc252211651779900b1d7eb7dbaf`

## Runtime compatibility correction 03

The coordinator accepted B02.3 in run-03
(exit 0, 18 passed, 18 expected events, zero unexpected). In
run-04 both isolation runs passed 18 tests.
B02.4 failed at verify_import validation (exit 1). The ledger recorded
network and retriever:__self__ on the same thread. Smoke did not run.

Local LangGraph 1.3.2 pregel/_utils.py probes __self__ during subgraph
discovery. The retriever now reports that attribute as absent. Local
urllib3 2.8.0 util/connection.py probes IPv6 by binding ::1 at port zero
and catches exceptions. Neither caller can be established from the old
ledger. All network denials remain in force, including loopback binds.
The diagnostic run below established the bind caller.

Coordinator only, from this directory, with the approved image already present:

    (
      log=$(mktemp "${TMPDIR:-/tmp}/dev004b-import.XXXXXX") || exit 1
      echo "$log"
      rc=0
      ./run-offline.sh import >"$log" 2>&1 || rc=$?
      echo "Exit $rc" >>"$log"
      cat "$log"
      shasum -a 256 "$log"
      exit "$rc"
    )

Inspect Denied operation records and the final validation error. Frames
are innermost first, limited to 16. Destination categories do not grant
access. This historical diagnostic procedure predates COMP-04.

## COMP-04

In run-05, stderr identified a denied workflow-import
socket.bind from urllib3.util.connection._has_ipv6 at connection.py line
127, called during module initialisation at line 137. The destination
category was loopback. The exact address comes from source verification
and the subsequent compatibility records. The failed log alone does not
establish it.

The approved lock pins urllib3 2.8.0. guards.prepare_probe reads
`/usr/local/lib/python3.13/site-packages/urllib3/util/connection.py`,
requires the path to resolve to itself and checks source SHA-256
`2633bbdb69731e5ccb5cf4e4afd65605d86c7979cc5633126f50c92d5ad74a74`.
It compiles that file without executing it to obtain reference code.
The wheel digest in requirements.lock identifies a different artifact.

All of these conditions must hold together in guards.audit and verified_probe.

* The event is socket.bind during workflow import. Its arguments are an
  exact two-item tuple containing an exact socket.socket (AF_INET6,
  SOCK_STREAM, protocol 0) and an exact two-item tuple ("::1", 0).
  The host must be a plain str and the port a plain int.
* The live sys.modules entry for urllib3.util.connection has the same
  module and spec names, spec._initializing is True and the exact
  SourceFileLoader instance matches __loader__, name and path. File,
  spec origin, loader path and both code filenames equal the pinned path.
* Caller and parent share that module dictionary. Parent code equals the
  compiled reference. The caller is _has_ipv6 with the exact code object
  bound on the module and present by identity in the parent's constants.
  The next outer frames must be importlib's _call_with_frames_removed
  and SourceFileLoader.exec_module, checked by code identity.
* recorder.reserve_probe must atomically reserve the first event in this
  phase. A duplicate, mismatch or verification exception takes the normal
  network denial path.

The audit hook raises OSError with errno.EADDRNOTAVAIL before the OS bind.
No bind executes. urllib3 sees a negative capability result. Other guarded
network operations remain denied. The separate COMP-04-IPV6-PROBE record
includes bind_executed=false. Recorder and controller require exactly one
matching record per import or smoke process and none in isolation. This
does not consume an expected denial or clear an unexpected violation.
The corrected import passed in run-06 and the full sequence
passed in run-07. Reassess the check if source, interpreter
or loader changes. Do not broaden the match to accommodate a failed run.
