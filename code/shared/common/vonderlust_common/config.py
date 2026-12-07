import logging
import os
import sys


def env(name, default=None):
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def env_int(name, default):
    value = env(name)
    return default if value is None else int(value)


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


def configure_logging(service):
    level = env("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        stream=sys.stdout,
        level=level,
        format=f"%(asctime)s %(levelname)s {service} %(name)s: %(message)s",
    )
    # pika is very chatty at INFO.
    logging.getLogger("pika").setLevel(logging.WARNING)


def client_ip(request):
    """Client address for rate limiting, behind TRUSTED_PROXY_HOPS proxies (default 1).

    Reads X-Forwarded-For from the right: the left-most entries are whatever the
    client sent and can be spoofed; the right-most ones were added by our proxies.
    Set TRUSTED_PROXY_HOPS=2 if a load balancer sits in front of the gateway.
    """
    hops = env_int("TRUSTED_PROXY_HOPS", 1)
    parts = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
    if hops > 0 and parts:
        return parts[-hops] if len(parts) >= hops else parts[0]
    return request.remote_addr or "unknown"
