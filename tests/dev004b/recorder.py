"""One ledger per process, shared by worker threads and pytest."""
import sys
from threading import RLock, get_ident


class Forbidden(RuntimeError):
    pass


class ScenarioViolation(AssertionError):
    pass


events = []
expected = []
_lock = RLock()
phase = "bootstrap"
diagnostics = []


def label(value):
    if type(value) is str and len(value) <= 96 and all(
            c.isascii() and (c.isalnum() or c in "._<>-") for c in value):
        return value
    return "?"


def describe(frame):
    # No traceback formatting, source reads, frame locals or argument repr.
    stack = []
    while frame is not None and len(stack) < 16:
        code = frame.f_code
        module = label(frame.f_globals.get("__name__"))
        filename = label(code.co_filename.rsplit("/", 1)[-1])
        stack.append((module, label(code.co_name), filename, frame.f_lineno))
        frame = frame.f_back
    return stack


def deny(operation, target=None, destination=None):
    thread = get_ident()
    with _lock:
        events.append((thread, operation))
        index = len(diagnostics)
        diagnostics.append(dict(thread=thread, phase=phase, unavailable=True))
    try:
        stack = describe(sys._getframe(1))
        caller = next((row for row in stack if row[0] not in ("guards", "doubles")), None)
        detail = dict(thread=thread, operation=operation.split(":")[0], phase=phase,
                      target=target or stack[0][:2], destination=destination,
                      caller=caller, stack=stack)
    except Exception:
        detail = dict(thread=thread, phase=phase, unavailable=True)
    diagnostics[index] = detail
    # Isolation probes deliberately validate before acknowledgement.
    if phase != "isolation":
        try:
            print("Denied operation", detail, file=sys.stderr, flush=True)
        except Exception:
            pass  # Validation still reports the retained record.
    raise Forbidden(operation)


def validate():
    if events != expected:
        # Dynamic import and attribute names stay in the authoritative ledger.
        pending = diagnostics[len(expected):]
        raise ScenarioViolation(f"Unexpected operations: {pending}")


def acknowledge(operation):
    # Only called after a negative test has demonstrated independent detection.
    assert events[len(expected):] == [(get_ident(), operation)]
    expected.append((get_ident(), operation))
    validate()


compatibility = []


def probe_record():
    return dict(identifier="COMP-04-IPV6-PROBE", phase="workflow import",
                operation="audit:socket.bind", caller="urllib3.util.connection._has_ipv6",
                source_sha256="2633bbdb69731e5ccb5cf4e4afd65605d86c7979cc5633126f50c92d5ad74a74",
                destination="loopback", family="AF_INET6", address=["::1", 0],
                outcome="OSError.EADDRNOTAVAIL", bind_executed=False)


def reserve_probe():
    with _lock:
        if phase != "workflow import" or compatibility:
            return False
        compatibility.append(probe_record())
        return True


def compatibility_result(mode):
    with _lock:
        required = [probe_record()] if mode in ("import", "smoke") else []
        if compatibility != required or (required and (
                compatibility[0]["bind_executed"] is not False or
                type(compatibility[0]["address"][1]) is not int)):
            raise ScenarioViolation("Invalid IPv6 probe evidence")
        return required
