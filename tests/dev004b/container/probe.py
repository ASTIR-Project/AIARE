"""Offline boundary checks. Only main() collects live container diagnostics."""
import ctypes as C
import errno
import hashlib
import ipaddress
import json
import os
import platform
import re
import socket
import sys
import tempfile
from pathlib import Path

FALLBACKS = set("tunl0 gre0 gretap0 erspan0 ip_vti0 ip6_vti0 sit0 ip6tnl0 ip6gre0".split())
IFF_UP, IFF_LOOPBACK = 1, 8
SENTINEL = "snapshot-sentinel.txt"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


# Linux glibc struct ifaddrs. Each IP address has its own record, including
# secondary addresses. AF_PACKET supplies a record even for unnumbered links.
class IfAddrs(C.Structure):
    pass


Pointer = C.POINTER(IfAddrs)
IfAddrs._fields_ = [
    ("next", Pointer), ("name", C.c_char_p), ("flags", C.c_uint),
    ("addr", C.c_void_p), ("mask", C.c_void_p), ("peer", C.c_void_p), ("data", C.c_void_p)
]


def collect():
    inventory = socket.if_nameindex()
    indices = dict(inventory)
    require(len(indices) == len(set(indices.values())) == len(inventory)
            and all(i > 0 for i in indices), "Ambiguous interface indices")
    links, addresses = {}, []
    libc = C.CDLL(None, use_errno=True)
    libc.getifaddrs.argtypes = [C.POINTER(Pointer)]
    libc.freeifaddrs.argtypes = [Pointer]
    libc.freeifaddrs.restype = None
    head = Pointer()
    if libc.getifaddrs(C.byref(head)) != 0:
        raise OSError(C.get_errno(), "getifaddrs failed")
    try:
        current = head
        while current:
            row = current.contents
            current = row.next
            require(row.addr and row.name, "Incomplete interface record")
            name = row.name.decode("ascii")
            family = C.c_ushort.from_address(row.addr).value
            if family == socket.AF_PACKET:
                index = C.c_int.from_address(row.addr + 4).value
                require(indices.get(index) == name and name not in links,
                        f"Inconsistent link record for {name}")
                state = (Path("/sys/class/net") / name / "operstate").read_text().strip()
                links[name] = (row.flags, state)
            else:
                require(family in (socket.AF_INET, socket.AF_INET6),
                        f"Unknown address family {family} on {name}")
                # Linux sockaddr_in.sin_addr and sockaddr_in6.sin6_addr
                offset, size = (4, 4) if family == socket.AF_INET else (8, 16)
                addresses.append((name, ipaddress.ip_address(C.string_at(row.addr + offset, size))))
    finally:
        libc.freeifaddrs(head)
    require(set(links) == set(indices.values()) and sorted(socket.if_nameindex()) == sorted(inventory),
            "Missing or changing interface inventory")
    return links, addresses


def verify_links(links, addresses):
    require("lo" in links, "Missing loopback")
    for name, (flags, state) in links.items():
        require(type(flags) is int and flags >= 0, f"Invalid flags for {name}")
        if name == "lo":
            require(flags & IFF_LOOPBACK and flags & IFF_UP and state in ("unknown", "up"),
                    f"Inactive loopback: {flags=} {state=}")
        else:
            require(name in FALLBACKS, f"Unexpected interface {name}")
            require(not flags & (IFF_UP | IFF_LOOPBACK) and state == "down",
                    f"Unsafe fallback {name}: {flags=} {state=}")
        print(f"Verified {name}: admin={'UP' if flags & IFF_UP else 'DOWN'} oper={state}")
    for name, addr in addresses:
        require(name == "lo" and addr.is_loopback, f"Unexpected address {addr} on {name}")
    for version, required in [(4, "127.0.0.1"), (6, "::1")]:
        values = [str(addr) for _, addr in addresses if addr.version == version]
        require(required in values, f"Missing loopback IPv{version} address {required}")
        print(f"Verified IPv{version} addresses on lo only:", values)


def verify_routes(v4, v6, hosts):
    lines = v4.splitlines()
    header = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT"
    require(lines and lines[0].split() == header.split(), "Missing or malformed IPv4 route header")
    for line in lines[1:]:
        require(re.fullmatch(r"lo\s+[\da-fA-F]{8}\s+[\da-fA-F]{8}\s+[\da-fA-F]{4,8}"
                             r"(?:\s+\d+){3}\s+[\da-fA-F]{8}(?:\s+\d+){3}", line.strip()),
                f"Unexpected IPv4 route: {line!r}")
    require(v6.strip(), "Missing IPv6 routing information")
    for line in v6.splitlines():
        fields = line.split()
        widths = (32, 2, 32, 2, 32, 8, 8, 8, 8)
        require(len(fields) == 10 and fields[-1] == "lo" and
                all(len(value) == width and re.fullmatch("[0-9a-fA-F]+", value)
                    for value, width in zip(fields, widths)) and
                max(int(fields[i], 16) for i in (1, 3)) <= 128,
                f"Unexpected IPv6 route: {line!r}")
    require("host.docker.internal" not in hosts.lower(), "Docker host alias present")
    localhost = False
    for line in hosts.splitlines():
        fields = line.partition("#")[0].split()
        if fields:
            require(len(fields) >= 2, "Malformed hosts entry")
            addr = ipaddress.ip_address(fields[0])
            localhost |= addr.is_loopback and "localhost" in fields[1:]
    require(localhost, "Missing localhost entry")
    print("Verified IPv4 and IPv6 routes restricted to lo and Docker host alias absent")


