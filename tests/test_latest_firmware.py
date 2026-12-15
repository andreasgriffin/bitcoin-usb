import json
from unittest.mock import Mock, patch

import pytest

from bitcoin_usb.firmware import latest


def downloader(payload):
    return Mock(return_value=json.dumps(payload).encode())


def test_github_release_skips_prereleases_and_sorts_versions():
    fetch = downloader(
        [
            {"tag_name": "v1.9.0"},
            {"tag_name": "v1.10.0"},
            {"tag_name": "v9.0.0", "prerelease": True},
            {"tag_name": "v10.0.0", "draft": True},
            {"tag_name": "v20.0.0-rc1"},
        ]
    )
    result = latest.latest_version("seedsigner", downloader=fetch)
    assert result.version == "1.10.0"
    assert result.source_url == "https://github.com/SeedSigner/seedsigner/releases"
    assert fetch.call_args.kwargs["proxy_info"] is None


def test_trezor_edition_and_model_are_selected_independently():
    fetch = downloader(
        [
            {"version": [2, 9, 0], "url": "multi"},
            {"version": [2, 8, 0], "url": "multi", "url_bitcoinonly": "btc"},
        ]
    )
    assert latest.latest_version("trezor-safe-3-rev-b", "bitcoin-only", downloader=fetch).version == "2.8.0"
    assert "/t3b1/" in fetch.call_args.args[0]
    assert latest.latest_version("trezor-safe-3-rev-a", downloader=fetch).version == "2.9.0"


def test_jade_uses_matching_board_and_configuration():
    fetch = downloader(
        {
            "stable": {
                "full": [
                    {"config": "noradio", "version": "1.0.10"},
                    {"config": "ble", "version": "1.0.12"},
                ]
            }
        }
    )
    assert latest.latest_version("jade-plus", "noradio", downloader=fetch).version == "1.0.10"
    assert "/jade2.0/" in fetch.call_args.args[0]
    with pytest.raises(ValueError, match="configuration"):
        latest.latest_version("jade-plus", downloader=fetch)


def test_bitbox_looks_for_model_and_edition_assets():
    fetch = downloader(
        [
            {
                "tag_name": "firmware/v9.9.0",
                "assets": [{"name": "firmware-bitbox02nova-btconly.v9.9.0.signed.bin"}],
            },
            {
                "tag_name": "firmware/v9.10.0",
                "assets": [{"name": "firmware-bitbox02-multi.v9.10.0.signed.bin"}],
            },
        ]
    )
    assert latest.latest_version("bitbox02-nova", "bitcoin-only", downloader=fetch).version == "9.9.0"
    with pytest.raises(RuntimeError, match="No official"):
        latest.latest_version("bitbox02-nova", "multi", downloader=fetch)


def test_keystone_filters_for_edition_checksum():
    fetch = downloader(
        [
            {"tag_name": "4.0.0", "body": "## Firmware SHA-256 Checksum\n**Web3**\n```text\n" + "a" * 64},
            {
                "tag_name": "3.0.0",
                "body": "## Firmware SHA-256 Checksum\n**BTC Only:**\n```text\n" + "b" * 64,
            },
        ]
    )
    assert latest.latest_version("keystone-3", "bitcoin-only", downloader=fetch).version == "3.0.0"
    assert latest.latest_version("keystone-3", "multi", downloader=fetch).version == "4.0.0"


def test_keycard_selects_edition_assets():
    fetch = downloader(
        [
            {"tag_name": "v1.3.0", "assets": [{"name": "shellos-20260101-1.3.0.bin"}]},
            {"tag_name": "v1.2.0", "assets": [{"name": "shellos-20250101-1.2.0-btc-only.bin"}]},
        ]
    )
    assert latest.latest_version("keycard-shell", "bitcoin-only", downloader=fetch).version == "1.2.0"
    assert latest.latest_version("keycard-shell", "multi", downloader=fetch).version == "1.3.0"


def test_coldcard_excludes_edge_releases():
    html = b"<h2>COLDCARD Mk5/Mk4</h2><h3>Current version: <strong>5.6.3</strong></h3><h2>COLDCARD Q</h2><h3>Current version: <strong>1.5.3Q</strong></h3><h2>COLDCARD Q (EDGE)</h2><h3>Current version: 9.0.0QX</h3>"
    assert latest.latest_version("coldcard-q", downloader=Mock(return_value=html)).version == "1.5.3Q"
    assert latest.latest_version("coldcard-mk4-mk5", downloader=Mock(return_value=html)).version == "5.6.3"
    with pytest.raises(RuntimeError):
        latest.latest_version("coldcard-q", downloader=Mock(return_value=b"<h2>COLDCARD Q</h2>"))


def test_unknown_model_and_invalid_edition_fail():
    with pytest.raises(ValueError, match="not supported"):
        latest.latest_version("unknown")
    with pytest.raises(ValueError, match="edition"):
        latest.latest_version("trezor-safe-5", "unknown")


def test_gui_latest_lookup_handles_selection_and_cancellation():
    import os
    import bdkpython as bdk
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox
    from bitcoin_usb.tool_gui import ToolGui

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    window = ToolGui(bdk.Network.REGTEST, Mock())
    with (
        patch.object(QInputDialog, "getItem", side_effect=[("seedsigner", True), ("", False)]),
        patch(
            "bitcoin_usb.tool_gui.latest_version",
            return_value=latest.LatestFirmware("1.2.3", "https://example.com"),
        ) as lookup,
        patch.object(QMessageBox, "information") as information,
    ):
        window.show_latest_firmware()
        assert "1.2.3" in information.call_args.args[2]
        window.show_latest_firmware()
        lookup.assert_called_once()
    window.close()
    assert app is QApplication.instance()
