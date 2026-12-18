import json
from unittest.mock import Mock, patch

import pytest

from bitcoin_usb.firmware import latest


def downloader(payload):
    return Mock(return_value=json.dumps(payload).encode())


def test_github_release_skips_prereleases_and_sorts_versions():
    fetch = downloader(
        [
            {"tag_name": "v1.9.0", "assets": [{"name": "seedsigner_os.1.9.0.pi0.img"}]},
            {"tag_name": "v1.10.0", "assets": [{"name": "seedsigner_os.1.10.0.pi0.img"}]},
            {"tag_name": "v9.0.0", "prerelease": True, "assets": [{"name": "seedsigner_os.9.0.0.pi0.img"}]},
            {"tag_name": "v10.0.0", "draft": True, "assets": [{"name": "seedsigner_os.10.0.0.pi0.img"}]},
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
            {"version": [2, 9, 0], "url": "data/firmware/t3b1/multi-2.9.0.bin"},
            {
                "version": [2, 8, 0],
                "url": "data/firmware/t3b1/multi-2.8.0.bin",
                "url_bitcoinonly": "data/firmware/t3b1/btc-2.8.0.bin",
            },
        ]
    )
    result = latest.latest_version(
        "trezor_safe_3", "bitcoin-only", downloader=fetch, revision="trezor-safe-3-rev-b"
    )
    assert result.version == "2.8.0"
    assert result.source_url == "https://github.com/trezor/data/tree/master/firmware/t3b1"
    assert "/t3b1/" in fetch.call_args.args[0]
    fetch = downloader([{"version": [2, 9, 0], "url": "data/firmware/t2b1/multi-2.9.0.bin"}])
    assert (
        latest.latest_version("trezor_safe_3", downloader=fetch, revision="trezor-safe-3-rev-a").version
        == "2.9.0"
    )


def test_jade_uses_matching_board_and_configuration():
    fetch = downloader(
        {
            "stable": {
                "full": [
                    {"config": "noradio", "version": "1.0.10", "filename": "1.0.10_noradio.bin"},
                    {"config": "ble", "version": "1.0.12", "filename": "1.0.12_ble.bin"},
                ]
            }
        }
    )
    result = latest.latest_version("jade_plus", "noradio", downloader=fetch)
    assert result.version == "1.0.10"
    assert result.source_url == "https://jadefw.blockstream.com/upgrade/download.html"
    assert latest.latest_version("jade_plus", "ble", downloader=fetch).source_url == result.source_url
    assert "/jade2.0/" in fetch.call_args.args[0]
    with pytest.raises(ValueError, match="edition"):
        latest.latest_version("jade_plus", downloader=fetch)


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
    result = latest.latest_version("bitbox02_nova", "bitcoin-only", downloader=fetch)
    assert result.version == "9.9.0"
    assert (
        result.source_url == "https://github.com/BitBoxSwiss/bitbox02-firmware/releases/tag/firmware/v9.9.0"
    )
    with pytest.raises(RuntimeError, match="No official"):
        latest.latest_version("bitbox02_nova", "multi", downloader=fetch)


def test_download_pages_do_not_use_untrusted_firmware_paths():
    jade = {"stable": {"full": [{"config": "ble", "version": "1.0.0", "filename": "../other.bin"}]}}
    result = latest.latest_version("jade_plus", "ble", downloader=downloader(jade))
    assert result.source_url == "https://jadefw.blockstream.com/upgrade/download.html"
    trezor = [{"version": [2, 9, 0], "url": "https://example.com/firmware.bin"}]
    result = latest.latest_version(
        "trezor_safe_3", downloader=downloader(trezor), revision="trezor-safe-3-rev-b"
    )
    assert result.source_url == "https://github.com/trezor/data/tree/master/firmware/t3b1"


