"""Defence in depth inside the verified read-only container."""
import errno
import hashlib
from importlib import _bootstrap
from importlib.machinery import SourceFileLoader
from pathlib import Path
import recorder
import os
import socket
import sys
import subprocess
from recorder import deny

BLOCKED = ("backend.main", "cli", "backend.cli", "backend.rag.ingestion",
           "dotenv", "openai", "langchain_openai", "langchain_google_genai", "anthropic", "ollama",
           "chromadb", "sentence_transformers", "huggingface_hub", "transformers",
           "keyring", "sitecustomize", "usercustomize")
SUBSTITUTES = ("backend.rag.retrievers", "backend.models.llm_factory")
allow_workflow = False


def matches(name, roots):
    return any(name == prefix or name.startswith(prefix + ".") for prefix in roots)


class Fence:
    def find_spec(self, fullname, path=None, target=None):
        if matches(fullname, BLOCKED + SUBSTITUTES):
            deny("import:" + fullname)
        if not allow_workflow and matches(fullname, ("backend.agents", "backend.models.schemas",
                                                     "backend.prompts")):
            deny("early import")


def temporary(path):
    if not isinstance(path, (str, bytes)):
        return False
    return os.path.realpath(os.fsdecode(path)).startswith("/tmp/")


CONNECTION = "urllib3.util.connection"
SOURCE = Path("/usr/local/lib/python3.13/site-packages/urllib3/util/connection.py")
_reference = None


def prepare_probe():
    global _reference
    if _reference is not None or any(matches(n, ("urllib3",)) for n in sys.modules):
        deny("prior import")
    source = SOURCE.read_bytes()
    if SOURCE.resolve() != SOURCE or hashlib.sha256(source).hexdigest() != recorder.probe_record()["source_sha256"]:
        deny("urllib3 source mismatch")
    # Compile only. Compare against the actual executing module, including nested code.
    _reference = compile(source, str(SOURCE), "exec", dont_inherit=True)


def verified_probe(args, caller):
    if _reference is None or type(args) is not tuple or len(args) != 2:
        return False
    sock, address = args
    if not (type(sock) is socket.socket and sock.family == socket.AF_INET6
            and sock.type == socket.SOCK_STREAM and sock.proto == 0
            and type(address) is tuple and len(address) == 2
            and type(address[0]) is str and address[0] == "::1"
            and type(address[1]) is int and address[1] == 0):
        return False
    module = sys.modules.get(CONNECTION)
    parent = caller.f_back
    if module is None or parent is None:
        return False
    namespace = vars(module)
    spec = namespace["__spec__"]
    loader = spec.loader
    code = caller.f_code
    return (namespace["__name__"] == spec.name == CONNECTION
            and spec._initializing is True
            and parent.f_back.f_code is _bootstrap._call_with_frames_removed.__code__
            and parent.f_back.f_back.f_code is SourceFileLoader.exec_module.__code__
            and type(loader) is SourceFileLoader and loader.name == CONNECTION
            and namespace["__loader__"] is loader
            and namespace["__file__"] == spec.origin == loader.path == str(SOURCE)
            and caller.f_globals is parent.f_globals is namespace
            and parent.f_code.co_filename == code.co_filename == str(SOURCE)
            and parent.f_code == _reference
            and code.co_name == "_has_ipv6" and namespace["_has_ipv6"].__code__ is code
            and any(item is code for item in parent.f_code.co_consts))


def audit(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (str, bytes)):
            name = os.path.basename(os.fsdecode(path))
            if name == ".env" or name.startswith(".env.") or name in {".netrc", "_netrc"}:
                deny("configuration", "audit:" + event)
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                if not temporary(path) and os.fsdecode(path) != "/dev/null":
                    deny("storage", "audit:" + event)
    elif event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.chown",
                   "os.truncate", "os.utime", "os.rename"}:
        if not all(temporary(p) for p in args[:2 if event == "os.rename" else 1]):
            deny("storage", "audit:" + event)
    elif event == "os.chdir" and args[0] != "/workspace":
        deny("storage", "audit:" + event)
    elif event in {"os.link", "os.symlink", "sqlite3.connect"}:
        deny("storage", "audit:" + event)
    elif event in {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
                   "os.fork", "os.forkpty"}:
        deny("process", "audit:" + event)
    elif event in {"socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg",
                   "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
                   "socket.getnameinfo"}:
        if event == "socket.bind" and recorder.phase == "workflow import":
            try:
                verified = verified_probe(args, sys._getframe(1))
            except Exception:
                verified = False
            if verified and recorder.reserve_probe():
                # CPython dispatches this audit event before the OS bind.
                raise OSError(errno.EADDRNOTAVAIL, "IPv6 loopback unavailable")
        address = args[-1] if args and event != "socket.getaddrinfo" else None
        if event in ("socket.getaddrinfo", "socket.getnameinfo") and args:
            address = args[0]
        deny("network", "audit:" + event, destination(address))


def destination(address):
    # Never stringify arguments or resolve names. Only report known local literals.
    if type(address) is tuple and address:
        address = address[0]
    if type(address) is str:
        if address in ("::1", "127.0.0.1", "localhost"):
            return "loopback"
        if address in ("::", "0.0.0.0", ""):
            return "wildcard"
    return "undisclosed"


def reject(operation, target):
    def blocked(*args, **kwargs):
        address = None
        if target in ("socket.socket.connect", "socket.socket.connect_ex") and len(args) > 1:
            address = args[1]
        elif target == "socket.socket.sendto" and len(args) >= 3:
            address = args[-1]
        elif target.startswith("socket.") and not target.startswith("socket.socket.") and args:
            address = args[0]
        deny(operation, target, destination(address))
    return blocked


def install():
    if any(matches(name, BLOCKED + ("urllib3", "backend", "pytest", "langgraph", "langchain_core",
                                     "pydantic")) for name in sys.modules):
        deny("prior import")
    sys.meta_path.insert(0, Fence())
    sys.addaudithook(audit)
    for name in ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg", "sendfile"):
        setattr(socket.socket, name, reject("network", "socket.socket." + name))
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr",
                 "getnameinfo", "create_connection"):
        setattr(socket, name, reject("network", "socket." + name))
    subprocess.Popen.__init__ = reject("process", "subprocess.Popen.__init__")
