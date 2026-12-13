"""Regression coverage for the existing Trezor bootloader onboarding path."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import bdkpython as bdk
import pytest
from bitcoin_safe_lib.proxy_info import ProxyInfo

from bitcoin_usb import device as device_module


@pytest.mark.parametrize("modern", [False, True])
def test_bootloader_runs_legacy_installer(modern: bool) -> None:
    proxy = ProxyInfo("localhost", 9050)
    calls: list[str] = []
    path = "webusb:001"
    features = SimpleNamespace(bootloader_mode=True, initialized=False)

    class LegacyTransport:
        def end_session(self) -> None:
            calls.append("transport.end_session")

    class ModernTransport:
        def close(self) -> None:
            calls.append("transport.close")

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.features = features
            self.client = self
            self.transport = ModernTransport() if modern else LegacyTransport()

        def refresh_features(self) -> None:
            pass

        def close(self) -> None:
            if isinstance(self.transport, ModernTransport):
                self.transport.close()
            else:
                self.transport.end_session()

    def run_script(filepath: Path, args: list[str], proxy_info: ProxyInfo) -> tuple[str, str]:
        assert proxy_info is proxy
        assert filepath == Path(device_module.__file__).parent / "device_scripts" / "trezor_firmware.py"
        assert args == ["--path", path]
        calls.append("install")
        return "output", ""

    client_name = "TrezorThpClient" if modern else "TrezorClient"
    with (
        patch.object(device_module, client_name, FakeClient),
        patch.object(device_module, "is_trezor_modern_device", return_value=modern),
        patch.object(device_module.hwi_commands, "get_client", FakeClient),
        patch.object(device_module, "run_script", run_script),
    ):
        wallet = device_module.USBDevice(
            {"type": "trezor", "path": path}, bdk.Network.BITCOIN, proxy_info=proxy
        )
        with pytest.raises(RuntimeError, match="Please reconnect"):
            with wallet:
                pytest.fail("Must reconnect before continuing with wallet initialization")
    assert calls == ["transport.close" if modern else "transport.end_session", "install"]
    assert wallet.client is None
    assert wallet.lock.acquire(blocking=False)
    wallet.lock.release()


def test_installer_uses_proxy_even_with_inherited_bypass(tmp_path: Path) -> None:
    import os

    from bitcoin_usb.util import run_script

    probe = tmp_path / "probe.py"
    probe.write_text(
        "from requests.utils import get_environ_proxies\n"
        "print(get_environ_proxies('https://data.trezor.io/firmware/')['https'])\n"
    )
    proxy = ProxyInfo("localhost", 9050, username="user", password="a/b")
    inherited = {"no_proxy": "*", "NO_PROXY": "*", "https_proxy": "http://other:1234"}
    with patch.dict(os.environ, inherited):
        output, error = run_script(probe, [], proxy)
        assert output.strip() == proxy.get_url()
        assert not error
        assert all(os.environ[key] == value for key, value in inherited.items())
