#!/usr/bin/env python3
"""Enable sing-box's Clash API on loopback so lattice-agent can report usage.

For a node whose sing-box has with_clash_api but not with_v2ray_api (upstream
release binaries). Run as root on the node. It adds experimental.clash_api with
a random secret to the config, checks the result with the node's own sing-box,
restarts sing-box, and puts the old config back if the API does not answer.

The restart drops the connections open on this node. Running it again on a node
that already has the API changes nothing. It prints no secret.
"""
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

CONFIG = os.environ.get("CONFIG", "/etc/sing-box/config.json")
SING_BOX = os.environ.get("SING_BOX", "/usr/local/bin/sing-box")
HOST, PORT = "127.0.0.1", int(os.environ.get("PORT", "9090"))


def answers(secret):
    req = urllib.request.Request(f"http://{HOST}:{PORT}/connections", headers={"Authorization": f"Bearer {secret}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=2) as resp:
            return "uploadTotal" in json.load(resp)
    except (OSError, ValueError):
        return False


def restart():
    return subprocess.run(["systemctl", "restart", "sing-box"]).returncode == 0


def main():
    with open(CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    experimental = config.setdefault("experimental", {})
    if "clash_api" in experimental:
        print("clash_api is already configured; nothing changed")
        return 0
    with socket.socket() as s:
        if s.connect_ex((HOST, PORT)) == 0:
            print(f"{HOST}:{PORT} is in use by another process; nothing changed")
            return 1
    secret = secrets.token_hex(24)
    experimental["clash_api"] = {"external_controller": f"{HOST}:{PORT}", "secret": secret}

    old = os.stat(CONFIG)
    new = f"{CONFIG}.new"
    backup = f"{CONFIG}.bak.clash-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")
    try:
        if subprocess.run([SING_BOX, "check", "-c", new]).returncode != 0:
            print("sing-box refuses the new config; nothing changed")
            return 1
        os.chown(new, old.st_uid, old.st_gid)
        os.chmod(new, old.st_mode & 0o777)
        shutil.copy2(CONFIG, backup)
        os.chown(backup, old.st_uid, old.st_gid)
        os.replace(new, CONFIG)
    finally:
        if os.path.exists(new):
            os.unlink(new)

    if restart():
        for _ in range(20):
            if answers(secret):
                print(f"clash_api answers on {HOST}:{PORT}; previous config in {backup}")
                return 0
            time.sleep(0.5)
    shutil.copy2(backup, CONFIG)
    ok = restart()
    print(f"the API did not answer; old config restored, sing-box restart {'ok' if ok else 'FAILED'}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
