"""Safety checks before and after BitBox02 firmware installation."""

import struct
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from bitcoin_usb.firmware import bitbox02


def progress(message: str, percent: int | None) -> None:
    pass


@pytest.mark.parametrize(
    "current,target,boot,allowed",
    [
        (35, 58, "1.2.3", False),
        (36, 58, "1.2.3", False),
        (37, 58, "1.2.3", False),
        (50, 58, "1.2.1", False),
        (50, 58, "1.2.2", False),
        (55, 58, "1.2.3", False),
        (56, 58, "1.2.2", False),
        (56, 58, "1.2.3", True),
        (57, 58, "1.2.3", True),
        (57, 59, "1.2.3", True),
        (37, 50, "1.0.0", True),
        (50, 56, "1.2.2", True),
    ],
)
def test_intermediate_upgrade_boundaries(current: int, target: int, boot: str, allowed: bool) -> None:
    if allowed:
        bitbox02._check_intermediate_upgrades(current, target, boot)
    else:
        with pytest.raises(RuntimeError, match="BitBoxApp"):
            bitbox02._check_intermediate_upgrades(current, target, boot)


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_libusb_paths_preserve_physical_port(platform: str) -> None:
    with patch.object(sys, "platform", platform):
        assert bitbox02._usb_port(b"1-2.3:1.0") == "1-2.3"
        assert bitbox02._usb_port(b"1-2.3:2.1") == "1-2.3"
        assert bitbox02._usb_port(b"1-2.4:1.0") != "1-2.3"
        for path in (b"1-0:1.0", b"1-2", b"1-2:foo", b"\xff"):
            with pytest.raises(RuntimeError, match="BitBoxApp"):
                bitbox02._usb_port(path)


def test_linux_hidraw_resolves_physical_port(tmp_path: Path) -> None:
    usb = tmp_path / "devices" / "pci" / "usb1" / "1-2.3"
    node = usb / "1-2.3:1.0" / "hid" / "hidraw" / "hidraw9"
    node.mkdir(parents=True)
    (usb / "idVendor").write_text("03eb\n")
    (usb / "idProduct").write_text("2403\n")
    interface = tmp_path / "class" / "hidraw" / "hidraw9"
    interface.mkdir(parents=True)
    (interface / "device").symlink_to(node)
    with patch.object(bitbox02, "SYSFS_ROOT", tmp_path):
        assert bitbox02._usb_port(b"/dev/hidraw9") == "1-2.3"
        (usb / "idVendor").write_text("ffff\n")
        with pytest.raises(RuntimeError, match="BitBoxApp"):
            bitbox02._usb_port(b"/dev/hidraw9")
        with pytest.raises(RuntimeError, match="BitBoxApp"):
            bitbox02._usb_port(b"/dev/hidraw10")


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_unrecognized_native_paths_fail_closed(platform: str) -> None:
    with patch.object(sys, "platform", platform):
        with pytest.raises(RuntimeError, match="BitBoxApp"):
            bitbox02._usb_port(b"unrecognized-native-hid-path")