@pytest.mark.parametrize("model,revision", [("jade", "jade"), ("jade", "jade-1.1"), ("jade_core", None)])
def test_other_jade_models_link_to_web_updater(model, revision):
    index = {"stable": {"full": [{"config": "noradio", "version": "1.0.0"}]}}
    result = latest.latest_version(model, "noradio", downloader=downloader(index), revision=revision)
    assert result.source_url == "https://jadefw.blockstream.com/upgrade/fwupgrade.html"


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
    assert (
        latest.latest_version("keystone", "bitcoin-only", downloader=fetch, revision="keystone-3").version
        == "3.0.0"
    )
    assert (
        latest.latest_version("keystone", "multi", downloader=fetch, revision="keystone-3").version == "4.0.0"
    )
    assert (
        latest.latest_version("keystone", "multi", downloader=fetch, revision="keystone-3").source_url
        == "https://keyst.one/firmware"
    )


def test_keystone_does_not_treat_source_code_checksums_as_firmware():
    body = (
        "## Firmware SHA-256 Checksum\n**Web3:**\n`" + "a" * 64 + "`\n"
        "## Source Code SHA-256 Checksum\n**BTC Only:**\n`" + "b" * 64 + "`\n"
    )
    releases = [{"tag_name": "3.0.8", "body": body}]
    with pytest.raises(RuntimeError, match="No matching stable"):
        latest.latest_version(
            "keystone", "bitcoin-only", revision="keystone-3", downloader=downloader(releases)
        )


def test_keystone_multiple_packages_and_explanations_are_scoped_to_edition():
    # Mirrors the 3.0.8 layout, including separate packages for old and new firmware.
    body = (
        "## Firmware SHA-256 Checksum\n**Web3:**\n"
        "For firmware version larger than 2.0.0:\n`" + "a" * 64 + "`\n"
        "For firmware version smaller than 2.0.0:\n`" + "b" * 64 + "`\n"
        "**BTC Only:**\nNo firmware checksum available.\n"
        "**Cypherpunk:**\n### Package for older firmware\n```text\n" + "c" * 64 + "\n```\n"
        "## Source Code SHA-256 Checksum\n**BTC Only:**\n`" + "d" * 64 + "`\n"
    )
    release = {"tag_name": "3.0.8", "body": body}
    assert latest._keystone_has_edition(release, "multi")
    assert latest._keystone_has_edition(release, "cypherpunk")
    assert not latest._keystone_has_edition(release, "bitcoin-only")


def test_keystone_repeated_edition_labels_for_different_installed_versions():
    body = (
        "## Firmware SHA-256 Checksum\nFor firmware >= 2.0.0:\n"
        "**Web3:**\n`" + "a" * 64 + "`\n**BTC Only:**\n`" + "b" * 64 + "`\n"
        "For firmware < 2.0.0:\n**Web3:**\n`" + "c" * 64 + "`\n"
        "**BTC Only:**\n`" + "d" * 64 + "`\n"
    )
    assert latest._keystone_has_edition({"body": body}, "bitcoin-only")


def test_keystone_headings_end_at_parent_or_equal_heading_and_ignore_code_fences():
    body = (
        "### Firmware SHA-256 Checksum\n**Web3:**\n```text\n## not a heading\n"
        + "a" * 64
        + "\n```\n## Source Code SHA-256 Checksum\n**BTC Only:**\n`"
        + "b" * 64
        + "`"
    )
    assert latest._keystone_has_edition({"body": body}, "multi")
    assert not latest._keystone_has_edition({"body": body}, "bitcoin-only")


@pytest.mark.parametrize(
    ("signer", "available", "wrong"),
    [
        ("passport", "v2.3.5-passport.bin", "v2.3.6-founders-passport.bin"),
        ("specterdiy", "specter_upgrade_v2.3.5.bin", "specter_upgrade_unsigned_v2.3.6.bin"),
        ("seedsigner", "seedsigner_os.2.3.5.pi0.img", "seedsigner.2.3.6.sha256.txt"),
        ("goldfish", "firmware.uf2", "camdump.uf2"),
        ("krux", "krux-v2.3.5.zip", "krux-v2.3.6.zip.sig"),
        ("metrovault", "MetroVault-2.3.5-release.apk", "MetroVault-2.3.6-release.apk.sig"),
    ],
)
def test_github_firmware_assets_are_required_for_supported_models(signer, available, wrong):
    releases = [
        {"tag_name": "v2.3.7", "assets": []},
        {"tag_name": "v2.3.6", "assets": [{"name": wrong}]},
        {"tag_name": "v2.3.5", "assets": [{"name": available}]},
    ]
    assert latest.latest_version(signer, downloader=downloader(releases)).version == "2.3.5"
    with pytest.raises(RuntimeError, match="No matching stable"):
        latest.latest_version(signer, downloader=downloader(releases[:2]))


