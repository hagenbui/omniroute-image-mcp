"""Check the hosted connector's SSH peer before sourcing its private settings."""
import ipaddress
import json
import os
import subprocess
import sys


def allowed(connection):
    try:
        peer, _, local, _ = connection.split()
        peer = str(ipaddress.ip_address(peer))
        local = str(ipaddress.ip_address(local))
        addresses = subprocess.check_output(
            ["tailscale", "ip"], text=True, timeout=4).split()
        if local not in addresses:
            return False
        routes = json.loads(subprocess.check_output(
            ["ip", "-j", "route", "get", peer, "from", local], timeout=4))
        if not routes or routes[0].get("dev") != "tailscale0":
            return False
        return subprocess.run(["tailscale", "whois", peer], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=4).returncode == 0
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


if __name__ == "__main__" and not allowed(os.environ.get("SSH_CONNECTION", "")):
    sys.exit("The image connector requires an SSH connection over Tailscale.")
