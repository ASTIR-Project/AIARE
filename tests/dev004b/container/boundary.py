"""Host controller. Never import AIARE here."""
import argparse
import sys
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

BASE = "038dd2a52835ea70b12fddc123895dc6eb6aa8ce"
IMAGE = "astir-aiare-regression:dev004b-v1"
APPROVED_IMAGE = "sha256:c3aa336ef6f7314a6149420787d645f5d837d9f04d9f1a97988b338e4524679b"
APPROVED_LOCK = "c2b1d640d8a7bf583f2fc37f25a92ca3296be7dd3d3a9ae95ad143d8acf92a54"
SENTINEL = "snapshot-sentinel.txt"
USER = "65532:65532"
TMP = "rw,nosuid,nodev,noexec,size=64m,mode=1777"
ENV = ["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "HOME=/tmp", "TMPDIR=/tmp",
       "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "LANGCHAIN_TRACING_V2=false",
       "LANGSMITH_TRACING=false", "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1",
       "ANONYMIZED_TELEMETRY=false", "ENABLE_SECURITY_AGENT=false"]
FILES = ["backend/agents/workflows.py", "backend/models/schemas.py",
         "backend/prompts/__init__.py"] + [
    f"backend/prompts/{name}_prompt.py" for name in
    "analysis elicitation impact judge router security specification traceability validation".split()
]


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def command(*args):
    return subprocess.check_output(args, timeout=20).decode().strip()


MODES = ("boundary", "isolation", "import", "smoke")
COMMON = "bootstrap.py guards.py doubles.py recorder.py conftest.py test_isolation.py".split()


def local(name):
    path = Path(name)
    require(not any(part.is_symlink() for part in (path, *path.parents))
            and path.is_file(), f"Unsafe or missing input {name}")
    return path.read_bytes()


def snapshot(root, mode="boundary"):
    require(mode in MODES, "Unknown mode")
    sources = [] if mode == "isolation" else FILES
    tests = [] if mode == "boundary" else COMMON.copy()
    if mode in ("import", "smoke"):
        tests.append("workflow_runner.py")
    if mode == "smoke":
        tests.extend(["test_workflow_smoke.py", "fixtures/smoke.json"])
    hashes = {}
    for name in sources + ["probe.py"] + tests:
        if name in sources:
            entry = command("git", "ls-tree", BASE, "--", ":(top)" + name)
            require(entry.startswith("100644 blob ") or entry.startswith("100755 blob "),
                    f"Missing or unsafe Git blob {name}")
            data = subprocess.check_output(["git", "cat-file", "blob", f"{BASE}:{name}"], timeout=10)
        else:
            data = local(name if name == "probe.py" else "../" + name)
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    content = b"DEV-004B disposable snapshot sentinel\n"
    (root / SENTINEL).write_bytes(content)
    hashes[SENTINEL] = hashlib.sha256(content).hexdigest()
    return hashes


def verify(info, source, image):
    h, c = info["HostConfig"], info["Config"]
    require(info["Image"] == image and c["User"] == USER, "Image or user mismatch")
    require(h["NetworkMode"] == "none" and not h["ExtraHosts"] and
            not h["PortBindings"] and not h["Dns"] and
            set(info["NetworkSettings"]["Networks"]) <= {"none"}, "Network attachment")
    require(h["ReadonlyRootfs"] and not h["Privileged"] and not h["CapAdd"] and
            h["CapDrop"] == ["ALL"] and "no-new-privileges:true" in h["SecurityOpt"]
            and h["Tmpfs"] == {"/tmp": TMP} and h["IpcMode"] == "none"
            and not h["PidMode"] and not h["Devices"], "Isolation mismatch")
    require(h["Memory"] == h["MemorySwap"] == 536870912 and
            h["NanoCpus"] == 1000000000 and h["PidsLimit"] == 64, "Limit mismatch")
    mounts = info["Mounts"]
    require(len(mounts) == 1, "Unexpected mounts")
    m = mounts[0]
    require(m["Type"] == "bind" and m["Source"] == str(source) and
            m["Destination"] == "/workspace" and not m["RW"], "Invalid snapshot bind")
    allowed = {"PATH", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256",
               "PYTHON_PIP_VERSION", "PYTHON_SETUPTOOLS_VERSION"}
    require(all(item.partition("=")[0] in allowed for item in c["Env"]), "Unexpected image or proxy environment")


def verify_image(meta, lock):
    require(meta["Id"] == APPROVED_IMAGE, f"Unapproved image identity: {meta['Id']}")
    require(meta["Os"] == "linux" and meta["Architecture"] == "arm64", "Wrong platform")
    require(hashlib.sha256(lock).hexdigest() == APPROVED_LOCK and
            (meta["Config"]["Labels"] or {}).get("dev004b.lock") == APPROVED_LOCK,
            "Unapproved dependency lock or image lock label")


