"""Host-only checks. Run with python3 -I -B check_offline.py from this directory."""
import errno
import ipaddress
import runpy
import tempfile
from pathlib import Path
from unittest.mock import Mock

probe = runpy.run_path("probe.py")
controller = runpy.run_path("boundary.py")


def reject(label, function, *args):
    try:
        function(*args)
    except (RuntimeError, SystemExit) as exc:
        print(f"Rejected {label}: {exc}")
    else:
        raise RuntimeError(f"Accepted {label}")


links = {"lo": (9, "unknown")}
addresses = [("lo", ipaddress.ip_address(a)) for a in ("127.0.0.1", "::1")]
check = probe["verify_links"]
check(links, addresses)
links["gre0"] = (0, "down")
check(links, addresses)
for name, state in [("eth0", (0, "down")), ("gre0", (1, "down")), ("gre0", (0, "up")),
                    ("lo", (8, "unknown")), ("gre0", (0, ""))]:
    reject(f"{name} {state}", check, {**links, name: state}, addresses)
for value in ("192.0.2.2", "2001:db8::2"):
    reject(value, check, links, addresses + [("gre0", ipaddress.ip_address(value))])

routes = probe["verify_routes"]
v4 = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
v6 = ("0" * 32 + " 00 ") * 2 + "0" * 32 + " 00000000" * 4 + " lo\n"
hosts = "127.0.0.1 localhost\n"
routes(v4, v6, hosts)
reject("external IPv4 route", routes, v4 + "gre0 00000000 00000000 0001 0 0 0 00000000 0 0 0", v6, hosts)
reject("external IPv6 route", routes, v4, v6.replace("lo", "gre0"), hosts)
reject("empty IPv6 table", routes, v4, "", hosts)
reject("host alias", routes, v4, v6, hosts + "192.0.2.2 HOST.DOCKER.INTERNAL")

denial = probe["verify_denial"]
for addr in ("192.0.2.1", "2001:db8::1"):
    connect = Mock(side_effect=OSError(errno.ENETUNREACH, "synthetic"))
    denial(connect, addr)
    connect.assert_called_once_with((addr, 443))
    reject("TCP success", denial, Mock(return_value=None), addr)
    reject("timeout", denial, Mock(side_effect=TimeoutError("timeout")), addr)
    reject("refusal", denial, Mock(side_effect=OSError(errno.ECONNREFUSED, "refused")), addr)

lock = Path("requirements.lock").read_bytes()
meta = dict(Id=controller["APPROVED_IMAGE"], Os="linux", Architecture="arm64",
            Config={"Labels": {"dev004b.lock": controller["APPROVED_LOCK"]}})
image = controller["verify_image"]
image(meta, lock)
reject("changed ID", image, dict(meta, Id=controller["IMAGE"]), lock)
reject("changed platform", image, dict(meta, Architecture="amd64"), lock)
reject("changed lock", image, meta, lock + b"x")
reject("changed label", image, dict(meta, Config={"Labels": {}}), lock)

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory) / "source"
    manifest = controller["snapshot"](root)
    if len(manifest) != 14 or set(manifest) != {*controller["FILES"], "probe.py", "snapshot-sentinel.txt"}:
        raise RuntimeError("Unexpected manifest")
    verify = probe["verify_snapshot"]
    verify(root, manifest)
    extra = root / "host-only"
    extra.touch()
    reject("extra file", verify, root, manifest)
    extra.unlink()
    target = root / "snapshot-sentinel.txt"
    if target.read_bytes() != b"DEV-004B disposable snapshot sentinel\n":
        raise RuntimeError("Unexpected sentinel content")
    target.write_bytes(b"changed")
    reject("changed sentinel", verify, root, manifest)
    target.unlink()
    reject("missing sentinel", verify, root, manifest)
print("Host-only checks passed")

import ast
import json

for mode in controller["MODES"][1:]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "source"
        manifest = controller["snapshot"](root, mode)
        verify(root, manifest)
        assert (root / "backend").exists() == (mode != "isolation")
        assert (root / "fixtures").exists() == (mode == "smoke")
        assert not any(name.endswith(("retrievers.py", "llm_factory.py", "main.py", "cli.py"))
                       for name in manifest)
        for file in root.rglob("*.py"):
            compile(file.read_bytes(), str(file), "exec")
        target = root / "guards.py"
        target.unlink()
        target.symlink_to("bootstrap.py")
        reject("symlink", verify, root, manifest)

