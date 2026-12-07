#!/usr/bin/env python3
"""Replace a node's stock sing-box with a LatticeNet/sing-box-core build and
turn on the stats API, with one restart and an automatic way back.

For a node whose sing-box is a plain binary and one config.json, not managed by
the sb script (on those, swap the core and run `sb stats on`). Run as root:

    VERSION=1.14.7-lattice.alpha.3 SHA256=<digest of the .bin asset> \\
        python3 swap-singbox-core.py

The digest is the trust anchor, not the download. Nothing on the node changes
until the new core has passed the digest, reported its version and stats tag,
and accepted both the current config and the one with experimental.v2ray_api.
After the restart every port sing-box held before must be held again and the
process must stay up; otherwise the old core and config are put back.

The restart drops the connections open on this node. The old core stays as
<core>.prev-<old version> and the old config as <config>.bak.stats-<time>.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

VERSION = os.environ["VERSION"]
SHA256 = os.environ["SHA256"].lower()
URL = os.environ.get("URL") or (
    f"https://github.com/LatticeNet/sing-box-core/releases/download/v{VERSION}/sing-box-{VERSION}-linux-amd64.bin"
)
CORE = os.environ.get("CORE", "/usr/local/bin/sing-box")
CONFIG = os.environ.get("CONFIG", "/etc/sing-box/config.json")
LISTEN = "127.0.0.1:8080"
NEW_CORE, NEW_CONFIG = f"{CORE}.new", f"{CONFIG}.new"


class Refused(Exception):
    """Raised before anything on the node has changed."""


def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def version_of(core):
    out = run(core, "version").stdout
    found = re.search(r"^sing-box version (\S+)", out, re.M)
    return (found.group(1) if found else ""), "with_v2ray_api" in out


def main_pid():
    return int(run("systemctl", "show", "sing-box", "-p", "MainPID", "--value").stdout.strip() or 0)


def held_ports(pid):
    """The (protocol, address:port) pairs the process listens on."""
    out = run("ss", "-H", "-lntup").stdout
    return {(f[0], f[4]) for f in (line.split() for line in out.splitlines()) if f"pid={pid}," in f[-1]}


def stats_block(config):
    inbounds, outbounds = config.get("inbounds") or [], config.get("outbounds") or []
    users = {u.get("name") or u.get("username") for i in inbounds for u in i.get("users") or []}
    return {
        "listen": LISTEN,
        "stats": {
            "enabled": True,
            "inbounds": [i["tag"] for i in inbounds if i.get("tag")],
            "outbounds": [o["tag"] for o in outbounds if o.get("tag")],
            "users": sorted(u for u in users if u),
        },
    }


def check(core, config):
    res = run(core, "check", "-c", config)
    if res.returncode != 0:
        raise Refused(f"the new core refuses {config}: {res.stdout.strip()[-300:]}")


def prepare():
    """Download and prove the new core and config next to the old ones."""
    if os.uname().machine != "x86_64":
        raise Refused(f"built for x86_64, this node is {os.uname().machine}")
    if shutil.disk_usage(os.path.dirname(CORE)).free < 200 << 20:
        raise Refused("less than 200 MB free for the new core")
    if run("ss", "-H", "-lnt", f"sport = :{LISTEN.rsplit(':', 1)[1]}").stdout.strip():
        raise Refused(f"the stats port {LISTEN} is already in use")
    got = run("curl", "-fsSL", "--retry", "3", "--connect-timeout", "15", "-m", "400", "-o", NEW_CORE, URL)
    if got.returncode != 0:
        raise Refused(f"download failed: {got.stdout.strip()[-200:]}")
    digest = run("sha256sum", NEW_CORE).stdout.split()[0]
    if digest != SHA256:
        raise Refused(f"digest is {digest}, want {SHA256}")
    os.chmod(NEW_CORE, 0o755)
    if version_of(NEW_CORE) != (VERSION, True):
        raise Refused(f"the new core reports {version_of(NEW_CORE)}")
    check(NEW_CORE, CONFIG)

    with open(CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    if "v2ray_api" in config.get("experimental", {}):
        raise Refused("experimental.v2ray_api is already configured")
    config.setdefault("experimental", {})["v2ray_api"] = stats_block(config)
    old = os.stat(CONFIG)
    fd = os.open(NEW_CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.chown(NEW_CONFIG, old.st_uid, old.st_gid)
    os.chmod(NEW_CONFIG, old.st_mode & 0o777)
    check(NEW_CORE, NEW_CONFIG)


def restart_and_verify(want):
    """Restart once; return "" when healthy, else what is wrong."""
    res = run("systemctl", "restart", "sing-box")
    if res.returncode != 0:
        return f"restart failed: {res.stdout.strip()[-200:]}"
    missing = want
    for _ in range(40):
        pid = main_pid()
        missing = want - held_ports(pid) if pid else want
        if pid and not missing:
            break
        time.sleep(0.5)
    if missing:
        return f"not listening again: {sorted(missing)}"
    time.sleep(8)
    if main_pid() != pid or want - held_ports(pid):
        return "sing-box did not stay up"
    return ""


def main():
    old_version, old_stats = version_of(CORE)
    if old_version == VERSION:
        print(f"already on {VERSION}; nothing changed")
        return 0
    before = held_ports(main_pid())
    if not before:
        print("sing-box holds no port now; fix that first. Nothing changed")
        return 1
    try:
        prepare()
    except Refused as why:
        print(f"nothing changed: {why}")
        return 1

    prev_core = f"{CORE}.prev-{old_version}"
    prev_config = f"{CONFIG}.bak.stats-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    if os.path.exists(prev_core):
        os.unlink(prev_core)
    os.link(CORE, prev_core)  # same inode, so the way back needs no disk space
    shutil.copy2(CONFIG, prev_config)
    os.replace(NEW_CORE, CORE)
    os.replace(NEW_CONFIG, CONFIG)

    wrong = restart_and_verify(before | {("tcp", LISTEN)})
    if not wrong:
        print(f"{old_version} -> {VERSION}, stats API on {LISTEN}, {len(before)} port(s) back")
        print(f"old core {prev_core}, old config {prev_config}")
        return 0
    os.link(prev_core, NEW_CORE)
    os.replace(NEW_CORE, CORE)
    shutil.copy2(prev_config, CONFIG)
    still = restart_and_verify(before)
    print(f"ROLLED BACK to {old_version}: {wrong}. " + (f"AND THE OLD CORE IS NOT HEALTHY: {still}" if still else "The old core is serving"))
    return 1


def cleanup():
    for path in (NEW_CORE, NEW_CONFIG):
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        cleanup()
