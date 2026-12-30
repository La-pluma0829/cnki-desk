import hmac
import ipaddress
import os
import re
import sys

LOCAL = ("127.0.0.1", "localhost", "::1")


def api_token():
    return os.getenv("CNKI_DESK_API_TOKEN", "").strip()


def check_bind(host):
    if host.lower() not in LOCAL and not api_token():
        raise RuntimeError("Remote listening requires a non-empty CNKI_DESK_API_TOKEN")


def check_startup():
    # Also cover direct Uvicorn CLI use, including --host=value and its env default.
    for name in ("CNKI_DESK_HOST", "UVICORN_HOST"):
        check_bind(os.getenv(name, LOCAL[0]))
    for i, arg in enumerate(sys.argv):
        if arg == "--host":
            check_bind(sys.argv[i + 1] if i + 1 < len(sys.argv) else "")
        elif arg.startswith("--host="):
            check_bind(arg.partition("=")[2])


def authorized(headers, token):
    values = headers.getlist("authorization")
    if len(values) != 1:
        return False
    scheme, _, value = values[0].partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        value.encode("latin1"), token.encode("utf8")
    )


def hostname(name):
    if ":" in name:
        if "%" in name:
            raise ValueError("Scoped addresses are unsupported")
        return str(ipaddress.IPv6Address(name))
    if len(name) > 253 or not all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
        for part in name.split(".")
    ):
        raise ValueError("Invalid hostname")
    return name.lower()


def allowed_hosts():
    hosts = set(LOCAL)
    for entry in os.getenv("CNKI_DESK_ALLOWED_HOSTS", "").split(","):
        name = entry.strip()
        if name and name != "*":
            if name.startswith("[") and name.endswith("]") and ":" in name:
                name = name[1:-1]
            hosts.add(hostname(name))
    return hosts


def valid_host(headers, allowed):
    values = headers.getlist("host")
    if len(values) != 1:
        return False
    match = re.fullmatch(r"(?:\[([a-fA-F0-9.:]+)\]|([^:\[\]]+))(?::([0-9]{1,5}))?", values[0])
    if not match:
        return False
    ipv6, name, port = match.groups()
    if port and not 1 <= int(port) <= 65535:
        return False
    try:
        return (str(ipaddress.IPv6Address(ipv6)) if ipv6 else hostname(name)) in allowed
    except ValueError:
        return False