reject("invalid mode", controller["snapshot"], root, "native")
compare = controller["compare"]
compare({"a": 1}, {"a": 1})
reject("changed evidence", compare, ["a", "b"], ["b", "a"])
case = json.loads(Path("../fixtures/smoke.json").read_bytes())
assert case["initial"]["execution_plan"] == ["elicitation"]
assert case["assessment"]["decision"] == "PASS"
assert all(item["risk_classification"] == "Low" for item in case["candidate"]["requirements"])
tree = ast.parse(Path("../test_isolation.py").read_bytes())
assert len(tree.body[-1].decorator_list[0].args[1].elts) == 18
bootstrap = ast.parse(Path("../bootstrap.py").read_bytes())
invocation, = (node for node in ast.walk(bootstrap)
               if isinstance(node, ast.Call) and ast.unparse(node.func) == "pytest.main")
options = [arg.value for arg in invocation.args[0].elts if isinstance(arg, ast.Constant)]
assert [arg for arg in options if arg.startswith("--capture")] == ["--capture=no"]
print("Extended host checks passed")

# Exercise orchestration with no Docker subprocess or application imports.
from unittest.mock import patch
import sys

main = controller["main"]
for args, expected in [([], ["boundary"]), (["isolation"], ["boundary", "isolation"]),
                       (["import"], ["boundary", "isolation", "import"]),
                       (["smoke"], [*controller["MODES"], "smoke"])]:
    steps = []
    def simulated(mode, shared=None):
        steps.append(mode)
        return {}, []
    with patch.object(sys, "argv", ["boundary.py", *args]), patch.dict(main.__globals__, {
        "repositories": lambda: {}, "command": lambda *args: "desktop-linux",
        "print": Mock(), "execute": simulated, "snapshot": lambda *args: {}, "subprocess": Mock(),
    }):
        main()
    assert steps == expected

for failure in controller["MODES"]:
    steps = []
    def stop(mode, shared=None):
        steps.append(mode)
        if mode == failure:
            raise RuntimeError("prerequisite")
        return {}, []
    with patch.object(sys, "argv", ["boundary.py", "smoke"]), patch.dict(main.__globals__, {
        "repositories": lambda: {}, "command": lambda *args: "desktop-linux",
        "execute": stop, "subprocess": Mock(),
    }):
        reject(failure + " failure", main)
    assert steps == list(controller["MODES"][:controller["MODES"].index(failure) + 1])
print("Simulated sequence and stop conditions passed")

# Pure test helpers only. Do not install hooks, register backend modules or open sockets.
from types import ModuleType
ledger = ModuleType("recorder")
vars(ledger).update(runpy.run_path("../recorder.py"))
ledger.deny.__globals__["phase"] = "isolation"
with patch.dict(sys.modules, {"recorder": ledger}):
    guards = runpy.run_path("../guards.py", run_name="guards")
    doubles = runpy.run_path("../doubles.py", run_name="doubles")
for operation, event, args in [
    ("configuration", "open", ("/synthetic/.env", "r", 0)),
    ("storage", "open", ("/workspace/x", "w", 1)),
    ("process", "subprocess.Popen", ()),
    ("network", "socket.connect", ()),
    ("network", "socket.getaddrinfo", ()),
    ("network", "socket.sendto", ()),
]:
    try:
        guards["audit"](event, args)
    except ledger.Forbidden as error:
        assert str(error) == operation
    else:
        raise AssertionError(event)
    try:
        ledger.validate()
    except ledger.ScenarioViolation:
        ledger.acknowledge(operation)
    else:
        raise AssertionError("Swallowed violation lost")
guards["audit"]("os.chdir", ("/workspace",))
schema = Mock(__name__="Synthetic")
schema.model_validate.return_value.model_dump.return_value = {"value": 1}
doubles["script"].append(("synthetic", schema, {"value": 1}))
messages = [("user", "synthetic")]
doubles["get_llm"]("synthetic").with_structured_output(schema, method="json_mode").invoke(messages)
messages.clear()
assert doubles["calls"][0]["messages"] == [("user", "synthetic")]
schema.model_validate.assert_called_once_with({"value": 1}, strict=True)
doubles["consumed"]()
ledger.validate()
print("Simulated audit events, ledger and mock schema passed")

# Collection inspects module globals before the first clean-ledger fixture.
from inspect import unwrap

retriever = doubles["retriever"]
before = ledger.events.copy()
for obj in (retriever, doubles["Model"]("synthetic", schema, {})):
    for name in ("_mock_name", "__wrapped__", "__bases__", "__test__", "__self__"):
        assert not hasattr(obj, name)
        assert getattr(obj, name, None) is None
        try:
            getattr(obj, name)
        except AttributeError:
            pass
        else:
            raise AssertionError(name)
    assert unwrap(obj) is obj
    with patch.object(obj, "__wrapped__", schema, create=True):
        assert unwrap(obj) is schema
    assert unwrap(obj) is obj
assert ledger.events == before and not doubles["retrievals"]
ledger.validate()

