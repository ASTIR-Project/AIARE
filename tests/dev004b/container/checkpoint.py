"""Externally authenticated DEV-004B-03.0 launch copy. Standard library only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time

P = "038dd2a52835ea70b12fddc123895dc6eb6aa8ce"
I = "d7584edad33c3533e987c17810536ea7ee403972"
TREE = "9b0f7b2fdfdf43e3d0ea7ed099a3beaa6781994d"
TAG = "dev-004b-02-infrastructure-v1"
BRANCH = "astir-dev-004b-regression-baseline"
RESULTS = "ASTIR-Evaluation-Results"
SIBLINGS = {
    RESULTS: "db0221ee765c087c7ede0a550de83705f73737d3",
    "ASTIR-Development": "1f7d8d61b9f393da81701f4ba858188817269bc4",
    "ASTIR-RSEB": "a309e6713041f41a41599caf9bfcdbc3a9e3fc2f",
}
REPORT = "reports/DEV-004B-02/"
EVIDENCE = dict(results_checkpoint=SIBLINGS[RESULTS],
                sums="0b16b7398b83570068714e5bcd0bccdf91048812b67c5913b6cde67eca9d86e9",
                inventory="c773ce66c38680ecff3e842c046ed519a999cbf9c4dc228455eab8c33f7b9aa8",
                observation="9efb86aa4338ed43ef11e0c239dfbb6d9941ff45b075bdd3cd3bdc5d8323cabf")
HOST = "tests/dev004b/container/"
MODIFY = ("boundary.py", "check_offline.py")
ADD = ("checkpoint.py", "test_checkpoint.py", "CHECKPOINT.md")
MODES = ["boundary", "isolation", "import", "smoke"]
REFS = {
    "AIARE": {
        "dev-004b-02-infrastructure-v1": ["ab91de20aa6c96a5ce7ac5bddefae8ce807b9b9b", "d7584edad33c3533e987c17810536ea7ee403972"],
        "exp-001-v1": ["05bfd96d5b15d7e77bf57399ea4257e48271ee6a", "038dd2a52835ea70b12fddc123895dc6eb6aa8ce"],
    },
    "ASTIR-Development": {
        "exp-001-evaluation-v1": ["1e18d23289254329e8a92bdf406616e1616212b6", "902af0c2fb1316dd9091760e77712a7863a52d6d"],
        "exp-001-v1": ["10d8159b3bf0ff7878475dc8445b66e8513264c4", "5c605129aa499640f4b0dbe9289f91438f0a7de1"],
        "exp-002-pilot-v1": ["80dd7c5971d400fcbe79c3cb0db9a91b025e88e8", "400748d2394efcb5d2da68bfa6114ccdace0bf3f"],
    },
    "ASTIR-Evaluation-Results": {
        "exp-001-evaluation-v1": ["5c16a701a5b16dfed5a3568977b28ee4e2951f4e", "b807301c82639845f1aaf03c0611611414c59d78"],
        "exp-001-v1": ["29a3127de64972a3e6777f6fbcbe7d0b1b8ec061", "5902abcb23de2f817d31861ac1cb436a6e6fb013"],
        "exp-002-pilot-v1": ["97cc99e96a5cd66b7a5ae038e079448899fc1ac6", "2984bf7e25be1988bd90ddd16bcb5b0652905048"],
    },
    "ASTIR-RSEB": {
        "exp-001-v1": ["a9cd4ad5ba00256588439be3263c59787c536300", "c9b6c74a161cb9b5884c50a53ff3b7d3785e1eed"],
        "v0.3.0": ["c1deb8b46bd2182239425285cc104ebd3af82dc4", "a309e6713041f41a41599caf9bfcdbc3a9e3fc2f"],
    },
}
GIT_ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C", HOME="/dev/null",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def parse(data):
    def unique(items):
        require(len(dict(items)) == len(items), "duplicate key")
        return dict(items)
    obj = json.loads(data.decode("utf8"), object_pairs_hook=unique)
    canonical(obj)  # Reject infinities including exponent overflow.
    return obj


def physical(path):
    require(path.is_absolute() and path.resolve(strict=True) == path and
            not any(x.is_symlink() for x in (path, *path.parents)), "physical path")
    return path


def regular(path):
    st = physical(path).lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "regular file")
    return path.read_bytes()


def external(path, workspace, digest):
    require(not physical(path).is_relative_to(workspace) and
            not any((p / ".git").exists() for p in path.parents), "external authority")
    data = regular(path)
    require(sha(data) == digest, "authority digest")
    return data


def pins(commit):
    return {name: dict(commit=oid, branch=BRANCH if name == "AIARE" else "main",
                       origin=("ASTIR-Project/" if name in ("AIARE", "ASTIR-RSEB")
                               else "schlotze/") + name)
            for name, oid in {"AIARE": commit, **SIBLINGS}.items()}


def identifier(value, size):
    require(type(value) is str and re.fullmatch("[0-9a-f]{%d}" % size, value), "identity")
    return value


def label(value):
    require(type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._:-]{0,159}", value),
            "approval label")
    return value


def policy(commit, tree, verifier, approval, changes):
    return dict(schema_version=1, approval_id=label(approval), task="DEV-004B-03.0",
                scope="historical-compatibility", production_commit=P, infrastructure_commit=I,
                infrastructure_tag=TAG, infrastructure_tag_object=REFS["AIARE"][TAG][0],
                development_commit=identifier(commit, 40), development_tree=identifier(tree, 40),
                development_branch=BRANCH, approved_commits=[dict(commit=commit, parent=I)],
                permitted_changes=changes, repository_pins=pins(commit), historical_evidence=EVIDENCE,
                protected_refs=REFS, allowed_modes=MODES, verifier_sha256=identifier(verifier, 64))


def load_authorisation(path, workspace, digest, verifier):
    m = parse(external(path, workspace, digest))
    changes = []
    for name, row in zip((*MODIFY, *ADD), m["permitted_changes"], strict=True):
        edit = name in MODIFY
        changes.append(dict(path=HOST + name, operation="modify" if edit else "add",
                            previous_blob=identifier(row["previous_blob"], 40) if edit else None,
                            previous_sha256=identifier(row["previous_sha256"], 64) if edit else None,
                            previous_mode="100644" if edit else None, new_mode="100644",
                            new_blob=identifier(row["new_blob"], 40),
                            new_sha256=identifier(row["new_sha256"], 64),
                            purpose=label(row["purpose"]), runtime_exposure="host-only"))
    expected = policy(m["development_commit"], m["development_tree"], verifier,
                      m["approval_id"], changes)
    require(canonical(m) == canonical(expected), "manifest contract")
    return expected


def git(repo, *args):
    result = subprocess.run(["git", "--no-replace-objects", "--no-lazy-fetch",
                             "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                             "-c", "core.filemode=true", "-C", str(repo), *args],
                            env=GIT_ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    require(result.returncode == 0, "local Git " + args[0])
    return result.stdout


def line(repo, *args):
    return git(repo, *args).decode().removesuffix("\n")


def repository(repo, pin, tags):
    db = physical(repo / ".git")
    require(db.is_dir(), "standalone checkout")
    for marker in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                   "BISECT_START", "rebase-merge", "rebase-apply", "sequencer",
                   "index.lock", "HEAD.lock", "packed-refs.lock", "config.lock"):
        try:
            (db / marker).lstat()
        except FileNotFoundError:
            continue
        raise ValueError("active Git operation or lock: " + marker)
    for item in ("objects", "objects/info", "refs", "info", "config", "HEAD", "index"):
        if (db / item).exists() or (db / item).is_symlink():
            physical(db / item)
    for item in ("commondir", "shallow", "info/grafts", "objects/info/alternates",
                 "objects/info/http-alternates", "info/sparse-checkout", "config.worktree"):
        require(not os.path.lexists(db / item), "unsupported Git layout")
    require(not any(p.is_symlink() for sub in ("objects", "refs")
                    for p in (db / sub).rglob("*")), "redirected Git storage")
    require(not any((db / "refs").rglob("*.lock")), "active Git reference lock")
    for item in ("packed-refs", "logs", "objects/pack"):
        require(not (db / item).is_symlink(), "redirected Git storage")
    keys = line(Path("/"), "config", "--file", str(db / "config"), "--no-includes",
                "--name-only", "--list").splitlines()
    for key in keys:
        require(re.fullmatch(r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|"
                             r"ignorecase|precomposeunicode)|branch\..+\.(remote|merge)|"
                             r"remote\.origin\.(url|fetch)|lfs\.repositoryformatversion|submodule.active",
                             key), "unsupported Git config")
    require(line(repo, "rev-parse", "--show-toplevel") == str(repo) and
            line(repo, "rev-parse", "--absolute-git-dir") == str(db), "repository root")
    require(line(repo, "config", "--get-all", "remote.origin.url").removesuffix(".git") in
            ("https://github.com/" + pin["origin"], "git@github.com:" + pin["origin"]), "origin")
    require(line(repo, "symbolic-ref", "--no-recurse", "HEAD") == "refs/heads/" + pin["branch"],
            "branch")
    require(line(repo, "rev-parse", "HEAD") == pin["commit"], "HEAD")
    if repo.name == "AIARE":
        require(line(repo, "rev-parse", "--verify", "refs/heads/main") == P,
                "production main")
    require(not git(repo, "for-each-ref", "refs/replace"), "replacement")
    actual = line(repo, "for-each-ref", "--format=%(refname) %(objecttype) %(objectname) "
                  "%(*objecttype) %(*objectname) %(symref)", "refs/tags").splitlines()
    require(actual == sorted(f"refs/tags/{k} tag {oid} commit {target} "
                             for k, (oid, target) in tags.items()), "protected refs")
    # Check object hashes and connectivity, including annotated objects and trees.
    git(repo, "fsck", "--full", "--no-reflogs", "--no-dangling")
    require(all(row.startswith(b"H ") for row in git(repo, "ls-files", "-v", "-z").split(b"\0")[:-1]),
            "concealed index")
    require(not git(repo, "diff-index", "--cached", "--raw", "-z", "--no-renames", "HEAD"),
            "dirty checkout index")
    require(not git(repo, "status", "--porcelain=v1", "-z", "-uall", "--ignore-submodules=none"),
            "dirty checkout")


def inventory(repo, oid):
    result = {}
    directories = set()
    for entry in git(repo, "ls-tree", "-rtz", oid).split(b"\0")[:-1]:
        meta, name = entry.decode().split("\t", 1)
        mode, kind, blob = meta.split()
        if kind == "tree":
            require(mode == "040000" and name not in directories, "tree directory")
            directories.add(name)
            continue
        require(kind == "blob" and mode in ("100644", "100755") and name not in result,
                "tree type")
        result[name] = (mode, blob)
    require(directories == {str(p) for k in result for p in Path(k).parents if p != Path(".")},
            "empty or noncanonical tree")
    return result


def blob(repo, entry):
    data = git(repo, "cat-file", "blob", entry[1])
    header = ("blob %d\0" % len(data)).encode()
    require(hashlib.sha1(header + data).hexdigest() == entry[1], "blob identity")
    return data


def history(repo, oid, tree, parent):
    require(line(repo, "show", "-s", "--format=%T %P", oid) == tree + " " + parent,
            "tree or ancestry")


def changed(old, new):
    return {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def verify_delta(repo, old, new, rows):
    require(changed(old, new) == {row["path"] for row in rows}, "delta paths")
    for row in rows:
        path = row["path"]
        for prefix, files in (("previous", old), ("new", new)):
            mode = row[prefix + "_mode"]
            if mode is None:
                require(path not in files, "addition")
            else:
                require(files.get(path) == (mode, row[prefix + "_blob"]) and
                        sha(blob(repo, files[path])) == row[prefix + "_sha256"], "delta content")


def check_files(root, files):
    physical(root)
    expected = {root / k for k in files}
    for path in list(expected):
        require(root in path.parents and ".." not in path.parts, "input path")
        expected.update(p for p in path.parents if root in p.parents)
    def inaccessible(error):
        raise error

    actual = {directory / name for directory, dirs, names in root.walk(on_error=inaccessible)
              for name in dirs + names}
    require(actual == expected, "physical inventory")
    for name, (mode, data) in files.items():
        path = root / name
        require(regular(path) == data and (path.stat().st_mode & 0o7111) ==
                (0o111 if mode == "100755" else 0), "physical content or mode")


def subset(files, prefix):
    return {k[len(prefix):]: v for k, v in files.items() if k.startswith(prefix)}


def acquire(repo, tree, prefix):
    return {k: (v[0], blob(repo, v)) for k, v in subset(tree, prefix).items()}


def checksums(data, digest, count):
    require(sha(data) == digest, "checksum identity")
    rows = [line.split("  ", 1) for line in data.decode().splitlines()]
    require(len(rows) == count, "checksum count")
    result = {k: v for v, k in rows}
    require(len(result) == count, "duplicate checksum")
    return result


def results(files):
    sums = checksums(files["SHA256SUMS"], EVIDENCE["sums"], 16)
    require(sums == {k: sha(v) for k, v in files.items() if k != "SHA256SUMS"}, "publication")
    records = parse(files["derived/manifest.json"])[-1]["results"]
    require([r["mode"] for r in records] == ["isolation", "import", "smoke", "smoke"],
            "result sequence")
    for n in (1, 2):
        sample = parse(files[f"derived/smoke-{n}.json"])
        require(canonical(sample) == canonical(records[n + 1]) == canonical(records[-1])
                and sha(canonical(sample["observation"])) == EVIDENCE["observation"],
                "historical smoke")
    return records


def historical(repo, files):
    records = results(files)
    lines = []
    for name in ("AIARE", "ASTIR-Development", RESULTS, "ASTIR-RSEB"):
        lines.append("." if name == "AIARE" else "../" + name)
        lines.extend(f"{oid} refs/tags/{tag}" for tag, (oid, _) in REFS[name].items()
                     if tag != TAG)
    require(files["manifests/tags.txt"].decode().splitlines() == lines, "historical tags")
    history(repo, I, TREE, P)
    prod, infra = inventory(repo, P), inventory(repo, I)
    hashes = checksums(files["manifests/AIARE.sha256"], EVIDENCE["inventory"], 21)
    require(changed(prod, infra) == hashes.keys() and not prod.keys() & hashes.keys(),
            "infrastructure additions")
    for k, digest in hashes.items():
        mode = "100755" if k in (HOST + "build-image.sh", HOST + "run-offline.sh") else "100644"
        require(infra[k][0] == mode and sha(blob(repo, infra[k])) == digest, "infrastructure")
    manifests = parse(files["manifests/snapshots.json"])
    require(list(map(len, manifests)) == [14, 8, 21, 23, 23] and manifests[-2] == manifests[-1],
            "snapshot counts")
    sources = {}
    for manifest in manifests:
        for name, digest in manifest.items():
            if name.startswith("backend/"):
                data = blob(repo, prod[name])
                sources[name] = (prod[name][0], data)
            elif name == "snapshot-sentinel.txt":
                data = b"DEV-004B disposable snapshot sentinel\n"
            else:
                key = (HOST if name == "probe.py" else "tests/dev004b/") + name
                data = blob(repo, infra[key])
            require(sha(data) == digest, "historical snapshot")
    require(len(sources) == 12, "production count")
    return infra, sources, manifests, records


def verify(workspace, m):
    for name, pin in m["repository_pins"].items():
        repository(workspace / name, pin, REFS[name])
    repo = workspace / "AIARE"
    commit = m["development_commit"]
    history(repo, commit, m["development_tree"], I)
    current = inventory(repo, commit)
    evidence = workspace / RESULTS
    published = acquire(evidence, inventory(evidence, SIBLINGS[RESULTS]), REPORT)
    check_files(evidence / REPORT, published)
    infra, sources, manifests, records = historical(repo, {k: v for k, (_, v) in published.items()})
    verify_delta(repo, infra, current, m["permitted_changes"])
    tests = acquire(repo, current, "tests/")
    check_files(repo / "tests", tests)
    for prefix in {str(Path(k).parent) + "/" for k in sources}:
        check_files(repo / prefix, acquire(repo, current, prefix))
    host = {"tests/" + k: v for k, v in tests.items() if k.startswith("dev004b/")}
    require(sha(host[HOST + "checkpoint.py"][1]) == m["verifier_sha256"], "verifier copy")
    return host | sources, manifests, records


def materialise(root, inputs):
    physical(root)
    require(not any(root.iterdir()), "nonempty destination")
    for k, (mode, data) in inputs.items():
        path = root / k
        require(root in path.parents and ".." not in path.parts, "destination")
        path.parent.mkdir(parents=True, exist_ok=True)
        physical(path.parent)
        with path.open("xb") as stream:
            stream.write(data)
        path.chmod(0o755 if mode == "100755" else 0o644)
    check_files(root, inputs)


def guarded(action, final):
    try:
        action()
    except BaseException as failure:
        try:
            final()
        except BaseException as integrity:
            raise BaseExceptionGroup("execution and final integrity", [failure, integrity])
        raise
    final()


def launch(workspace, manifest, digest, verifier, mode):
    require(mode in MODES + ["host"], "mode")
    require(physical(Path.home()) == Path(pwd.getpwuid(os.getuid()).pw_dir), "host home")
    physical(workspace)
    external(Path(__file__), workspace, verifier)
    m = load_authorisation(manifest, workspace, digest, verifier)
    before = verify(workspace, m)
    inputs, snapshots, records = before
    require(not Path("/private/tmp").is_relative_to(workspace), "disposable root")
    print("Checkpoint", time.time_ns(), digest, canonical(m).decode(), flush=True)
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        root = Path(tmp)
        folder = root / HOST

        def recheck():
            external(Path(__file__), workspace, verifier)
            external(manifest, workspace, digest)
            require(verify(workspace, m) == before, "repository changed")
            check_files(root, inputs)

        def run():
            materialise(root, inputs)
            recheck()
            subprocess.run([sys.executable, "-I", "-B", "-S", "check_offline.py"],
                           cwd=folder, check=True, timeout=90, env={"PATH": GIT_ENV["PATH"]})
            recheck()
            if mode != "host":
                namespace = {"__name__": "approved_boundary"}
                exec(compile(inputs[HOST + "boundary.py"][1], "boundary.py", "exec"), namespace)
                namespace["main"](mode, recheck, workspace / "AIARE", folder,
                                  snapshots, records, parse, check_files)
        guarded(run, recheck)
    print("Final repository verification passed", time.time_ns())


if __name__ == "__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and __debug__, "use -I -B -S")
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("digest")
    parser.add_argument("verifier")
    parser.add_argument("mode", choices=["host", *MODES])
    launch(**vars(parser.parse_args()))
