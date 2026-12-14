"""Host controller. Never import AIARE here."""
import copy
import re
import time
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


def snapshot(root, mode="boundary", folder=None):
    require(folder is not None, "Missing materialisation")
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
            data = local(folder.parents[2] / name)
        else:
            data = local(folder / name if name == "probe.py" else folder.parent / name)
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        require(not any(p.is_symlink() for p in target.parents), "Snapshot path")
        with target.open("xb") as stream:
            stream.write(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    content = b"DEV-004B disposable snapshot sentinel\n"
    with (root / SENTINEL).open("xb") as stream:
        stream.write(content)
    hashes[SENTINEL] = hashlib.sha256(content).hexdigest()
    return hashes


def verify(info, source, image):
    h, c = info["HostConfig"], info["Config"]
    require(info["Image"] == image and c["User"] == USER, "Image or user mismatch")
    require(h["NetworkMode"] == "none" and not h["ExtraHosts"] and
            not h["PortBindings"] and not h["Dns"] and
            set(info["NetworkSettings"]["Networks"]) <= {"none"}, "Network attachment")
    require(h["ReadonlyRootfs"] is True and h["Privileged"] is False
            and h["CapAdd"] in (None, []) and
            h["CapDrop"] == ["ALL"] and h["SecurityOpt"] == ["no-new-privileges:true"]
            and h["Tmpfs"] == {"/tmp": TMP} and h["IpcMode"] == "none"
            and h["PidMode"] == h["UTSMode"] == h["UsernsMode"] == ""
            and h["CgroupnsMode"] == "private"
            and h["Devices"] in (None, [])
            and all(h.get(key) in (None, []) for key in
                    ("DeviceRequests", "DeviceCgroupRules", "GroupAdd"))
            and h.get("Sysctls") in (None, {}), "Isolation mismatch")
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


def execute(mode, checkout, folder, expected, seen, parse, check_files):
    require(command("docker", "context", "show") == "desktop-linux", "Wrong Docker context")
    lock = local(folder / "requirements.lock")
    require(b" --hash=sha256:" in lock, "Missing reviewed Linux dependency lock")
    meta, = parse(command("docker", "image", "inspect", IMAGE).encode())
    verify_image(meta, lock)
    print("Verified linux/arm64 image", APPROVED_IMAGE, "lock", APPROVED_LOCK, flush=True)
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="dev004b-") as directory:
        source = Path(directory) / "source"
        sentinel = source.parent / "host-only"
        sentinel.write_text("synthetic")
        hashes = snapshot(source, mode, folder)
        require(hashes == expected, "Snapshot history")
        files = {k: ("100644", local(source / k)) for k in hashes}
        require({k: hashlib.sha256(v).hexdigest() for k, (_, v) in files.items()} == expected,
                "Snapshot changed")
        check_files(source, files)
        args = ["-i", *ENV, "python", "-I", "-B", "-S", "/workspace/probe.py",
                json.dumps(hashes), str(sentinel), str(checkout), str(Path.home()),
                json.dumps(ENV), mode]
        print(mode, BASE, flush=True)
        print("Snapshot manifest", json.dumps(hashes, sort_keys=True), flush=True)
        cid = command(
            "docker", "create", "--pull", "never", "--platform", "linux/arm64",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", USER,
            "--ipc", "none", "--tmpfs", "/tmp:" + TMP, "--pids-limit", "64",
            "--memory", "512m", "--memory-swap", "512m", "--cpus", "1",
            "--mount", f"type=bind,src={source},dst=/workspace,readonly",
            "--entrypoint", "/usr/bin/env", meta["Id"], *args)
        require(re.fullmatch("[0-9a-f]{64}", cid), "Invalid container ID")
        def remove():
            subprocess.run(["docker", "rm", "-f", cid], check=True, timeout=20)
            print("Removed", cid, time.time_ns(), flush=True)

        try:
            require(cid not in seen, "Repeated container")
            seen.add(cid)
            info, = parse(command("docker", "inspect", cid).encode())
            verify(info, source, meta["Id"])
            config = info["Config"]
            require(config["Entrypoint"] == ["/usr/bin/env"] and config["Cmd"] == args
                    and config["Env"] == meta["Config"]["Env"], "Command or environment")
            check_files(source, files)
            print("Container", cid, time.time_ns(), flush=True)
            print("Container configuration verified", flush=True)
            result = subprocess.run(["docker", "start", "-a", cid], stdout=subprocess.PIPE,
                                    text=True, timeout=60)
            print(result.stdout, flush=True)
            result.check_returncode()
            post, = parse(command("docker", "inspect", cid).encode())
            state = post["State"]
            print("Exit", cid, state["ExitCode"], time.time_ns())
            check_files(source, files)
            require(state["Status"] == "exited" and type(state["ExitCode"]) is int and
                    state["ExitCode"] == 0 and state["OOMKilled"] is False, "Probe failed")
            records = read_records(result.stdout, mode, parse)
        except BaseException as failure:
            try:
                remove()
            except BaseException as cleanup:
                raise BaseExceptionGroup("execution and cleanup", [failure, cleanup])
            raise
        remove()
        return hashes, records


def read_records(stdout, mode, parse):
    lines = [line for line in stdout.splitlines() if "B02_RESULT" in line]
    require(len(lines) == int(mode != "boundary"), "Missing or duplicate evidence")
    records = []
    for line in lines:
        require(line.startswith("B02_RESULT "), "Invalid result marker")
        record = parse(line[len("B02_RESULT "):].encode())
        validate_result(mode, record)
        records.append(record)
    return records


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


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def public(record):
    derived = copy.deepcopy(record)
    for call in derived["observation"]["calls"]:
        messages = call["messages"]
        require(type(messages) is list, "Missing full messages")
        call["messages"] = dict(count=len(messages), omitted=True, canonical_sha256=digest(messages))
    return derived


def main(mode, recheck, checkout, folder, snapshots, records, parse, check_files):
    require(mode in MODES, "Unknown mode")
    seen = set()
    first = None
    for index, step in enumerate((*MODES, "smoke")):
        recheck()
        result = execute(step, checkout, folder, snapshots[index], seen, parse, check_files)
        hashes, observed = result
        compare(hashes, snapshots[index])
        print("Snapshot digest", digest(hashes))
        if step == "smoke":
            raw, = observed
            reference = records[index - 1]
            compare({k: v for k, v in raw.items() if k != "observation"},
                    {k: v for k, v in reference.items() if k != "observation"})
            calls = raw["observation"]["calls"]
            expected_calls = reference["observation"]["calls"]
            require(len(calls) == len(expected_calls) and all(
                type(call["messages"]) is list and len(call["messages"]) == expected["messages"]["count"]
                for call, expected in zip(calls, expected_calls)), "Incomplete smoke calls")
            if first is None:
                first = result
                continue
            compare(first, result)
            for pair, reference in zip((first, result), records[2:], strict=True):
                raw, = pair[1]
                derived = public(raw)
                compare(derived, reference)
                print("Full and public observation digests", digest(raw["observation"]),
                      digest(derived["observation"]))
        else:
            compare(observed, [] if index == 0 else [records[index - 1]])
        if mode == step:
            return


if __name__ == "__main__":
    raise SystemExit("External checkpoint authorisation required")
