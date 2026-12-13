"""Start the Max Crosslist server on this PC for use from your phone on the same Wi-Fi.

Double-click start-server.bat in the project folder; it runs this.
"""
from __future__ import annotations

import secrets
import socket
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ENV = BACKEND / ".env"
PORT = 8000


def lan_addresses() -> list[str]:
    """This PC's home-network addresses, best guess first (VPN and virtual adapters are skipped)."""
    found: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no traffic is sent; this asks which adapter would be used
        found.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()

    def rank(ip: str) -> int:
        parts = [int(x) for x in ip.split(".")]
        if parts[0] == 192 and parts[1] == 168:
            return 0
        if parts[0] == 10:
            return 1
        if parts[0] == 172 and 16 <= parts[1] <= 31:
            return 2
        return 9  # loopback, link-local, VPN ranges such as 198.18.x.x

    home = sorted({ip for ip in found if rank(ip) < 9}, key=rank)
    return home


def lan_ip() -> str:
    addresses = lan_addresses()
    return addresses[0] if addresses else "127.0.0.1"


def read_env() -> dict[str, str]:
    values = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def ensure_env() -> dict[str, str]:
    values = read_env()
    added = []
    if not values.get("APP_API_TOKEN"):
        added.append(f"APP_API_TOKEN={secrets.token_urlsafe(9)}")
    if not values.get("ENCRYPTION_KEY"):
        from cryptography.fernet import Fernet
        added.append(f"ENCRYPTION_KEY={Fernet.generate_key().decode()}")
    if "DATA_DIR" not in values:
        added.append("DATA_DIR=./data")
    if added:
        with ENV.open("a", newline="\n") as f:
            f.write(("\n" if ENV.exists() and ENV.stat().st_size else "") + "\n".join(added) + "\n")
        values = read_env()
    return values


def main() -> None:
    import os
    os.chdir(BACKEND)
    values = ensure_env()
    addresses = lan_addresses()
    address = f"http://{lan_ip()}:{PORT}"
    os.environ["PUBLIC_BASE_URL"] = address
    print("=" * 62)
    print(" Max Crosslist server is starting on this PC")
    print()
    print(" In the iPhone app, open Settings and enter:")
    print(f"   Server:     {address}")
    print(f"   App token:  {values['APP_API_TOKEN']}")
    print()
    for other in addresses[1:]:
        print(f"   (if that address doesn't connect, try http://{other}:{PORT})")
    if not addresses:
        print(" WARNING: no home-network address was found. Connect this PC to Wi-Fi and start again.")
    print(" Your phone must be on the same Wi-Fi as this PC. If it can't connect, turn off any VPN on the PC.")
    print(" If Windows asks about the firewall, choose Allow (private networks).")
    print(" Keep this window open. Close it to stop the server.")
    print("=" * 62, flush=True)
    import uvicorn
    sys.path.insert(0, str(BACKEND))
    uvicorn.run("app.main:app", host="0.0.0.0", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