for operation, action in [
    ("retrieval", lambda: retriever.retrieve("extra", technical_domain="fake")),
    ("retriever:ingest", lambda: retriever.ingest([])),
    ("retriever:persist", lambda: retriever.persist()),
    ("retriever:search", lambda: retriever.search),
    ("retriever:_delegate", lambda: retriever._delegate),
    ("retriever:__other__", lambda: retriever.__other__),
]:
    try:
        action()
    except ledger.Forbidden as error:
        assert str(error) == operation
    else:
        raise AssertionError(operation)
    try:
        ledger.validate()
    except ledger.ScenarioViolation:
        ledger.acknowledge(operation)
    else:
        raise AssertionError("Swallowed violation lost")
ledger.validate()
print("Five metadata probes per substitute and six retrieval guard checks passed")

# Simulate a dependency swallowing exceptions. No hook installation or socket calls.
from contextlib import redirect_stderr
from io import StringIO
from threading import get_ident


def swallow(action, depth=20):
    if depth:
        return swallow(action, depth - 1)
    try:
        action()
    except ledger.Forbidden:
        return
    raise AssertionError("Operation escaped guard")


secret = "SYNTHETIC_SECRET"
opaque = Mock()
opaque.__repr__ = Mock(side_effect=AssertionError("argument representation"))
ledger.deny.__globals__["phase"] = "workflow import"
baseline = ledger.expected.copy()
stream = StringIO()
with redirect_stderr(stream):
    for event in ("connect", "bind", "sendto", "sendmsg", "getaddrinfo", "gethostbyname",
                  "gethostbyaddr", "getnameinfo"):
        target = "socket." + event
        swallow(lambda: guards["audit"](target, (opaque, ("::1", 0))))
        assert ledger.diagnostics[-1]["target"] == "audit:" + target
        if event == "bind":
            assert ledger.diagnostics[-1]["destination"] == "loopback"
    for target in ("socket.socket.connect", "socket.socket.connect_ex", "socket.socket.send",
                   "socket.socket.sendall", "socket.socket.sendto", "socket.socket.sendmsg",
                   "socket.socket.sendfile", "socket.getaddrinfo", "socket.gethostbyname",
                   "socket.gethostbyname_ex", "socket.gethostbyaddr", "socket.getnameinfo",
                   "socket.create_connection"):
        blocked = guards["reject"]("network", target)
        swallow(lambda: blocked(secret, opaque, (secret, 443), token=secret))
        assert ledger.diagnostics[-1]["target"] == target
        assert ledger.diagnostics[-1]["destination"] == "undisclosed"
opaque.__repr__.assert_not_called()
assert ledger.expected == baseline
assert ledger.events == baseline + [(get_ident(), "network")] * 21
assert len(ledger.diagnostics) == len(ledger.events)
for detail in ledger.diagnostics[len(baseline):]:
    assert detail["phase"] == "workflow import" and detail["thread"] == get_ident()
    assert detail["operation"] == "network" and len(detail["stack"]) == 16
    assert detail["caller"][1:3] == ("<lambda>", "check_offline.py")
    assert all("/" not in file and line > 0 for _, _, file, line in detail["stack"])
assert stream.getvalue().count("Denied operation") == 21
try:
    ledger.validate()
except ledger.ScenarioViolation as exc:
    report = str(exc) + stream.getvalue()
    assert secret not in report and str(Path.cwd()) not in report
    assert "audit:socket.bind" in str(exc) and "socket.create_connection" in str(exc)
else:
    raise AssertionError("Swallowed operations missing")
print("21 synthetic network denials, bounded diagnostics and redaction passed")

# Independent synthetic process. Compile the reference without executing it.
from types import SimpleNamespace, CodeType, FunctionType
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader
import socket

fresh = ModuleType("recorder")
exec(compile(Path("../recorder.py").read_bytes(), "recorder.py", "exec"), vars(fresh))
with patch.dict(sys.modules, {"recorder": fresh}):
    policy = runpy.run_path("../guards.py", run_name="guards")["audit"].__globals__
name = policy["CONNECTION"]
path = str(policy["SOURCE"])
local = Path("../../../.venv/lib/python3.13/site-packages/urllib3/util/connection.py")
source = local.read_bytes() if local.exists() else b"def _has_ipv6(host): pass\n"
if local.exists():
    with patch.object(Path, "read_bytes", return_value=source), patch.object(
            Path, "resolve", return_value=policy["SOURCE"]):
        policy["prepare_probe"]()
    print("Local urllib3 source digest verified")
else:
    policy["_reference"] = compile(source, path, "exec", dont_inherit=True)
    print("Synthetic code only, local urllib3 unavailable")
with patch.dict(policy, {"_reference": None}), patch.object(Path, "read_bytes", return_value=b"changed"), \
        patch.object(Path, "resolve", return_value=policy["SOURCE"]), redirect_stderr(StringIO()):
    # Keep this source rejection separate from the simulated network ledger.
    with patch.dict(policy, {"deny": Mock(side_effect=RuntimeError("source mismatch"))}):
        reject("changed source", policy["prepare_probe"])