def test_passport_prime_does_not_require_github_assets():
    releases = [{"tag_name": "1.3.1", "assets": []}]
    assert latest.latest_version("passport_prime", downloader=downloader(releases)).version == "1.3.1"


def test_goldfish_firmware_lookup_ignores_companion_and_unstable_releases():
    releases = [
        {"tag_name": "dove-v9.0.0", "assets": [{"name": "firmware.uf2"}]},
        {"tag_name": "v0.7.0", "prerelease": True, "assets": [{"name": "firmware.uf2"}]},
        {"tag_name": "v0.6.0", "draft": True, "assets": [{"name": "firmware.uf2"}]},
        {"tag_name": "v0.5.2", "assets": [{"name": "firmware.uf2"}]},
        {"tag_name": "v0.4.0", "assets": [{"name": "firmware.uf2"}]},
    ]
    fetch = downloader(releases)
    result = latest.latest_version("goldfish", downloader=fetch)
    assert result.version == "0.5.2"
    assert result.source_url == "https://github.com/getAlby/goldfish/releases"
    assert fetch.call_args.args[:2] == (
        "https://api.github.com/repos/getAlby/goldfish/releases?per_page=100",
        "api.github.com",
    )


def test_keycard_selects_edition_assets():
    fetch = downloader(
        [
            {"tag_name": "v1.3.0", "assets": [{"name": "shellos-20260101-1.3.0.bin"}]},
            {"tag_name": "v1.2.0", "assets": [{"name": "shellos-20250101-1.2.0-btc-only.bin"}]},
        ]
    )
    assert latest.latest_version("keycard_shell", "bitcoin-only", downloader=fetch).version == "1.2.0"
    assert latest.latest_version("keycard_shell", "multi", downloader=fetch).version == "1.3.0"


@pytest.mark.parametrize("edition,suffix", [("multi", ".bin"), ("bitcoin-only", "-btc-only.bin")])
def test_keycard_ignores_assets_from_a_different_release_version(edition, suffix):
    releases = [
        {"tag_name": "v1.6.0", "assets": [{"name": "shellos-20261112-1.5.3" + suffix}]},
        {"tag_name": "v1.5.3", "assets": [{"name": "shellos-20261112-1.5.3" + suffix}]},
    ]
    assert latest.latest_version("keycard_shell", edition, downloader=downloader(releases)).version == "1.5.3"


@pytest.mark.parametrize(
    ("model", "edition", "revision"),
    [
        ("keycard_shell", "invalid", None),
        ("keystone", "invalid", "keystone-3"),
        ("seedsigner", "invalid", None),
        ("passport_prime", "bitcoin-only", None),
        ("coldcard", "bitcoin-only", None),
        ("trezor_safe_5", "invalid", None),
        ("jade_plus", "multi", None),
        ("bitbox02", "invalid", None),
        ("ledger", "invalid", None),
    ],
)
def test_invalid_edition_is_rejected_before_downloading(model, edition, revision):
    fetch = Mock(side_effect=RuntimeError("network should not be used"))
    with pytest.raises(ValueError, match="edition"):
        latest.latest_version(model, edition, downloader=fetch, revision=revision)
    fetch.assert_not_called()


def test_coldcard_excludes_edge_releases():
    html = b"<h2>COLDCARD Mk5/Mk4</h2><h3>Current version: <strong>5.6.3</strong></h3><h2>COLDCARD Q</h2><h3>Current version: <strong>1.5.3Q</strong></h3><h2>COLDCARD Q (EDGE)</h2><h3>Current version: 9.0.0QX</h3>"
    assert latest.latest_version("q", downloader=Mock(return_value=html)).version == "1.5.3Q"
    assert latest.latest_version("coldcard", downloader=Mock(return_value=html)).version == "5.6.3"
    with pytest.raises(RuntimeError):
        latest.latest_version("q", downloader=Mock(return_value=b"<h2>COLDCARD Q</h2>"))