def execute(mode, shared=None):
    require(command("git", "rev-parse", "HEAD") == BASE, "Wrong baseline")
    lock = local("requirements.lock")
    require(b" --hash=sha256:" in lock, "Missing reviewed Linux dependency lock")
    meta, = json.loads(command("docker", "image", "inspect", IMAGE))
    verify_image(meta, lock)
    print("Verified linux/arm64 image", APPROVED_IMAGE, "lock", APPROVED_LOCK, flush=True)
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="dev004b-") as directory:
        source = Path(directory) / "source"
        sentinel = source.parent / "host-only"
        sentinel.write_text("synthetic")
        hashes = snapshot(source, mode)
        if shared is not None:
            for name, digest in hashes.items():
                require(shared.setdefault(name, digest) == digest, f"Changed input {name}")
        print(mode, BASE, flush=True)
        print("Snapshot manifest", json.dumps(hashes, sort_keys=True), flush=True)
        cid = command(
            "docker", "create", "--pull", "never", "--platform", "linux/arm64",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", USER,
            "--ipc", "none", "--tmpfs", "/tmp:" + TMP, "--pids-limit", "64",
            "--memory", "512m", "--memory-swap", "512m", "--cpus", "1",
            "--mount", f"type=bind,src={source},dst=/workspace,readonly",
            "--entrypoint", "/usr/bin/env", meta["Id"], "-i", *ENV,
            "python", "-I", "-B", "-S", "/workspace/probe.py",
            json.dumps(hashes), str(sentinel), str(Path.cwd().parents[2]), str(Path.home()),
            json.dumps(ENV), mode)
        try:
            verify(json.loads(command("docker", "inspect", cid))[0], source, meta["Id"])
            print("Container configuration verified", flush=True)
            result = subprocess.run(["docker", "start", "-a", cid], stdout=subprocess.PIPE,
                                    text=True, timeout=60)
            print(result.stdout, flush=True)
            result.check_returncode()
            state = json.loads(command("docker", "inspect", cid))[0]["State"]
            require(state["Status"] == "exited" and state["ExitCode"] == 0 and
                    not state["OOMKilled"], "Probe failed")
            records = [json.loads(line.removeprefix("B02_RESULT "))
                       for line in result.stdout.splitlines() if line.startswith("B02_RESULT ")]
            require(len(records) == int(mode != "boundary"), "Missing or duplicate evidence")
            if records:
                validate_result(mode, records[0])
            return hashes, records
        finally:
            subprocess.run(["docker", "rm", "-f", cid], check=True, timeout=20)


def repositories():
    identities = {}
    for repo, revision in {
        "AIARE": BASE,
        "ASTIR-RSEB": "a309e6713041f41a41599caf9bfcdbc3a9e3fc2f",
        "ASTIR-Development": "8332ff3c0fb85ff464322a4ab246ce3cc1cb1c3c",
        "ASTIR-Evaluation-Results": "2984bf7e25be1988bd90ddd16bcb5b0652905048",
    }.items():
        def git(*args):
            return command("git", "-C", str(Path.cwd().parents[3] / repo), *args)
        require(git("rev-parse", "HEAD") == revision, repo + " revision changed")
        status = git("status", "--porcelain", "-uall")
        require(all(repo == "AIARE" and line.startswith("?? tests/")
                    for line in status.splitlines()), repo + " unexpected changes")
        branch = git("branch", "--show-current")
        if repo == "AIARE":
            require(branch == "astir-dev-004b-regression-baseline", "Wrong branch")
        identities[repo] = (revision, branch, status, git("tag", "--list", "--format=%(refname) %(objectname)"))
        print(repo, revision, branch, status)
    return identities


def validate_result(mode, record):
    require(record["mode"] == mode, "Wrong evidence")
    expected = [] if mode == "isolation" else [dict(
        identifier="COMP-04-IPV6-PROBE", phase="workflow import",
        operation="audit:socket.bind", caller="urllib3.util.connection._has_ipv6",
        source_sha256="2633bbdb69731e5ccb5cf4e4afd65605d86c7979cc5633126f50c92d5ad74a74",
        destination="loopback", family="AF_INET6", address=["::1", 0],
        outcome="OSError.EADDRNOTAVAIL", bind_executed=False)]
    require(json.dumps(record.get("compatibility"), sort_keys=True) ==
            json.dumps(expected, sort_keys=True), "Invalid compatibility evidence")


def compare(first, second):
    require(json.dumps(first, sort_keys=True, allow_nan=False) ==
            json.dumps(second, sort_keys=True, allow_nan=False), "Smoke evidence differs")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=MODES, nargs="?", default="boundary")
    mode = parser.parse_args().mode
    if mode == "boundary":
        execute(mode)
        return
    before = repositories()
    subprocess.run([sys.executable, "-I", "-B", "-S", "check_offline.py"], check=True)
    require(command("docker", "context", "show") == "desktop-linux", "Wrong Docker context")
    shared = {}
    for step in MODES:
        first = execute(step, shared)
        if step == "smoke":
            compare(first, execute(step, shared))
            print("Identical smoke manifests and observations")
        if step == mode:
            break
    with tempfile.TemporaryDirectory() as directory:
        current = snapshot(Path(directory) / "source", mode)
        require(current == first[0], "Final inputs changed")
    require(before == repositories(), "Repository state changed")
    print("Final repository verification passed")


if __name__ == "__main__":
    main()
