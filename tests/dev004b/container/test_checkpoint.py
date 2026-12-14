"""Development tests only. All Git mutations are confined to disposable fixtures."""
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import ModuleType
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
WS = HERE.parents[3]
cp = ModuleType("checkpoint")
cp.__file__ = str(HERE / "checkpoint.py")
exec(compile(Path(cp.__file__).read_bytes(), cp.__file__, "exec"), vars(cp))
b = ModuleType("boundary")
exec(compile((HERE / "boundary.py").read_bytes(), "boundary.py", "exec"), vars(b))
HOST = cp.HOST
ZERO = "0" * 40


def publication():
    r = WS / cp.RESULTS
    files = cp.acquire(r, cp.inventory(r, cp.SIBLINGS[cp.RESULTS]), cp.REPORT)
    cp.check_files(r / cp.REPORT, files)
    return {k: v for k, (_, v) in files.items()}


def fixture_git(repo, *args, data=b""):
    if not repo.is_relative_to(Path("/private/tmp")) or repo.is_relative_to(WS):
        raise AssertionError("fixture path")
    return subprocess.check_output(["/usr/bin/git", "-C", str(repo), *args], input=data,
                                   env=cp.GIT_ENV, stderr=subprocess.PIPE).decode().strip()


def object_id(repo, kind, data):
    return fixture_git(repo, "hash-object", "-w", "-t", kind, "--stdin", data=data)


def tree(repo, files):
    grouped = {}
    for key, entry in files.items():
        name, sep, rest = key.partition("/")
        if sep:
            grouped.setdefault(name, {})[rest] = entry
        else:
            grouped[name] = entry
    rows = []
    for name, value in grouped.items():
        if isinstance(value, dict):
            mode, oid = "040000", tree(repo, value)
        else:
            mode, oid = value
        kind = {"040000": "tree", "160000": "commit"}.get(mode, "blob")
        rows.append(f"{mode} {kind} {oid}\t{name}\0")
    return fixture_git(repo, "mktree", "-z", data="".join(rows).encode())


def revision(repo, root, *parents):
    person = "Test <test@example.invalid> 1700000000 +0000"
    body = "tree " + root + "\n" + "".join(f"parent {p}\n" for p in parents)
    return object_id(repo, "commit", (body + f"author {person}\ncommitter {person}\n\nfixture\n").encode())


def annotation(repo, name, target, text="test"):
    return object_id(repo, "tag", (f"object {target}\ntype commit\ntag {name}\n"
                                   f"tagger Test <test@example.invalid> 1700000000 +0000\n\n{text}\n").encode())


def init(repo, name):
    repo.mkdir()
    pin = cp.pins(ZERO)[name]
    fixture_git(repo, "init", "-q", "--template=", "-b", pin["branch"])
    fixture_git(repo, "config", "remote.origin.url", "https://github.com/" + pin["origin"])
    (repo / ".git/info").mkdir(exist_ok=True)


class GitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.base = cls.root / "base"
        cls.base.mkdir()
        repo = cls.base / "AIARE"
        init(repo, "AIARE")
        cls.p = revision(repo, tree(repo, {}))
        cls.old = {HOST + k: ("100644", object_id(repo, "blob", k.encode())) for k in cp.MODIFY}
        cls.i = revision(repo, tree(repo, cls.old), cls.p)
        cls.new = {HOST + k: ("100644", object_id(repo, "blob", (k + " fixture").encode()))
                   for k in (*cp.MODIFY, *cp.ADD)}
        cls.new[HOST + "boundary.py"] = ("100644", object_id(
            repo, "blob", (HERE / "boundary.py").read_bytes()))
        (repo / ".git/refs/heads/main").write_text(cls.p + "\n")
        cls.t = tree(repo, cls.new)
        cls.d = revision(repo, cls.t, cls.i)
        cls.tags = {}
        for name, target in [(cp.TAG, cls.i), ("exp-001-v1", cls.p)]:
            oid = annotation(repo, name, target)
            (repo / ".git/refs/tags" / name).write_text(oid + "\n")
            cls.tags[name] = [oid, target]
        (repo / ".git/refs/heads" / cp.BRANCH).write_text(cls.d + "\n")
        fixture_git(repo, "read-tree", "-u", "--reset", cls.d)
        (repo / ".git/info/exclude").write_text("*.ignored\n__pycache__/\n")
        cls.rows = []
        for path, (mode, oid) in cls.new.items():
            prior = cls.old.get(path)
            cls.rows.append(dict(path=path, operation="modify" if prior else "add",
                                 previous_mode=prior and prior[0], previous_blob=prior and prior[1],
                                 previous_sha256=prior and cp.sha(cp.blob(repo, prior)),
                                 new_mode=mode, new_blob=oid, new_sha256=cp.sha(cp.blob(repo, cls.new[path])),
                                 purpose="fixture", runtime_exposure="host-only"))
        cls.v = cls.root / "verifier"
        cls.v.write_bytes(b"checkpoint.py fixture")
        cls.vhash = cp.sha(cls.v.read_bytes())
        cls.siblings = {}
        cls.refs = {"AIARE": cls.tags}
        for name in cp.SIBLINGS:
            other = cls.base / name
            init(other, name)
            head = revision(other, tree(other, {}))
            cls.siblings[name] = head
            (other / ".git/refs/heads/main").write_text(head + "\n")
            tag = annotation(other, "old", head)
            (other / ".git/refs/tags/old").write_text(tag + "\n")
            cls.refs[name] = {"old": [tag, head]}

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.ws = Path(temp.name) / "workspace"
        shutil.copytree(self.base, self.ws)
        self.repo = self.ws / "AIARE"
        self.db = self.repo / ".git"
        self.path = self.ws.parent / "manifest"
        self.pin = cp.pins(self.d)["AIARE"]
        changes = patch.multiple(cp, P=self.p, I=self.i, REFS=self.refs,
                                 SIBLINGS=self.siblings, __file__=str(self.v))
        changes.start()
        self.addCleanup(changes.stop)
        self.m = cp.policy(self.d, self.t, self.vhash, "TEST", copy.deepcopy(self.rows))
        self.raw = cp.canonical(self.m)
        self.path.write_bytes(self.raw)

    @contextmanager
    def observe_launch(self):
        original = subprocess.run
        events = []

        def intercept(cmd, **kwargs):
            if cmd[0] == "git":
                return original(cmd, **kwargs)
            events.append(tuple(cmd))
            if cmd[0] == "docker":
                return subprocess.CompletedProcess(cmd, 0, stdout=b"synthetic-context")
            self.assertEqual(cmd, [sys.executable, "-I", "-B", "-S", "check_offline.py"])
            return subprocess.CompletedProcess(cmd, 0)

        with (patch.object(cp, "materialise", wraps=cp.materialise) as candidate,
              patch.object(cp, "exec", create=True, wraps=exec) as boundary,
              patch.object(subprocess, "run", side_effect=intercept)):
            yield candidate, boundary, events

    def rejected(self, reason, path=None, digest=None, verifier=None):
        with self.observe_launch() as (candidate, boundary, events):
            with self.assertRaisesRegex((ValueError, OSError, KeyError), reason):
                cp.launch(self.ws, path or self.path, digest or cp.sha(self.raw),
                          verifier or self.vhash, "boundary")
            candidate.assert_not_called()
            boundary.assert_not_called()
            self.assertEqual(events, [])

    def test_r05_simulated_launch(self):
        (self.ws / cp.RESULTS / cp.REPORT).mkdir(parents=True)
        with (self.observe_launch() as (candidate, boundary, events),
              patch.object(cp, "historical", return_value=(self.old, {}, [{}], [])),
              patch("builtins.print"), self.assertRaisesRegex(SystemExit, "Wrong Docker context")):
            cp.launch(self.ws, self.path, cp.sha(self.raw), self.vhash, "boundary")
        candidate.assert_called_once()
        boundary.assert_called_once()
        self.assertEqual(events, [(sys.executable, "-I", "-B", "-S", "check_offline.py"),
                                  ("docker", "context", "show")])

    def test_r01_main(self):
        main = self.db / "refs/heads/main"
        main.write_text(self.i + "\n")
        self.rejected("production main")
        main.write_text(self.p + "\n")
        with self.assertRaisesRegex(ValueError, "production main"):
            cp.guarded(lambda: main.write_text(self.i + "\n"),
                       lambda: cp.repository(self.repo, self.pin, self.tags))

    def test_r02_operations(self):
        for name in self.refs:
            repo = self.ws / name
            cp.repository(repo, self.m["repository_pins"][name], self.refs[name])
            lock = repo / ".git/index.lock"
            lock.touch()
            self.rejected("active Git")
            lock.unlink()
        ref_lock = self.db / "refs/heads/main.lock"
        ref_lock.touch()
        self.rejected("reference lock")
        ref_lock.unlink()
        for marker in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                       "BISECT_START", "rebase-merge", "rebase-apply", "sequencer",
                       "index.lock", "HEAD.lock", "packed-refs.lock", "config.lock"):
            path = self.db / marker
            for kind in ("file", "directory", "dangling"):
                with self.subTest(marker=marker, kind=kind):
                    if kind == "dangling":
                        path.symlink_to("missing")
                    elif kind == "directory":
                        path.mkdir()
                    else:
                        path.touch()
                    with self.assertRaisesRegex(ValueError, "active Git"):
                        cp.repository(self.repo, self.pin, self.tags)
                    if kind == "directory":
                        path.rmdir()
                    else:
                        path.unlink()
        with self.assertRaisesRegex(ValueError, "active Git"):
            cp.guarded((self.db / "index.lock").touch,
                       lambda: cp.repository(self.repo, self.pin, self.tags))

    def test_001_037_positive(self):
        (self.repo / "data.ignored").write_bytes(b"excluded")
        with patch.dict(os.environ, GIT_DIR="/absent", GIT_OBJECT_DIRECTORY="/absent",
                        GIT_CONFIG_COUNT="1", GIT_ALTERNATE_OBJECT_DIRECTORIES="/absent"):
            cp.repository(self.repo, self.pin, self.tags)
            cp.history(self.repo, self.d, self.t, self.i)
            cp.verify_delta(self.repo, self.old, cp.inventory(self.repo, self.d), self.rows)
            cp.check_files(self.repo / "tests", cp.acquire(self.repo, self.new, "tests/"))
        original = subprocess.run
        # Substitute only the independent publication layer, tested against real historical blobs below.
        with patch.object(cp, "historical", return_value=(self.old, {}, [], [])), \
                patch.object(cp.subprocess, "run", wraps=subprocess.run) as calls:
            (self.ws / cp.RESULTS / cp.REPORT).mkdir(parents=True)
            def safe(cmd, **kwargs):
                if cmd[0] == "git":
                    return original(cmd, **kwargs)
                self.assertEqual(cmd[1:], ["-I", "-B", "-S", "check_offline.py"])
                self.assertFalse((kwargs["cwd"].parents[2] / "data.ignored").exists())
            calls.side_effect = safe
            with patch("builtins.print"):
                cp.launch(self.ws, self.path, cp.sha(self.raw), self.vhash, "host")
            self.assertEqual(sum(c.args[0][0] != "git" for c in calls.call_args_list), 1)

    def test_002_003_005_006_head(self):
        head = self.db / "refs/heads" / cp.BRANCH
        for oid in (self.i, revision(self.repo, self.t, self.d)):
            head.write_text(oid + "\n")
            self.rejected("HEAD")
        (self.db / "HEAD").write_text(self.d + "\n")
        self.rejected("symbolic-ref")
        (self.db / "HEAD").write_text("ref: refs/heads/other\n")
        self.rejected("branch")

    def test_007_010_siblings(self):
        for name, oid in self.siblings.items():
            db = self.ws / name / ".git"
            (db / "HEAD").write_text("ref: refs/heads/wrong\n")
            self.rejected("branch")
            (db / "HEAD").write_text("ref: refs/heads/main\n")
            (db / "refs/heads/main").write_text(revision(self.ws / name, tree(self.ws / name, {}), oid))
            self.rejected("HEAD")
            (db / "refs/heads/main").write_text(oid + "\n")

    def test_004_011_012_019_ancestry(self):
        middle = revision(self.repo, tree(self.repo, {"production": next(iter(self.new.values()))}), self.i)
        for parents in [(), (self.i, self.p), (self.d,), (middle,)]:
            with self.assertRaisesRegex(ValueError, "ancestry"):
                cp.history(self.repo, revision(self.repo, self.t, *parents), self.t, self.i)

    def test_013_015_layout(self):
        for item in ["shallow", "info/grafts", "objects/info/alternates", "info/sparse-checkout"]:
            path = self.db / item
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
            self.rejected("layout")
            path.unlink()
        ref = self.db / "refs/replace" / self.d
        ref.parent.mkdir()
        ref.write_text(self.i + "\n")
        self.rejected("replacement")
        ref.unlink()
        fixture_git(self.repo, "config", "remote.origin.url", "invalid")
        self.rejected("origin")
        fixture_git(self.repo, "config", "include.path", "/absent")
        self.rejected("config")

    def test_016_030_delta(self):
        value = next(iter(self.new.values()))
        for path in ["backend/agents/workflows.py", "backend/prompts/a.py", "other",
                     "tests/extra", "tests/dev004b/guards.py", "tests/dev004b/fixtures/smoke.json",
                     HOST + "requirements.lock", HOST + "Dockerfile", HOST + "build-image.sh",
                     "tests/dev004b/bootstrap.py"]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "delta paths"):
                cp.verify_delta(self.repo, {**self.old, path: ("100644", ZERO)}, self.new, self.rows)
            with self.assertRaisesRegex(ValueError, "delta paths"):
                cp.verify_delta(self.repo, self.old, {**self.new, path: value}, self.rows)
        for field in ("new_sha256", "previous_sha256", "new_blob", "previous_blob", "new_mode"):
            rows = copy.deepcopy(self.rows)
            rows[0][field] = "0" * len(rows[0][field])
            with self.assertRaisesRegex(ValueError, "delta content"):
                cp.verify_delta(self.repo, self.old, self.new, rows)
        for mode, oid in [("120000", value[1]), ("160000", self.i)]:
            with self.assertRaisesRegex(ValueError, "tree type"):
                cp.inventory(self.repo, tree(self.repo, {"unsafe": (mode, oid)}))
        with self.assertRaisesRegex(ValueError, "delta content"):
            cp.verify_delta(self.repo, self.old, {**self.new, HOST+"boundary.py": ("100755", value[1])},
                            self.rows)

    def test_031_034_dirty(self):
        for path in ["tests/extra", "extra"]:
            (self.repo / path).touch()
            self.rejected("dirty")
            (self.repo / path).unlink()
        (self.repo / HOST / "boundary.py").write_text("different")
        self.rejected("dirty")
        fixture_git(self.repo, "read-tree", self.i)
        self.rejected("dirty")

    def test_035_039_physical(self):
        files = cp.acquire(self.repo, self.new, "tests/")
        for name in ("dev004b/container/__pycache__/shadow.py", "fixture.ignored"):
            path = self.repo / "tests" / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
            cp.repository(self.repo, self.pin, self.tags)
            with self.assertRaisesRegex(ValueError, "inventory"):
                cp.check_files(self.repo / "tests", files)
            path.unlink()
            if path.parent.name == "__pycache__":
                path.parent.rmdir()
        path = self.repo / HOST / "boundary.py"
        path.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "mode"):
            cp.check_files(self.repo / "tests", files)
        path.chmod(0o644)
        path.write_text("changed")
        with self.assertRaisesRegex(ValueError, "content"):
            cp.check_files(self.repo / "tests", files)
        for flag in ("--assume-unchanged", "--skip-worktree"):
            fixture_git(self.repo, "update-index", flag, HOST + "boundary.py")
            self.rejected("concealed")
            fixture_git(self.repo, "update-index", flag.replace("--", "--no-"), HOST + "boundary.py")

    def test_028_materialisation(self):
        path = self.ws.parent / "substitution"
        path.symlink_to(self.repo)
        with self.assertRaisesRegex(ValueError, "physical"):
            cp.materialise(path, {})
        path.unlink()
        path.mkdir()
        cp.materialise(path, {"a": ("100644", b"one")})
        (path / "a").unlink()
        (path / "a").symlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "physical"):
            cp.check_files(path, {"a": ("100644", b"one")})

    def test_040_049_mutation_after_success(self):
        def modify():
            (self.db / "refs/tags" / cp.TAG).write_text(self.i + "\n")
        with self.assertRaisesRegex(ValueError, "protected refs"):
            cp.guarded(modify, lambda: cp.repository(self.repo, self.pin, self.tags))

    def test_041_049_refs(self):
        tag = self.db / "refs/tags" / cp.TAG
        tag.unlink()
        self.rejected("protected refs")
        for oid in (self.i, annotation(self.repo, cp.TAG, self.i, "changed"),
                    annotation(self.repo, cp.TAG, self.d)):
            tag.write_text(oid + "\n")
            self.rejected("protected refs")
        tag.write_text(self.tags[cp.TAG][0] + "\n")
        extra = tag.parent / "extra"
        extra.write_text(self.d + "\n")
        self.rejected("protected refs")
        extra.unlink()
        for repo, tags in self.refs.items():
            name = list(tags)[-1]
            path = self.ws / repo / ".git/refs/tags" / name
            path.write_text(tags[name][1] + "\n")
            self.rejected("protected refs")
            path.unlink()
            self.rejected("protected refs")
            path.write_text(tags[name][0] + "\n")

    def test_early_rejection_at_materialisation_gate(self):
        for mode in cp.MODES + ["host"]:
            with patch.object(cp, "materialise") as candidate, patch.object(
                    subprocess, "run") as process, self.assertRaisesRegex(ValueError, "digest"):
                cp.launch(self.ws, self.path, "0" * 64, self.vhash, mode)
            candidate.assert_not_called()
            process.assert_not_called()

    def test_050_052_062_063_authority(self):
        self.rejected("No such", self.ws.parent / "missing")
        self.rejected("digest", digest="0"*64)
        self.rejected("digest", verifier="0"*64)
        inside = self.repo / "approval"
        inside.write_bytes(self.raw)
        self.rejected("external", inside)
        link = self.ws.parent / "link"
        link.symlink_to(self.path)
        self.rejected("physical", link)
        original = cp.parse
        def substitute(data):
            self.path.write_bytes(b"{}")
            return original(data)
        with patch.object(cp, "parse", substitute):
            self.assertEqual(cp.load_authorisation(self.path, self.ws, cp.sha(self.raw), self.vhash), self.m)
        self.rejected("digest")

    def test_053_061_schema(self):
        for key, value in [("schema_version", True), ("schema_version", 2), ("production_commit", ZERO),
                           ("infrastructure_commit", ZERO), ("development_tree", "abc"),
                           ("image", "other"), ("mounts", []), ("env", {}), ("command", "run")]:
            data = cp.canonical({**self.m, key: value})
            self.path.write_bytes(data)
            self.rejected("contract|identity", digest=cp.sha(data))
        for path in ["../x", "/x", "a//b", "a\\b", "*", HOST+"checkpoint.py", HOST+"CHECKPOINT.PY"]:
            m = copy.deepcopy(self.m)
            m["permitted_changes"][0]["path"] = path
            data = cp.canonical(m)
            self.path.write_bytes(data)
            self.rejected("contract", digest=cp.sha(data))
        for data in (b'{"x":0,"x":1}', b'{}', b'{"a":NaN}', b'{"b":1e999}', b'\xff'):
            self.path.write_bytes(data)
            self.rejected("duplicate|permitted_changes|range|decode", digest=cp.sha(data))
        with self.assertRaisesRegex(ValueError, "tree"):
            cp.history(self.repo, self.d, ZERO, self.i)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = publication()
        repo = WS / "AIARE"
        infra, sources, cls.manifests, cls.records = cp.historical(repo, cls.files)
        inputs = {k: (v[0], cp.blob(repo, v)) for k, v in infra.items()
                  if k.startswith("tests/dev004b/")}
        for name in cp.MODIFY:
            inputs[HOST + name] = ("100644", (HERE / name).read_bytes())
        temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name) / HOST
        cp.materialise(Path(temp.name), inputs | sources)

    def test_existing_offline(self):
        result = subprocess.run([sys.executable, "-I", "-B", "-S", "check_offline.py"],
                                cwd=self.folder, capture_output=True, text=True,
                                env={"PATH": cp.GIT_ENV["PATH"]}, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        print("Offline rejections", result.stdout.count("Rejected "))
        print(*[s for s in result.stdout.splitlines() if "passed" in s], sep="\n")

    def test_064_069_publication(self):
        for key in ["SHA256SUMS", "derived/manifest.json", "manifests/AIARE.sha256",
                    "manifests/snapshots.json", "extra"]:
            bad = {**self.files, key: b"bad"}
            with self.assertRaisesRegex(ValueError, "checksum|publication"):
                cp.results(bad)
            bad["README.md"] += b"tampered"
            bad["SHA256SUMS"] = b"".join(f"{cp.sha(v)}  {k}\n".encode() for k, v in bad.items()
                                        if k != "SHA256SUMS")
            with self.assertRaisesRegex(ValueError, "identity"):
                cp.results(bad)

    def test_070_072_historical(self):
        for change in ("missing", "duplicate", "reordered", "pair", "observation"):
            files = self.files.copy()
            runs = cp.parse(files["derived/manifest.json"])
            records = runs[-1]["results"]
            if change == "missing":
                records.pop()
            elif change == "duplicate":
                records.append(records[-1])
            elif change == "reordered":
                records.reverse()
            elif change == "pair":
                files["derived/smoke-1.json"] = b"{}"
            else:
                for i in (1, 2):
                    records[i+1]["observation"] = {}
                    files[f"derived/smoke-{i}.json"] = cp.canonical(records[i+1])
            files["derived/manifest.json"] = cp.canonical(runs)
            # Exercise the inner checks even with a matching synthetic checksum map.
            sums = {k: cp.sha(v) for k, v in files.items() if k != "SHA256SUMS"}
            with patch.object(cp, "checksums", return_value=sums), self.assertRaisesRegex(
                    ValueError, "result sequence|historical smoke"):
                cp.results(files)

    def test_080_081_snapshots(self):
        for mode, expected in zip([*b.MODES, "smoke"], self.manifests, strict=True):
            with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
                actual = b.snapshot(Path(tmp) / "source", mode, self.folder)
                self.assertEqual(actual, expected)
                for name in ("llm_factory.py", "retrievers.py"):
                    with self.assertRaises(SystemExit):
                        b.compare({**actual, name: "extra"}, expected)

    def test_082_guard_order(self):
        original = (self.folder.parent / "bootstrap.py").read_bytes()
        self.assertIn(b"guards.install()", original)
        delayed = original.replace(b"guards.install()", b"pass") + b"\nguards.install()\n"
        expected = self.manifests[2]
        with self.assertRaises(SystemExit):
            b.compare({**expected, "bootstrap.py": cp.sha(delayed)}, expected)

    def test_083_086_records(self):
        for record in self.records:
            mode = record["mode"]
            line = "B02_RESULT " + json.dumps(record) + "\n"
            self.assertEqual(b.read_records(line, mode, cp.parse), [record])
            for output in ("", line * 2, " " + line):
                with self.assertRaises(SystemExit):
                    b.read_records(output, mode, cp.parse)
            for key, value in [("mode", "invalid"), ("compatibility", [{}]),
                               ("compatibility", self.records[-1]["compatibility"] * 2)]:
                with self.assertRaises(SystemExit):
                    b.validate_result(mode, {**record, key: value})
            for key, value in [("unexpected", True), ("expected_probes", []),
                               ("isolation", record["isolation"][:-1]),
                               ("isolation", record["isolation"][::-1]),
                               ("isolation", record["isolation"][:1] * 18)]:
                with self.assertRaises(SystemExit):
                    b.compare({**record, key: value}, record)
        for field in ("caller", "address", "phase", "source_sha256"):
            changed = copy.deepcopy(self.records[-1])
            changed["compatibility"][0][field] = "wrong"
            with self.assertRaises(SystemExit):
                b.validate_result("smoke", changed)
        with self.assertRaises(SystemExit):
            b.read_records(line, "boundary", cp.parse)

    def test_087_089_smoke(self):
        full = copy.deepcopy(self.records[-1])
        for call in full["observation"]["calls"]:
            call["messages"] = ["ü", {"v": 1}]
        derived = b.public(full)
        self.assertEqual(derived["observation"]["calls"][0]["messages"],
                         dict(count=2, omitted=True, canonical_sha256=cp.sha(b'["\\u00fc",{"v":1}]')))
        for scenario in ("pass", "different", "history", "stop"):
            second = copy.deepcopy(full)
            if scenario == "different":
                second["observation"]["calls"].reverse()
            records = self.records if scenario == "history" else [*self.records[:2], derived, derived]
            outputs = [(m, r) for m, r in zip(self.manifests,
                       [[], [records[0]], [records[1]], [full], [second]], strict=True)]
            if scenario == "stop":
                outputs[1] = RuntimeError("fail")
            with patch.object(b, "execute", side_effect=outputs) as execute, patch("builtins.print"):
                args = ("smoke", Mock(), WS / "AIARE", self.folder, self.manifests,
                        records, cp.parse, cp.check_files)
                if scenario == "pass":
                    b.main(*args)
                else:
                    with self.assertRaises(RuntimeError if scenario == "stop" else SystemExit):
                        b.main(*args)
                self.assertEqual(execute.call_count, 2 if scenario == "stop" else 5)

    def test_040_049_final(self):
        for failure in (None, SystemExit("execution")):
            action = Mock(side_effect=failure)
            final = Mock(side_effect=ValueError("integrity"))
            with self.assertRaises(BaseExceptionGroup if failure else ValueError) as caught:
                cp.guarded(action, final)
            if failure:
                self.assertEqual(list(map(str, caught.exception.exceptions)), ["execution", "integrity"])
            action.assert_called_once()
            final.assert_called_once()

    def test_091_092_direct(self):
        for mode in b.MODES:
            with patch.object(sys, "argv", ["boundary.py", mode]), patch.object(
                    subprocess, "run") as run, self.assertRaisesRegex(SystemExit, "authorisation"):
                runpy.run_path(str(HERE / "boundary.py"), run_name="__main__")
            run.assert_not_called()

    def test_073_079_090_docker(self):
        cases = {"NetworkMode": "host", "Privileged": True, "CapAdd": ["ALL"],
                 "ReadonlyRootfs": False, "PidsLimit": 100, "Memory": 0, "Tmpfs": {},
                 "SecurityOpt": [], "IpcMode": "host", "PidMode": "host"}
        for case in [*cases, "user", "entry", "env", "args", "mount", "rw", "context",
                     "timeout", "oom", "exit", "ok"]:
            with self.subTest(case=case):
                self.simulate(case, cases)

    def test_r03_inspection(self):
        for key, value in [
                ("DeviceRequests", [{}]), ("DeviceCgroupRules", ["a *:* rwm"]),
                ("Devices", [{}]), ("GroupAdd", ["0"]), ("Sysctls", {"x": "1"}),
                ("UsernsMode", "host"), ("UTSMode", "host"), ("CgroupnsMode", "host"),
                ("DeviceRequests", False), ("UTSMode", None),
                ("SecurityOpt", ["no-new-privileges:true", "seccomp=unconfined"]),
                ("SecurityOpt", ["no-new-privileges:true"] * 2)]:
            with self.subTest(key=key, value=value):
                self.simulate(key, {key: value})
        for key in ("UTSMode", "UsernsMode", "CgroupnsMode", "Devices", "SecurityOpt"):
            with self.subTest(missing=key):
                self.simulate("missing", {}, omit=key)
        for empty in (None, []):
            with self.subTest(empty=empty):
                self.simulate("ok", {}, dict(Devices=empty, DeviceRequests=empty,
                              DeviceCgroupRules=empty, GroupAdd=empty, CapAdd=empty,
                              Sysctls=None if empty is None else {}))

    def test_r04_cleanup(self):
        for case in ("ok", "timeout", "cleanup", "both"):
            with self.subTest(case=case):
                self.simulate(case, {})

    def simulate(self, case, cases, extra=None, omit=None):
        cid = "a" * 64
        meta = dict(Id=b.APPROVED_IMAGE, Os="linux", Architecture="arm64",
                    Config=dict(Labels={"dev004b.lock": b.APPROVED_LOCK}, Env=["LANG=C"]))
        info = {}
        def command(*args):
            if args[1] == "context":
                return "wrong" if case == "context" else "desktop-linux"
            if args[1] == "image":
                return json.dumps([meta])
            if args[1] == "create":
                source = args[args.index("--mount")+1].split(",")[1][4:]
                cmd = list(args[args.index("-i"):])
                self.assertEqual(cmd[-4:-2], [str(WS / "AIARE"), str(Path.home())])
                self.assertIn("--pull", args)
                self.assertIn("never", args)
                h = dict(NetworkMode="none", ExtraHosts=[], PortBindings={}, Dns=[],
                         ReadonlyRootfs=True, Privileged=False, CapAdd=[], CapDrop=["ALL"],
                         SecurityOpt=["no-new-privileges:true"], Tmpfs={"/tmp": b.TMP}, IpcMode="none",
                         PidMode="", UTSMode="", UsernsMode="", CgroupnsMode="private",
                         Devices=[], Memory=536870912, MemorySwap=536870912,
                         NanoCpus=1000000000, PidsLimit=64)
                h.update(extra or {})
                if omit:
                    del h[omit]
                if case in cases:
                    h[case] = cases[case]
                c = dict(User="0" if case == "user" else b.USER,
                         Entrypoint=["sh"] if case == "entry" else ["/usr/bin/env"],
                         Cmd=[] if case == "args" else cmd, Env=["X=1"] if case == "env" else ["LANG=C"])
                mount = dict(Type="bind", Source=source, Destination="/workspace", RW=case=="rw")
                info.update(Image=b.APPROVED_IMAGE, NetworkSettings={"Networks": {}}, Config=c,
                            HostConfig=h, Mounts=[mount] * (2 if case == "mount" else 1),
                            State=dict(Status="exited", ExitCode=int(case=="exit"), OOMKilled=case=="oom"))
                return cid
            self.assertEqual(args, ("docker", "inspect", cid))
            return json.dumps([info])
        failure = subprocess.TimeoutExpired(["docker", "start"], 60)
        cleanup = subprocess.CalledProcessError(1, ["docker", "rm"])
        def run(args, **kw):
            if args[1] == "start" and case in ("timeout", "both"):
                raise failure
            if args[1] == "rm" and case in ("cleanup", "both"):
                raise cleanup
            return subprocess.CompletedProcess(args, 0, stdout="")
        with patch.object(b, "command", side_effect=command), patch.object(
                b.subprocess, "run", side_effect=run) as proc, patch("builtins.print"):
            args = ("boundary", WS / "AIARE", self.folder, self.manifests[0], set(), cp.parse, cp.check_files)
            if case == "ok":
                b.execute(*args)
            elif omit:
                with self.assertRaises(KeyError):
                    b.execute(*args)
            elif case == "both":
                with self.assertRaises(BaseExceptionGroup) as caught:
                    b.execute(*args)
                self.assertEqual(caught.exception.exceptions, (failure, cleanup))
            elif case == "cleanup":
                with self.assertRaises(subprocess.CalledProcessError) as caught:
                    b.execute(*args)
                self.assertIs(caught.exception, cleanup)
            else:
                with self.assertRaises(subprocess.TimeoutExpired if case == "timeout" else SystemExit):
                    b.execute(*args)
            calls = [c.args[0][1] for c in proc.call_args_list]
            self.assertEqual(calls, [] if case == "context" else
                             ["start", "rm"] if case in ("ok", "timeout", "oom", "exit", "cleanup", "both") else ["rm"])


if __name__ == "__main__":
    unittest.main()
