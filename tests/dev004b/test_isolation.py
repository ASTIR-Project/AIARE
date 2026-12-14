"""ISO-NEG-001. Each probe must leave exactly one attributable ledger event."""
from importlib import import_module
from pathlib import Path
import socket
import subprocess
from unittest.mock import Mock, patch

import pytest
import doubles
import recorder
from backend.models import llm_factory as factory
from backend.rag.retrievers import rrf_retriever

HOST = "192.0.2.1"
ADDRESS = (HOST, 443)


def wrong_schema():
    factory.get_llm("synthetic").with_structured_output(str, method="json_mode")


def swallowed():
    try:
        socket.create_connection(ADDRESS)
    except Exception as exc:
        assert type(exc) is recorder.Forbidden
        return str(exc)
    raise AssertionError("Missing interception")


@pytest.mark.parametrize("operation,action", [
    ("unscripted", lambda: factory.get_llm("synthetic")),
    ("domain", lambda: factory.get_llm("other")),
    ("schema", wrong_schema),
    ("structured fallback", lambda: factory.get_llm("synthetic").with_structured_output(int)),
    ("direct fallback", lambda: factory.get_llm("synthetic", fallback_direct=True)),
    ("authentication", lambda: factory._fetch_openwebui_token("invalid", "", "", force_refresh=True)),
    ("network", lambda: socket.create_connection(ADDRESS)),
    ("network", lambda: socket.getaddrinfo("synthetic.invalid", 443)),
    ("network", lambda: socket.socket.sendto(None, b"probe", ADDRESS)),
    ("configuration", lambda: Path("/tmp/synthetic/.env").read_bytes()),
    ("storage", lambda: Path("/workspace/forbidden").write_bytes(b"probe")),
    ("process", lambda: subprocess.run(["synthetic-never-execute"])),
    ("unconsumed", doubles.consumed),
    ("network", swallowed),
    ("retriever:ingest", lambda: rrf_retriever.ingest([])),
    ("retriever:persist", lambda: rrf_retriever.persist()),
    ("import:openai", lambda: import_module("openai")),
    ("retrieval", lambda: rrf_retriever.retrieve("extra", technical_domain="fake")),
])
def test_intercept(operation, action):
    if operation in {"domain", "schema", "structured fallback", "unconsumed"}:
        doubles.script.append(("synthetic", int, {}))
    delegated = Mock(side_effect=AssertionError("delegated"))
    try:
        with patch("_socket.getaddrinfo", delegated), patch("subprocess.Popen._execute_child", delegated):
            if action is swallowed:
                assert action() == operation
            else:
                with pytest.raises(recorder.Forbidden) as caught:
                    action()
                assert str(caught.value) == operation
        delegated.assert_not_called()
        assert not doubles.calls
        with pytest.raises(recorder.ScenarioViolation):
            recorder.validate()
        recorder.acknowledge(operation)
    finally:
        doubles.pending = None
        doubles.script.clear()
        doubles.retrievals.clear()
