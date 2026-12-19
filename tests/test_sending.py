from __future__ import annotations

import json

import pytest

from tagdeck import sending
from tagdeck.errors import SendError


def test_taildrop_targets_only_include_online_capable_peers(monkeypatch):
    payload = {
        "BackendState": "Running",
        "Peer": {
            "one": {
                "HostName": "iphone-11",
                "DNSName": "iphone-11.tailnet.ts.net.",
                "OS": "iOS",
                "TailscaleIPs": ["100.68.109.36"],
                "Online": True,
                "TaildropTarget": 1,
            },
            "two": {
                "HostName": "offline-pc",
                "DNSName": "offline-pc.tailnet.ts.net.",
                "OS": "windows",
                "TailscaleIPs": ["100.64.0.9"],
                "Online": False,
                "TaildropTarget": 1,
            },
            "three": {
                "HostName": "no-sharing",
                "DNSName": "no-sharing.tailnet.ts.net.",
                "OS": "android",
                "TailscaleIPs": ["100.64.0.10"],
                "Online": True,
                "TaildropTarget": 0,
            },
        },
    }
    calls = []
    monkeypatch.setattr(sending, "_run_tailscale", lambda args, **kwargs: calls.append(args) or json.dumps(payload))

    targets = sending.list_taildrop_targets()

    assert calls == [["status", "--json"]]
    assert targets == [
        {
            "name": "iphone-11",
            "host_name": "iphone-11",
            "dns_name": "iphone-11.tailnet.ts.net",
            "ip": "100.68.109.36",
            "os": "iOS",
        }
    ]


def test_send_taildrop_requires_a_current_target_and_uses_its_ip(monkeypatch, tmp_path):
    archive = tmp_path / "send.zip"
    archive.write_bytes(b"zip")
    calls = []
    target = {"name": "iphone-11", "ip": "100.68.109.36"}
    monkeypatch.setattr(sending, "list_taildrop_targets", lambda: [target])
    monkeypatch.setattr(sending, "_run_tailscale", lambda args, **kwargs: calls.append(args) or "")

    result = sending.send_taildrop(archive, "iPhone-11")

    assert result == {"target": "iphone-11", "zip_path": str(archive)}
    assert calls == [["file", "cp", str(archive), "100.68.109.36:"]]
    with pytest.raises(SendError, match="not available"):
        sending.send_taildrop(archive, "some-other-device")
