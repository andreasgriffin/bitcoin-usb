"""Regression tests for automatic firmware selection."""

import pytest

from bitcoin_usb.firmware import bitbox02, core, dialog, jade, trezor


def _release(target, edition="btconly", prerelease=False, digest="a" * 64):
    return {
        "tag_name": f"firmware/v{target}",
        "draft": False,
        "prerelease": prerelease,
        "assets": [
            {
                "name": f"firmware-bitbox02-{edition}.v{target}.signed.bin",
                "digest": f"sha256:{digest}",
            }
        ],
    }


def test_bitbox_latest_stable_edition():
    releases = [
        _release("9.9.0"),
        _release("9.10.0"),
        _release("9.12.0", "multi"),
        _release("9.13.0", prerelease=True),
        dict(_release("9.14.0"), draft=True),
    ]
    target, url, digest = bitbox02._select_release(releases, "btconly")
    assert target == "9.10.0"
    assert url.endswith("/firmware/v9.10.0/firmware-bitbox02-btconly.v9.10.0.signed.bin")
    assert digest == "a" * 64
    assert bitbox02._select_release(releases, "multi")[0] == "9.12.0"


def test_bitbox_latest_invalid_digest_fails_closed():
    with pytest.raises(ValueError, match="SHA-256"):
        bitbox02._select_release([_release("9.9.0"), _release("9.10.0", digest="bad")], "btconly")


def test_equal_version_is_up_to_date():
    with pytest.raises(core.FirmwareUpToDate) as exc:
        core.require_upgrade("9.10.0", "9.10.0")
    assert exc.value.current == exc.value.target == "9.10.0"
    with pytest.raises(ValueError) as older:
        core.require_upgrade("9.10.0", "9.9.0")
    assert not isinstance(older.value, core.FirmwareUpToDate)


def test_trezor_latest_before_bootloader_entry():
    release = {"version": [2, 9, 0], "url_bitcoinonly": "btc", "min_bootloader_version": [2, 1, 0]}
    assert trezor._select_release([release], None, "2.8.0", True)[1] == "2.9.0"


def test_updaters_use_detected_vendor():
    assert dialog.UPDATERS == {"trezor": trezor.prepare, "jade": jade.prepare, "bitbox02": bitbox02.prepare}
