"""Safety checks before and after BitBox02 firmware installation."""

import struct
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from bitcoin_usb.firmware import bitbox02, core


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


@pytest.mark.parametrize("normal_count,boot_count", [(2, 0), (1, 1), (0, 2)])
def test_multiple_devices_rejected_before_preparation(normal_count: int, boot_count: int) -> None:
    with (
        patch.object(bitbox02.devices, "get_any_bitbox02s", return_value=[{}] * normal_count),
        patch.object(bitbox02.devices, "get_any_bitbox02_bootloaders", return_value=[{}] * boot_count),
        pytest.raises(RuntimeError, match="Multiple BitBox"),
    ):
        bitbox02._normal_device()


@pytest.fixture(
    params=[
        (
            bitbox02.devices.BITBOX02BTC,
            bitbox02.devices.BB02BTC_BOOTLOADER,
            bitbox02.bl.SIGDATA_MAGIC_BITBOX02_BTCONLY,
            "bitbox02",
            "btconly",
        ),
        (
            bitbox02.devices.BITBOX02MULTI,
            bitbox02.devices.BB02MULTI_BOOTLOADER,
            bitbox02.bl.SIGDATA_MAGIC_BITBOX02_MULTI,
            "bitbox02",
            "multi",
        ),
        (
            bitbox02.devices.BITBOX02PLUS_BTC,
            bitbox02.devices.BITBOX02PLUS_BTC_BOOTLOADER,
            bitbox02.bl.SIGDATA_MAGIC_BITBOX02PLUS_BTCONLY,
            "bitbox02nova",
            "btconly",
        ),
        (
            bitbox02.devices.BITBOX02PLUS_MULTI,
            bitbox02.devices.BITBOX02PLUS_MULTI_BOOTLOADER,
            bitbox02.bl.SIGDATA_MAGIC_BITBOX02PLUS_MULTI,
            "bitbox02nova",
            "multi",
        ),
    ],
    ids=["bitbox02-btc", "bitbox02-multi", "nova-btc", "nova-multi"],
)
def upgrade(request: pytest.FixtureRequest) -> Any:
    product, boot_product, magic, asset_product, edition = request.param
    info = {"path": b"1-2:1.0", "serial_number": "firmware", "product_string": product}
    boot_info = {
        "path": b"1-2:1.1",
        "serial_number": "bootloader",
        "product_string": boot_product,
    }
    updated = {
        "path": b"1-2:1.0",
        "serial_number": "new firmware",
        "product_string": product,
    }
    sigdata = bytearray(bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN + 4)
    struct.pack_into("<I", sigdata, 0, 1)
    struct.pack_into("<I", sigdata, bitbox02.bl.SIGNING_PUBKEYS_DATA_LEN, 58)
    client = MagicMock()
    client.init.return_value.reboot.return_value = True
    boot = MagicMock()
    boot.expected_magic = magic
    boot.version = "1.2.3"
    boot.versions.return_value = (57, 1)
    with ExitStack() as stack:
        stack.enter_context(patch.object(bitbox02, "_normal_device", return_value=info))
        stack.enter_context(patch.object(bitbox02, "_version", side_effect=["9.28.0", "9.29.0"]))
        stack.enter_context(patch.object(bitbox02, "download", side_effect=[b"[]", b"image"]))
        release = stack.enter_context(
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
            release=release,
            asset_product=asset_product,
            edition=edition,
        )


def test_single_device_update(upgrade: Any) -> None:
    plan = bitbox02.prepare("1-2:1.0", progress)
    upgrade.release.assert_called_once_with([], upgrade.edition, upgrade.asset_product)
    with patch.object(bitbox02, "poll", wraps=core.poll) as poll:
        plan.install(progress)
    assert len(poll.call_args_list) == 2
    assert all(call.kwargs["progress"] is progress for call in poll.call_args_list)
    upgrade.boot.flash_signed_firmware.assert_called_once()
    upgrade.boot.reboot.assert_called_once()