@pytest.fixture
def upgrade() -> Any:
    info = {"path": b"1-2:1.0", "serial_number": "firmware", "product_string": bitbox02.devices.BITBOX02BTC}
    boot_info = {
        "path": b"1-2:1.1",
        "serial_number": "bootloader",
        "product_string": bitbox02.devices.BB02BTC_BOOTLOADER,
    }
    updated = {
        "path": b"1-2:1.0",
        "serial_number": "new firmware",
        "product_string": bitbox02.devices.BITBOX02BTC,
    }
    sigdata = bytearray(bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN + 4)
    struct.pack_into("<I", sigdata, 0, 1)
    struct.pack_into("<I", sigdata, bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN, 58)
    client = MagicMock()
    client.init.return_value.reboot.return_value = True
    boot = MagicMock()
    boot.expected_magic = bitbox02.bl.SIGDATA_MAGIC_BITBOX02_BTCONLY
    boot.version = "1.2.3"
    boot.versions.return_value = (57, 1)
    with ExitStack() as stack:
        stack.enter_context(patch.object(bitbox02, "_normal_device", return_value=info))
        stack.enter_context(patch.object(bitbox02, "_version", side_effect=["9.28.0", "9.29.0"]))
        stack.enter_context(patch.object(bitbox02, "download", side_effect=[b"[]", b"image"]))
        stack.enter_context(
            patch.object(bitbox02, "_select_release", return_value=("9.29.0", "url", "a" * 64))
        )
        stack.enter_context(patch.object(bitbox02, "verify_sha256"))
        stack.enter_context(
            patch.object(
                bitbox02.bl,
                "parse_signed_firmware",
                return_value=(boot.expected_magic, bytes(sigdata), b"payload"),
            )
        )
        stack.enter_context(patch.object(bitbox02, "Bitbox02Client", return_value=client))
        stack.enter_context(
            patch.object(
                bitbox02.devices,
                "get_any_bitbox02s",
                side_effect=lambda: [updated] if boot.reboot.called else [],
            )
        )
        stack.enter_context(
            patch.object(
                bitbox02.devices,
                "get_any_bitbox02_bootloaders",
                side_effect=lambda: [] if boot.reboot.called else [boot_info],
            )
        )
        hid = stack.enter_context(patch.object(bitbox02.hid, "device"))
        transport = stack.enter_context(patch.object(bitbox02.u2fhid, "U2FHid"))
        stack.enter_context(patch.object(bitbox02.bl, "Bootloader", return_value=boot))
        yield SimpleNamespace(
            info=info,
            boot_info=boot_info,
            updated=updated,
            client=client,
            boot=boot,
            hid=hid,
            transport=transport,
        )


def test_same_port_allows_verified_update(upgrade: Any) -> None:
    bitbox02.prepare("1-2:1.0", progress).install(progress)
    upgrade.boot.flash_signed_firmware.assert_called_once()
    upgrade.boot.reboot.assert_called_once()


def test_changed_bootloader_port_never_flashes(upgrade: Any) -> None:
    upgrade.boot_info["path"] = b"1-3:1.1"
    plan = bitbox02.prepare("1-2:1.0", progress)
    with pytest.raises(RuntimeError, match="different USB port"):
        plan.install(progress)
    upgrade.hid.assert_not_called()
    upgrade.boot.flash_signed_firmware.assert_not_called()


@pytest.mark.parametrize(
    "current,boot_version",
    [(35, "1.0.0"), (36, "1.0.0"), (49, "1.2.2"), (50, "1.2.1"), (55, "1.2.3"), (56, "1.2.2")],
)
def test_failed_intermediate_check_never_flashes_and_closes_transport(
    upgrade: Any, current: int, boot_version: str
) -> None:
    upgrade.boot.versions.return_value = (current, 1)
    upgrade.boot.version = boot_version
    plan = bitbox02.prepare("1-2:1.0", progress)
    with pytest.raises(RuntimeError, match="intermediate.*BitBoxApp"):
        plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()
    upgrade.transport.return_value.close.assert_called_once()


def test_lost_port_continuity_before_reboot_is_rejected(upgrade: Any) -> None:
    with patch.object(bitbox02, "_usb_port", side_effect=["1-2", "1-3"]):
        plan = bitbox02.prepare("1-2:1.0", progress)
        with pytest.raises(RuntimeError, match="port changed"):
            plan.install(progress)
    upgrade.client.init.assert_not_called()
    upgrade.boot.flash_signed_firmware.assert_not_called()


def test_changed_verification_port_is_not_accepted(upgrade: Any) -> None:
    upgrade.updated["path"] = b"1-3:1.0"
    plan = bitbox02.prepare("1-2:1.0", progress)
    with pytest.raises(RuntimeError, match="different USB port"):
        plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_called_once()


def test_newer_release_can_be_installed_after_known_intermediates(upgrade: Any) -> None:
    sigdata = bytearray(bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN + 4)
    struct.pack_into("<I", sigdata, 0, 1)
    struct.pack_into("<I", sigdata, bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN, 59)
    with (
        patch.object(bitbox02, "_select_release", return_value=("9.30.0", "url", "a" * 64)),
        patch.object(bitbox02, "_version", side_effect=["9.28.0", "9.30.0"]),
        patch.object(
            bitbox02.bl,
            "parse_signed_firmware",
            return_value=(upgrade.boot.expected_magic, bytes(sigdata), b"payload"),
        ),
    ):
        plan = bitbox02.prepare("1-2:1.0", progress)
        plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_called_once()