module = ModuleType(name)
loader = SourceFileLoader(name, path)
module.__spec__ = spec_from_loader(name, loader)
module.__spec__._initializing = True
module.__loader__ = loader
module.__file__ = path
outer = compile(source, path, "exec", dont_inherit=True)
inner, = (c for c in outer.co_consts if type(c) is CodeType and c.co_name == "_has_ipv6")
module._has_ipv6 = FunctionType(inner, vars(module))
parent = SimpleNamespace(f_globals=vars(module), f_code=outer)
parent.f_back = SimpleNamespace(
    f_code=policy["_bootstrap"]._call_with_frames_removed.__code__,
    f_back=SimpleNamespace(f_code=SourceFileLoader.exec_module.__code__))
frame = SimpleNamespace(f_globals=vars(module), f_code=inner, f_back=parent)


class SyntheticSocket:
    family = socket.AF_INET6
    type = socket.SOCK_STREAM
    proto = 0


sock = SyntheticSocket()
delegated = Mock(side_effect=AssertionError("bind delegated"))
audit = policy["audit"]
address = ("::1", 0)


def attempt(addr=address, event="socket.bind"):
    audit(event, (sock, addr))
    delegated()


def denied(*args):
    count = len(fresh.events)
    try:
        attempt(*args)
    except fresh.Forbidden as exc:
        assert str(exc) == "network"
    else:
        raise AssertionError("Unexpected permission")
    assert len(fresh.events) == count + 1 and fresh.events[-1] == (get_ident(), "network")
    try:
        fresh.validate()
    except fresh.ScenarioViolation:
        return
    raise AssertionError("Swallowed violation missed")


fresh.phase = "workflow import"
with patch.dict(policy, dict(sys=SimpleNamespace(modules={name: module}, _getframe=lambda n: frame),
                             socket=SimpleNamespace(socket=SyntheticSocket, AF_INET6=socket.AF_INET6,
                                                    SOCK_STREAM=socket.SOCK_STREAM))), redirect_stderr(StringIO()):
    for obj, attr, wrong in [
        (fresh, "phase", "smoke"), (module, "__name__", "other"),
        (frame, "f_code", inner.replace(co_name="other")), (frame, "f_code", inner.replace()),
        (frame, "f_globals", vars(module).copy()), (parent, "f_code", inner),
        (parent.f_back, "f_code", inner), (parent.f_back.f_back, "f_code", inner),
        (module.__spec__, "_initializing", False),
        (module, "__loader__", None), (module, "__file__", "/tmp/connection.py"),
        (module, "__spec__", None), (sock, "family", socket.AF_INET),
        (sock, "type", socket.SOCK_DGRAM), (sock, "proto", 6),
    ]:
        with patch.object(obj, attr, wrong):
            denied()
    for addr in [("::1", 1), ("::1", False), ("::1", 0.0), ("::1", 0, 0, 0),
                 ("::1",), ("::", 0), ("0.0.0.0", 0), ("127.0.0.1", 0), ("127.0.0.2", 0),
                 ("192.0.2.1", 0), ("2001:db8::1", 0), ("::2", 0), ["::1", 0], None]:
        denied(addr)
    for event in ("socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo"):
        denied(address, event)
    assert not fresh.compatibility and not fresh.expected
    before = fresh.events.copy()
    try:
        attempt()
    except OSError as exc:
        assert exc.errno == errno.EADDRNOTAVAIL
    else:
        raise AssertionError("Missing simulated failure")
    assert fresh.events == before
    denied()
    assert fresh.events == before + [(get_ident(), "network")] and not fresh.expected
    delegated.assert_not_called()
print("COMP-04 simulation passed,", len(fresh.events), "network denials retained")

validate_result = controller["validate_result"]
for mode in ("import", "smoke"):
    sample = dict(mode=mode, compatibility=fresh.compatibility_result(mode))
    validate_result(mode, sample)
    compare(sample, json.loads(json.dumps(sample)))
    for bad in ([], fresh.compatibility * 2, [dict(fresh.compatibility[0], bind_executed=True)]):
        changed = dict(mode=mode, compatibility=bad)
        reject("invalid " + mode, validate_result, mode, changed)
        reject("compatibility change", compare, sample, changed)
        with patch.object(fresh, "compatibility", bad):
            try:
                fresh.compatibility_result(mode)
            except fresh.ScenarioViolation:
                pass
            else:
                raise AssertionError("Invalid probe ledger accepted")
validate_result("isolation", dict(mode="isolation", compatibility=[]))
reject("isolation simulation", validate_result, "isolation", dict(mode="isolation", compatibility=fresh.compatibility))
print("COMP-04 process and controller evidence checks passed")