def test_wrong_product_firmware_is_rejected_before_reboot(upgrade: Any) -> None:
    wrong_magic = (
        bitbox02.bl.SIGDATA_MAGIC_BITBOX02_MULTI
        if upgrade.boot.expected_magic != bitbox02.bl.SIGDATA_MAGIC_BITBOX02_MULTI
        else bitbox02.bl.SIGDATA_MAGIC_BITBOX02PLUS_MULTI
    )
    with patch.object(bitbox02.bl, "parse_signed_firmware", return_value=(wrong_magic, b"\x01", b"payload")):
        with pytest.raises(ValueError, match="edition mismatch"):
            bitbox02.prepare("1-2:1.0", progress)
    upgrade.client.init.assert_not_called()
    upgrade.boot.flash_signed_firmware.assert_not_called()


def test_wrong_product_bootloader_is_rejected_before_flashing(upgrade: Any) -> None:
    plan = bitbox02.prepare("1-2:1.0", progress)
    upgrade.boot_info["product_string"] = "different bootloader"
    with pytest.raises(ValueError, match="bootloader edition mismatch"):
        plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()


def test_wrong_bootloader_firmware_magic_is_rejected_before_flashing(upgrade: Any) -> None:
    plan = bitbox02.prepare("1-2:1.0", progress)
    upgrade.boot.expected_magic = b"wrong"
    with pytest.raises(ValueError, match="bootloader does not match firmware"):
        plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()
    upgrade.transport.return_value.close.assert_called_once()


@pytest.mark.parametrize(
    "normal,boot,updated",
    [
        (b"DevSrvsID:101", b"DevSrvsID:102", b"DevSrvsID:103"),
        (b"\\\\?\\hid#normal", b"\\\\?\\hid#bootloader", b"\\\\?\\hid#updated"),
    ],
)
def test_native_paths_allow_single_device_update(
    upgrade: Any, normal: bytes, boot: bytes, updated: bytes
) -> None:
    upgrade.info["path"] = normal
    upgrade.boot_info["path"] = boot
    upgrade.updated["path"] = updated
    plan = bitbox02.prepare(normal.decode(), progress)
    plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_called_once()


def test_multiple_bootloaders_rejected(upgrade: Any) -> None:
    upgrade.info["path"] = b"DevSrvsID:101"
    plan = bitbox02.prepare("DevSrvsID:101", progress)
    with patch.object(bitbox02.devices, "get_any_bitbox02_bootloaders", return_value=[upgrade.boot_info] * 2):
        with pytest.raises(RuntimeError, match="Multiple BitBox"):
            plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()


def test_multiple_devices_rejected_immediately_before_flashing(upgrade: Any) -> None:
    plan = bitbox02.prepare("1-2:1.0", progress)
    with patch.object(
        bitbox02.devices,
        "get_any_bitbox02_bootloaders",
        side_effect=[[upgrade.boot_info], [upgrade.boot_info, upgrade.boot_info]],
    ):
        with pytest.raises(RuntimeError, match="Multiple BitBox"):
            plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()
    upgrade.transport.return_value.close.assert_called_once()


def test_normal_and_bootloader_rejected_during_reboot(upgrade: Any) -> None:
    plan = bitbox02.prepare("1-2:1.0", progress)
    with patch.object(bitbox02.devices, "get_any_bitbox02s", return_value=[upgrade.info]):
        with pytest.raises(RuntimeError, match="Multiple BitBox"):
            plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_not_called()


def test_multiple_normal_devices_rejected_during_verification(upgrade: Any) -> None:
    upgrade.info["path"] = b"DevSrvsID:101"
    plan = bitbox02.prepare("DevSrvsID:101", progress)
    with patch.object(
        bitbox02.devices,
        "get_any_bitbox02s",
        side_effect=lambda: [upgrade.updated] * 2 if upgrade.boot.reboot.called else [],
    ):
        with pytest.raises(RuntimeError, match="Multiple BitBox"):
            plan.install(progress)
    upgrade.boot.flash_signed_firmware.assert_called_once()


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
