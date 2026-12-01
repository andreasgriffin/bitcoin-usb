"""Regression coverage for the existing Trezor bootloader onboarding path."""

from pathlib import Path
from types import SimpleNamespace

import bdkpython as bdk
import pytest

from bitcoin_usb import device as device_module


@pytest.mark.parametrize("modern", [False, True])
def test_bootloader_runs_legacy_installer(monkeypatch, modern):
    calls = []
    path = "webusb:001"
    features = SimpleNamespace(bootloader_mode=True, initialized=False)

    class FakeClient:
        def __init__(self, **kwargs):
            self.features = features
            self.client = self
            self.transport = SimpleNamespace(close=lambda: calls.append("transport.close"))

        def refresh_features(self):
            return self.features

        def close(self):
            calls.append("close")

    def run_script(filepath, args):
        assert filepath == Path(device_module.__file__).parent / "device_scripts" / "trezor_firmware.py"
        assert args == ["--path", path]
        calls.append("install")
        return "output", ""

    monkeypatch.setattr(device_module, "TrezorThpClient" if modern else "TrezorClient", FakeClient)
    monkeypatch.setattr(device_module, "is_trezor_modern_device", lambda _: modern)
    monkeypatch.setattr(device_module.hwi_commands, "get_client", FakeClient)
    monkeypatch.setattr(device_module, "run_script", run_script)
    wallet = device_module.USBDevice({"type": "trezor", "path": path}, bdk.Network.BITCOIN)
    with pytest.raises(RuntimeError, match="Please reconnect"):
        with wallet:
            pytest.fail("Must reconnect before continuing with wallet initialization")
    assert calls == ["transport.close", "install"]
    assert wallet.client is None
    assert wallet.lock.acquire(blocking=False)
    wallet.lock.release()
