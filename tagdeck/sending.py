"""Zip finished files and send the archive over Tailscale Taildrop."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .errors import SendError


def find_tailscale() -> str:
    override = os.environ.get("TAGDECK_TAILSCALE", "").strip()
    candidates: list[str] = [override] if override else []
    found = shutil.which("tailscale")
    if found:
        candidates.append(found)
    if sys.platform == "win32":
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ):
            if base:
                candidates.append(str(Path(base) / "Tailscale" / "tailscale.exe"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SendError("Tailscale was not found. Install Tailscale and connect this PC first.")


def _run_tailscale(arguments: list[str], *, timeout: float = 30.0) -> str:
    executable = find_tailscale()
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            [executable, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creation_flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise SendError("Tailscale did not respond in time.") from exc
    except OSError as exc:
        raise SendError(f"Could not start Tailscale: {exc}") from exc
    if completed.returncode != 0:
        message = " ".join((completed.stderr or completed.stdout or "").split())
        raise SendError(message[:360] or f"Tailscale exited with code {completed.returncode}.")
    return completed.stdout


def list_taildrop_targets() -> list[dict[str, str]]:
    """Return online Taildrop-capable devices on the current tailnet."""

    output = _run_tailscale(["status", "--json"], timeout=20)
    try:
        status = json.loads(output)
    except ValueError as exc:
        raise SendError("Tailscale returned an unreadable device list.") from exc
    state = str(status.get("BackendState") or "")
    if state and state != "Running":
        raise SendError("Tailscale is not connected. Open Tailscale, connect this PC, then try again.")
    targets: list[dict[str, str]] = []
    for peer in (status.get("Peer") or {}).values():
        if not peer.get("Online") or not peer.get("TaildropTarget"):
            continue
        dns_name = str(peer.get("DNSName") or "").rstrip(".")
        host_name = str(peer.get("HostName") or "")
        name = dns_name.split(".")[0] if dns_name else host_name
        ips = peer.get("TailscaleIPs") or []
        if not name or not ips:
            continue
        targets.append(
            {
                "name": name,
                "host_name": host_name,
                "dns_name": dns_name,
                "ip": str(ips[0]),
                "os": str(peer.get("OS") or ""),
            }
        )
    targets.sort(key=lambda item: item["name"].casefold())
    return targets


def send_taildrop(zip_path: Path, target_name: str) -> dict[str, Any]:
    """Queue one verified local zip for a currently available Taildrop device."""

    if not zip_path.is_file():
        raise SendError("The zip archive no longer exists. Create it again.")
    targets = list_taildrop_targets()
    wanted = str(target_name or "").casefold()
    target = next((item for item in targets if item["name"].casefold() == wanted), None)
    if target is None:
        raise SendError("That device is not available for Taildrop right now.")
    _run_tailscale(["file", "cp", str(zip_path), f"{target['ip']}:"], timeout=180)
    return {"target": target["name"], "zip_path": str(zip_path)}
