"""Firmware selection and safety checks without physical hardware."""

import hashlib

import pytest

from bitcoin_usb.firmware import core, jade, trezor


def test_single_device_required():
    assert core.one(["usb"], "wallet") == "usb"
    for devices in ([], ["usb1", "usb2"]):
        with pytest.raises(RuntimeError, match="exactly one"):
            core.one(devices, "wallet")


@pytest.mark.parametrize("current,target", [("1.2.3", "1.2.3"), ("1.2.3", "1.2.2"), ("1.2.3", "2.0.0-rc1")])
def test_non_upgrade_rejected(current, target):
    with pytest.raises(ValueError):
        core.require_upgrade(current, target)


def test_version_comparison_is_numeric():
    core.require_upgrade("1.9.0", "1.10.0")


def test_local_image_digest(tmp_path):
    file = tmp_path / "firmware.bin"
    file.write_bytes(b"official firmware")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    assert core.read_image(file, digest.upper()) == b"official firmware"
    file.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="mismatch"):
        core.read_image(file, digest)


def test_exclusive_operation_releases_lock_on_failure():
    def fail():
        raise ValueError("failure")

    with pytest.raises(ValueError):
        core.exclusive(fail)
    assert core.exclusive(lambda: True)
    with pytest.raises(RuntimeError, match="Another"):
        core.exclusive(lambda: core.exclusive(lambda: True))


def test_poll_does_not_report_success_if_device_absent():
    with pytest.raises(RuntimeError, match="Could not confirm"):
        core.poll(lambda: None, "installed version", timeout=0)


def test_trezor_select_latest_matching_edition():
    releases = [
        {
            "version": [2, 8, 0],
            "url": "universal",
            "url_bitcoinonly": "btc",
            "min_bootloader_version": [2, 0, 0],
        },
        {"version": [2, 9, 0], "url": "universal"},
    ]
    assert trezor._select_release(releases, (2, 1, 0), "2.7.0", True)[1] == "2.8.0"
    assert trezor._select_release(releases, (2, 1, 0), "2.7.0", False)[1] == "2.9.0"
    with pytest.raises(RuntimeError, match="Intermediate"):
        trezor._select_release(releases, (1, 0, 0), "2.7.0", True)


def test_jade_preserves_configuration_and_ignores_beta_delta():
    btc = {"version": "1.0.1", "config": "NORADIO", "filename": "valid.bin"}
    index = {
        "stable": {
            "full": [btc, {"version": "1.1.0", "config": "BLE", "filename": "ble.bin"}],
            "delta": [{"version": "9.0.0", "config": "NORADIO"}],
        },
        "beta": {"full": [{"version": "9.0.0", "config": "NORADIO"}]},
    }
    assert jade._select_release(index, "noradio", "1.0.0") == btc
    with pytest.raises(ValueError, match="Only upgrades"):
        jade._select_release(index, "noradio", "1.0.1")
    btc["filename"] = "../wrong.bin"
    with pytest.raises(ValueError, match="filename"):
        jade._select_release(index, "noradio", "1.0.0")


def test_jade_development_and_unknown_board_rejected():
    with pytest.raises(ValueError, match="secure-boot"):
        jade._identity({"JADE_FEATURES": "DEV"})
    with pytest.raises(ValueError, match="Unsupported"):
        jade._identity({"JADE_FEATURES": "SB", "BOARD_TYPE": "unknown"})