def test_unknown_model_and_invalid_edition_fail():
    with pytest.raises(ValueError, match="not supported"):
        latest.latest_version("unknown")
    with pytest.raises(ValueError, match="edition"):
        latest.latest_version("trezor_safe_5", "unknown")


def test_gui_displays_latest_result_and_errors_in_dialog():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.vendor_combo.setCurrentText("Blockstream")
    dialog.model_combo.setCurrentIndex(dialog.model_combo.findData("jade"))
    dialog.revision_combo.setCurrentIndex(dialog.revision_combo.findData("jade-1.1"))
    dialog.edition_combo.setCurrentText("ble")
    with patch(
        "bitcoin_usb.tool_gui.latest_version",
        side_effect=[latest.LatestFirmware("1.2.3", "https://example.com"), RuntimeError("Network error")],
    ) as lookup:
        dialog.check_button.click()
        assert "1.2.3" in dialog.result_label.text()
        assert '<a href="https://example.com">https://example.com</a>' in dialog.result_label.text()
        assert dialog.result_label.openExternalLinks()
        assert lookup.call_args.args == ("jade", "ble")
        assert lookup.call_args.kwargs["revision"] == "jade-1.1"
        dialog.edition_combo.setCurrentText("noradio")
        assert not dialog.result_label.text()
        dialog.check_button.click()
        assert "Network error" in dialog.result_label.text()
        assert dialog.check_button.isEnabled()
    dialog.close()
    assert app is QApplication.instance()


def test_firmware_dialog_updates_choices():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.vendor_combo.setCurrentText("Blockstream")
    dialog.model_combo.setCurrentIndex(dialog.model_combo.findData("jade"))
    assert not dialog.check_button.isEnabled()
    dialog.revision_combo.setCurrentIndex(dialog.revision_combo.findData("jade-1.1"))
    assert dialog.check_button.isEnabled()
    assert [dialog.edition_combo.itemText(i) for i in range(dialog.edition_combo.count())] == [
        "noradio",
        "ble",
    ]
    dialog.edition_combo.setCurrentText("ble")
    assert dialog.selected_edition() == "ble"
    dialog.vendor_combo.setCurrentText("Keystone")
    assert not dialog.model_combo.isEnabled()
    assert not dialog.revision_combo.isEnabled()
    assert dialog.revision_combo.currentData() == "keystone-3"
    assert dialog.check_button.isEnabled()
    assert [dialog.edition_combo.itemText(i) for i in range(dialog.edition_combo.count())] == [
        "multi",
        "bitcoin-only",
        "cypherpunk",
    ]
    dialog.vendor_combo.setCurrentText("SeedSigner")
    assert not dialog.edition_combo.isEnabled()
    assert dialog.selected_edition() == "multi"
    dialog.vendor_combo.setCurrentText("Goldfish")
    assert dialog.model_combo.currentData() == "goldfish"
    assert dialog.check_button.isEnabled()
    dialog.close()
    assert app is QApplication.instance()


def test_firmware_dialog_prefills_and_hides_individual_fields():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication, QFormLayout
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog(
        model_id="jade", revision="jade-1.1", edition="ble", hide_vendor=True, hide_revision=True
    )
    form = dialog.layout()
    assert isinstance(form, QFormLayout)
    assert dialog.vendor_combo.currentText() == "Blockstream"
    assert dialog.model_combo.currentData() == "jade"
    assert dialog.revision_combo.currentData() == "jade-1.1"
    assert dialog.selected_edition() == "ble"
    assert not form.isRowVisible(dialog.vendor_combo)
    assert form.isRowVisible(dialog.model_combo)
    assert not form.isRowVisible(dialog.revision_combo)
    assert form.isRowVisible(dialog.edition_combo)
    with patch(
        "bitcoin_usb.tool_gui.latest_version", return_value=latest.LatestFirmware("1.2.3", "")
    ) as lookup:
        dialog.check_button.click()
        assert lookup.call_args.args == ("jade", "ble")
        assert lookup.call_args.kwargs["revision"] == "jade-1.1"
    dialog.close()
    assert app is QApplication.instance()


