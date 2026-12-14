# DEV-004B-03.0 host controller

This procedure covers historical compatibility only. The original run-offline.sh and
DEV-004B-02 instructions describe the historical execution. Neither is a trusted
entrypoint for the new policy. Direct execution of boundary.py fails in every mode.

## Identity and approval

* P is 038dd2a52835ea70b12fddc123895dc6eb6aa8ce. Only its twelve production
  blobs may enter a snapshot. The AIARE main branch is never a source selector.
* I is d7584edad33c3533e987c17810536ea7ee403972, sole parent P, tree
  9b0f7b2fdfdf43e3d0ea7ed099a3beaa6781994d. The annotated
  dev-004b-02-infrastructure-v1 object is ab91de20aa6c96a5ce7ac5bddefae8ce807b9b9b.
  Check the 21 published inventory entries against I even after controller changes.
* D must be one independently reviewed direct child of I on
  astir-dev-004b-regression-baseline. No D or approval is supplied here.
  Review the five files before authorising a local commit. After that separate
  decision, inspect the exact resulting commit, tree and raw delta again.
  Reject merges, extra commits, any other path, renames, deletions, links,
  executable changes and changes to any container input.
* V is an independently retained copy of checkpoint.py identical to its reviewed
  blob at D. The coordinator must supply its SHA-256 and the exact external
  manifest SHA-256 over an authenticated channel independent of the checkout.
  The operator must verify the approval ID, validity and intended mode there.
  A digest calculated from the candidate alone grants no permission.

Use a trusted Git installation with replacement and lazy fetching disabled.
Useful review commands in a clean, separately authorised checkout include
`git --no-replace-objects --no-lazy-fetch show -s --format='%H %T %P' HEAD`
and `git --no-replace-objects --no-lazy-fetch diff-tree --no-commit-id -r --raw --no-abbrev --no-renames -z "$I" "$D"`.
Obtain both sides' raw bytes with `git cat-file blob "$oid"` under the same
restrictions and hash the bytes. Review code, modes, every blob and SHA-256.
Keep the approval outside all checkouts. Never use a candidate-generated approval
or source shell variables from candidate files.

## Version 1 manifest

One UTF-8 JSON object, no duplicate, optional or extra keys. All IDs and hashes
are full lowercase hexadecimal strings (40 Git, 64 SHA-256). Lists are ordered.
Object keys are unordered. The independently reviewed V constants REFS,
SIBLINGS and EVIDENCE give the complete fixed values. Unknown versions, type
coercion, non-finite numbers, path aliases and wildcards fail.

| Required key | Value |
|---|---|
| schema_version | Integer 1 |
| approval_id | Unique coordinator reference |
| task | DEV-004B-03.0 |
| scope | historical-compatibility |
| production_commit, infrastructure_commit | P and I respectively |
| infrastructure_tag, infrastructure_tag_object | Name and object above |
| development_commit, development_tree | Exact D and its tree |
| development_branch | AIARE feature branch above |
| approved_commits | One object with commit D and parent I |
| permitted_changes | Five objects described below |
| repository_pins | Object keyed by the four repository names. Each value has commit, branch and origin as defined in pins(D) |
| historical_evidence | EVIDENCE object with results_checkpoint, sums, inventory and observation |
| protected_refs | REFS object keyed by repository, then short tag name, then a two-element array of annotated object and peeled commit. Exactly ten tags |
| allowed_modes | Array of boundary, isolation, import, smoke in this order |
| verifier_sha256 | Independent V digest |

The two string labels approval_id and purpose start with an ASCII alphanumeric
and contain 1–160 ASCII alphanumerics, spaces, dots, underscores, colons or
hyphens. The literal path prefix is tests/dev004b/container/. In order, modify
boundary.py and check_offline.py, then add checkpoint.py, test_checkpoint.py
and CHECKPOINT.md. Each object has path (including prefix), operation
(`modify` or `add`), previous_blob, previous_sha256, previous_mode, new_blob,
new_sha256, new_mode, purpose (review justification) and runtime_exposure
(`host-only`). All modes are strings `100644`. All three previous fields
must be JSON null for additions. No command, environment, argument, mount
or isolation options exist in the schema.

Sibling main pins are ASTIR-Development 1f7d8d61b9f393da81701f4ba858188817269bc4,
ASTIR-Evaluation-Results db0221ee765c087c7ede0a550de83705f73737d3 and
ASTIR-RSEB a309e6713041f41a41599caf9bfcdbc3a9e3fc2f.
Origin identities use ASTIR-Project for AIARE and ASTIR-RSEB, schlotze for
the other two, a slash and the repository name. Only standard GitHub HTTPS or
git@github.com SSH spelling, with optional .git suffix, is supported.

## Trusted launch after independent approval

Assume a trusted macOS operator, interpreter, OS, local Git, Docker CLI and
daemon, a private non-writable-by-others launch directory, and exclusive use
of the checkouts. Do not run during concurrent modifications. Start outside
the workspace. Use physical absolute paths with no symlinks. Set PY to a
trusted Python 3.13 interpreter, V to the external file, WS to the shared
workspace and M to the external manifest. Obtain VH and MH separately as
described above. Use the actual host HOME and a trusted PATH. The example
authenticates and executes the same bytes. Assertions are not trust checks.

