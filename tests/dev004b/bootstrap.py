"""Entry from probe.main only. No site processing or interpreter restart."""
import sys
from pathlib import Path


def run(mode):
    assert sys.platform == "linux" and sys.flags.no_site and sys.flags.isolated
    assert Path.cwd() == Path("/workspace") and not sys.flags.optimize
    import guards
    guards.install()
    import recorder
    import doubles
    # The retrieval directory is deliberately absent even in the full snapshot.
    from types import ModuleType
    if mode == "isolation":
        for name in ("backend", "backend.models"):
            package = sys.modules[name] = ModuleType(name)
            package.__path__ = []
        sys.modules["backend"].models = sys.modules["backend.models"]
    else:
        import backend.models
    rag = sys.modules["backend.rag"] = ModuleType("backend.rag")
    rag.__path__ = []
    sys.modules["backend"].rag = rag
    doubles.install()
    packages = Path("/usr/local/lib/python3.13/site-packages")
    assert packages.is_dir() and str(packages) not in sys.path
    print("Ignored .pth files", sorted(p.name for p in packages.glob("*.pth")))
    sys.path.append(str(packages))
    from importlib.metadata import version
    versions = {name: version(name) for name in ("pytest", "pydantic", "langgraph", "langchain-core")}
    print("Runtime", sys.version, versions)
    assert list(versions.values()) == ["9.2.0", "2.14.4", "1.3.2", "1.9.4"]
    recorder.phase = "pytest import"
    import pytest

    def suite(file, count):
        passed = []

        class Gate:
            def pytest_runtest_logreport(self, report):
                if report.skipped or hasattr(report, "wasxfail"):
                    recorder.deny("skipped test")
                if report.when == "call" and report.passed:
                    passed.append(report.nodeid)

        status = pytest.main(["-v", "-p", "no:cacheprovider", "--assert=plain",
                              "--import-mode=importlib", "--capture=no", "-x", file], plugins=[Gate()])
        recorder.validate()
        assert status == 0 and len(set(passed)) == len(passed) == count
        return passed

    recorder.phase = "isolation"
    result = dict(mode=mode, isolation=suite("test_isolation.py", 18))
    assert len(recorder.expected) == 18
    assert "backend.agents.workflows" not in sys.modules
    doubles.consumed()
    if mode != "isolation":
        recorder.phase = "runner import"
        guards.allow_workflow = True
        import workflow_runner
        assert version("urllib3") == "2.8.0"
        guards.prepare_probe()
        result["imports"] = workflow_runner.verify_import()
        recorder.validate()
        recorder.compatibility_result(mode)
        assert sys.modules[guards.CONNECTION].HAS_IPV6 is False
        print("Guarded production import verified", flush=True)
        if mode == "smoke":
            recorder.phase = "smoke"
            result["smoke"] = suite("test_workflow_smoke.py", 1)
            assert workflow_runner.observation
            result["observation"] = workflow_runner.observation
    doubles.consumed()
    recorder.validate()
    result["compatibility"] = recorder.compatibility_result(mode)
    result["expected_probes"] = [operation for _, operation in recorder.expected]
    result["unexpected"] = len(recorder.events) - len(recorder.expected)
    return result