def test_firmware_dialog_partial_prefills_follow_dependent_choices():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication, QFormLayout
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog(
        vendor="Blockstream",
        model_id="jade",
        revision="jade-1.1",
        edition="ble",
        hide_model=True,
        hide_edition=True,
    )
    form = dialog.layout()
    assert isinstance(form, QFormLayout)
    assert not form.isRowVisible(dialog.model_combo)
    assert not form.isRowVisible(dialog.edition_combo)
    assert dialog.selected_edition() == "ble"
    dialog.revision_combo.setCurrentIndex(dialog.revision_combo.findData("jade"))
    assert dialog.selected_edition() == "noradio"
    dialog.set_prefills(model_id="trezor_safe_3", revision="trezor-safe-3-rev-b", edition="bitcoin-only")
    assert dialog.vendor_combo.currentText() == "Trezor"
    assert dialog.model_combo.currentData() == "trezor_safe_3"
    assert dialog.revision_combo.currentData() == "trezor-safe-3-rev-b"
    assert dialog.selected_edition() == "bitcoin-only"
    with pytest.raises(ValueError, match="does not match"):
        dialog.set_prefills(model_id="jade", revision="trezor-safe-3-rev-b")
    dialog.close()

    inferred = FirmwareModelDialog(revision="trezor-safe-3-rev-b")
    assert inferred.vendor_combo.currentText() == "Trezor"
    assert inferred.model_combo.currentData() == "trezor_safe_3"
    assert inferred.revision_combo.currentData() == "trezor-safe-3-rev-b"
    inferred.close()
    assert app is QApplication.instance()


@pytest.mark.parametrize(
    "prefill",
    [
        {"vendor": "Unknown"},
        {"model_id": "unknown"},
        {"revision": "unknown"},
        {"revision": "coldcard-mk4-mk5"},
        {"vendor": "Trezor", "model_id": "jade"},
        {"model_id": "jade", "revision": "trezor-safe-3-rev-b"},
        {"model_id": "jade_plus", "edition": "bitcoin-only"},
        {"model_id": "jade", "edition": "ble"},
        {"edition": "unknown"},
    ],
)
def test_firmware_dialog_rejects_invalid_prefills(prefill):
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    with pytest.raises(ValueError):
        FirmwareModelDialog(**prefill)
    assert app is QApplication.instance()


def test_shared_ids_require_matching_revision():
    with pytest.raises(ValueError, match="revision"):
        latest.latest_version("trezor_safe_3")
    with pytest.raises(ValueError, match="revision"):
        latest.latest_version("keystone")
    with pytest.raises(ValueError, match="does not match"):
        latest.latest_version("trezor_safe_3", revision="jade")


def test_vendor_order():
    from bitcoin_usb.signer_models import SignerModels

    assert SignerModels.brands()[-1] == "Coinkite"


def test_gui_result_escapes_text_and_builds_manual_ledger_link():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.show_result("<error>", "https://example.com/?a=1&b=2")
    assert dialog.result_label.text() == (
        '&lt;error&gt;<br>Source: <a href="https://example.com/?a=1&amp;b=2">'
        "https://example.com/?a=1&amp;b=2</a>"
    )
    dialog.vendor_combo.setCurrentText("Ledger")
    dialog.check_button.click()
    assert "Ledger Wallet" in dialog.result_label.text()
    assert '<a href="https://support.ledger.com/article/4404389344913-zd">' in dialog.result_label.text()
    dialog.close()
    assert app is QApplication.instance()


def test_gui_expands_for_long_firmware_result():
    import os
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import QApplication
    from bitcoin_usb.tool_gui import FirmwareModelDialog

    app: QCoreApplication | None = QCoreApplication.instance()
    if app is None:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication([])
    dialog = FirmwareModelDialog()
    dialog.show()
    app.processEvents()
    assert dialog.width() >= 600
    assert dialog.height() >= 300
    dialog.show_result("Could not check firmware: " + "A long error message. " * 60)
    app.processEvents()
    assert dialog.result_label.height() >= dialog.result_label.heightForWidth(dialog.result_label.width())
    assert dialog.buttons.geometry().bottom() <= dialog.height()
    dialog.close()