```sh
MODE=host
env -i HOME="$HOME" PATH=/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin \
  "$PY" -I -B -S -c '
import hashlib, pathlib, sys
_, v, ws, m, mh, vh, mode = sys.argv
p = pathlib.Path(v)
root = pathlib.Path(ws)
if (root.resolve(strict=True) != root or p.resolve(strict=True) != p
    or p.is_relative_to(root) or not p.is_file() or p.stat().st_nlink != 1
    or any((a / ".git").exists() for a in p.parents)):
    raise SystemExit("untrusted verifier location")
data = p.read_bytes()
if hashlib.sha256(data).hexdigest() != vh:
    raise SystemExit("untrusted verifier digest")
sys.argv = [v, ws, m, mh, vh, mode]
exec(compile(data, v, "exec"), {"__name__":"__main__", "__file__":v})
' "$V" "$WS" "$M" "$MH" "$VH" "$MODE"
```

The operator supplies the trust anchors. Python self-checks alone cannot
authenticate an arbitrary program. The verifier hashes and parses the same
manifest bytes and checks the external files again during integrity checks.
Use a normal standalone full clone with the default Git layout. Local config
is restricted to the small list in repository(). System and global Git
configuration and inherited Git variables are excluded. Hooks, lazy fetching,
replacement processing and optional locks are disabled. Grafts, alternates,
sparse checkout, concealed entries, dirty files and unsupported config fail.
At initial verification, each recheck and final verification, AIARE
refs/heads/main must resolve to P independently of the checked-out D and tags.
All four physical .git directories must be free of MERGE_HEAD, REBASE_HEAD,
CHERRY_PICK_HEAD, REVERT_HEAD, BISECT_START, rebase-merge, rebase-apply,
sequencer, index.lock, HEAD.lock, packed-refs.lock, config.lock and locks
under refs. Files, directories and dangling links all block execution.
Resolve failures separately without automatic checkout, cleaning or fetching.

The verifier checks Git objects, physical file contents, executable modes and
exact directory membership in tests, the production input directories and the
Results package. Ignored caches there also fail. Use clean dedicated checkouts.
Unrelated ignored application data remain outside acquisition. The verifier
writes a private disposable tree in /private/tmp from verified blobs, including
the twelve P inputs for snapshot copying. It checks the complete tree before
use. Host checks run with -I -B -S and synthetic urllib3 code. The actual
container source check remains mandatory. Only the exact mode snapshot reaches
the container. Exclusion probes use the real AIARE root and host home.

## Testing and later execution

For trusted development review only, from this directory run
`python3 -I -B -S test_checkpoint.py -v`. This directly exercises local test
code, synthetic Git repositories, mocked execution, real historical Git blobs
and the existing offline checks in a disposable tree. It cannot confer approval.
The synthetic Git tests create objects, indexes and refs solely in temporary
fixtures. They substitute the historical layer in the positive launch test.
Separate tests check that layer with the actual publication. For authorised
host validation use the authenticated command above with MODE=host. It runs
check_offline.py without Docker. Review the synthetic suite separately.

Only after separate operational approval, use the same authenticated command
with MODE=smoke. One invocation runs boundary, isolation, import and two smoke
steps. Shorter modes stop at their named step. Before each creation verify
the workspace, desktop-linux context, linux/arm64 image, lock and exact
snapshot. No image acquisition or rebuild is permitted. Preserve the accepted
environment, read-only bind, network and resource restrictions. Check distinct
IDs, inspected command, clean exits and forced removal. Expect four sets of
18 passes, three guarded imports, two smoke passes, COMP-04 counts 0,1,1,1
and zero unexpected events. A failed prerequisite stops the sequence.
Before start, require exactly one SecurityOpt entry (no-new-privileges:true),
all capabilities dropped, no added capabilities or devices, and no privileged
mode. Devices and CapAdd must be present as null or empty arrays. Optional
DeviceRequests, DeviceCgroupRules and GroupAdd may be absent, null or empty
arrays. Sysctls may be absent, null or an empty object. These representations
specify no additional entries in the trusted Engine response. Reject other
types and any additions. Require IPC none, empty PID, UTS and user namespace
mode strings (no explicit override), and private CgroupnsMode. Missing or
null namespace fields fail. Docker leaves the [cgroup namespace default](https://docs.docker.com/reference/cli/docker/container/run/)
to daemon configuration. Private is a conservative inspection requirement.
The unchanged create command does not force it. Mock fixtures establish
neither actual Desktop field encodings nor effective daemon defaults.
Confirm them during separately authorised operational verification.

After obtaining a valid ID the controller attempts forced removal even on
timeout or rejected inspection. Removal failure alone fails the run. If
execution and removal both fail, a BaseExceptionGroup retains the original
exceptions in that order. The outer integrity check still runs and can
report a further failure alongside that group. If creation fails without returning an ID, independently check the
daemon for residue before proceeding. Final verification runs after execution
failure too. Both failures are retained. Any cleanup or integrity failure
invalidates execution.

Retain stdout, stderr, invocation, exit status, versions, approval and timing
privately outside the published package. Output can include full synthetic
messages and local details. Review and redact before any separately approved
release. Keep timestamps, container IDs, host identities, paths and diagnostics
separate from observations. Match all 16 published checksums, all 21 inventory
hashes and all 89 snapshot entries (14, 8, 21, 23, 23). Compare ordered parsed
results, including both complete smokes and manifests, before deriving public
copies. Replace only each observation.calls[].messages array with count,
omitted=true and canonical_sha256 over the array. Hash sorted compact JSON
with ASCII escaping and unchanged list order. Match both full derived records
against the published pair. The canonical public observation must hash to
9efb86aa4338ed43ef11e0c239dfbb6d9941ff45b075bdd3cd3bdc5d8323cabf.

Public equality cannot recover omitted historical messages. Host tests establish
neither container runtime compatibility nor semantic accuracy. No REG cases,
production fixes, provider or real retrieval execution, publication, automatic
approval or remote verification are part of this procedure.