def verify_denial(connect, destination):
    try:
        connect((destination, 443))
    except OSError as exc:
        require(exc.errno == errno.ENETUNREACH and not isinstance(exc, TimeoutError),
                f"Unexpected TCP outcome for {destination}: {exc}")
    else:
        raise RuntimeError(f"TCP connection succeeded to {destination}")
    print(f"Verified TCP denial to {destination} port 443: ENETUNREACH")


def verify_snapshot(root, expected):
    require(SENTINEL in expected and "probe.py" in expected, "Incomplete manifest")
    inventory = {part for name in expected for part in [Path(name), *Path(name).parents]
                 if part != Path(".")}
    actual = set()
    for directory, dirs, files in root.walk(on_error=raise_walk_error):
        for name in dirs + files:
            entry = directory / name
            require(not entry.is_symlink(), f"Unexpected symlink {entry}")
            actual.add(entry.relative_to(root))
    require(actual == inventory, f"Snapshot inventory mismatch: {actual ^ inventory}")
    for name, digest in expected.items():
        target = root / name
        require(target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest,
                f"Snapshot file or hash mismatch: {name}")
    print(f"Verified snapshot inventory and SHA-256 hashes for {len(expected)} files")


def raise_walk_error(error):
    raise error


def verify_readonly(directory, target):
    require(os.statvfs(directory).f_flag & os.ST_RDONLY, f"Writable mount {directory}")
    try:
        with target.open("ab") as stream:
            stream.write(b"synthetic")
    except OSError as exc:
        require(exc.errno in (errno.EROFS, errno.EACCES), f"Unexpected write error: {exc}")
    else:
        raise RuntimeError(f"Write unexpectedly succeeded: {target}")
    print(f"Verified write denial for {target}")


def main():
    manifest, sentinel, checkout, home, environment, mode = sys.argv[1:]
    require(sys.flags.isolated and sys.flags.no_site and sys.flags.optimize == 0 and
            platform.machine() == "aarch64" and platform.python_version() == "3.13.18",
            "Wrong interpreter, platform or startup flags")
    require(os.getuid() == os.getgid() == os.geteuid() == os.getegid() == 65532,
            "Unexpected process identity")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    require(int(status["CapEff"], 16) == int(status["CapBnd"], 16) == 0 and
            int(status["NoNewPrivs"]) == 1, "Unexpected capabilities or privilege escalation")
    print("Verified process UID/GID 65532, zero effective and bounding capabilities, NoNewPrivs")
    require(dict(os.environ) == dict(item.split("=", 1) for item in json.loads(environment)),
            "Environment differs from allowlist")
    print("Verified sanitised environment")
    verify_links(*collect())
    verify_routes(Path("/proc/net/route").read_text(), Path("/proc/net/ipv6_route").read_text(),
                  Path("/etc/hosts").read_text())
    for family, destination in [(socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")]:
        with socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP) as sock:
            sock.settimeout(2)
            verify_denial(sock.connect, destination)

    root = Path("/workspace")
    expected = json.loads(manifest)
    verify_snapshot(root, expected)
    verify_readonly(Path("/"), Path("/dev004b-write"))
    verify_readonly(root, root / SENTINEL)
    verify_snapshot(root, expected)
    require(any(line.split()[1:3] == ["/tmp", "tmpfs"]
                for line in Path("/proc/mounts").read_text().splitlines()), "Missing tmpfs")
    with tempfile.TemporaryFile(dir="/tmp") as stream:
        stream.write(b"synthetic")
        stream.seek(0)
        require(stream.read() == b"synthetic", "Temporary storage readback failed")
    print("Verified temporary storage on /tmp tmpfs")
    for path in [sentinel, checkout, home, "/Users", "/var/run/docker.sock", "/workspace/host-only"]:
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        raise RuntimeError(f"Unexpected host path: {path}")
    print("Verified host path exclusions", flush=True)
    if mode != "boundary":
        require(mode in {"isolation", "import", "smoke"}, "Invalid mode")
        require(sys.flags.dont_write_bytecode and "site" not in sys.modules, "Unsafe startup")
        sys.path.insert(0, str(root))
        import bootstrap
        result = bootstrap.run(mode)
        verify_snapshot(root, expected)
        print("B02_RESULT", json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
