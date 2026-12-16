import html
import platform

import bdkpython as bdk
from bitcoin_safe_lib.async_tools.loop_in_thread import LoopInThread
from bitcoin_safe_lib.gui.qt.spinning_button import SpinningButton
from bitcoin_safe_lib.proxy_info import ProxyInfo
from PyQt6.QtCore import QCoreApplication, QEventLoop, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from bitcoin_usb.firmware.dialog import _download_with_events, supported_devices_text
from bitcoin_usb.firmware.latest import (
    EDITION_OPTIONS,
    LedgerFirmwareCheckRequired,
    latest_version,
)
from bitcoin_usb.signer_models import SignerModel, SignerModels
from bitcoin_usb.usb_gui import USBGui


class FirmwareModelDialog(QDialog):
    """Select a signer, hardware revision, and firmware edition.

    Prefills use a vendor name, signer model ID, revision ID, and edition as
    accepted by latest_version. A model implies its vendor; an unambiguous
    revision implies its model. An edition must be available for the initial
    revision. Visibility flags hide the label and field.
    Changing a visible field still updates its dependent fields, even if
    those fields are hidden.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        proxy_info: ProxyInfo | None = None,
        vendor: str | None = None,
        model_id: str | None = None,
        revision: str | None = None,
        edition: str | None = None,
        hide_vendor: bool = False,
        hide_model: bool = False,
        hide_revision: bool = False,
        hide_edition: bool = False,
    ) -> None:
        super().__init__(parent)
        self.proxy_info = proxy_info
        self.setWindowTitle(self.tr("Latest firmware"))
        self.vendor_combo = QComboBox(self)
        self.model_combo = QComboBox(self)
        self.revision_combo = QComboBox(self)
        self.edition_combo = QComboBox(self)
        self.vendor_combo.addItems(SignerModels.brands())
        self.vendor_combo.setEnabled(self.vendor_combo.count() > 1)
        form = QFormLayout(self)
        form.addRow(self.tr("Vendor:"), self.vendor_combo)
        form.addRow(self.tr("Model:"), self.model_combo)
        form.addRow(self.tr("Hardware revision:"), self.revision_combo)
        form.addRow(self.tr("Edition or configuration:"), self.edition_combo)
        self.result_label = QLabel(self)
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.RichText)
        self.result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.result_label.setOpenExternalLinks(True)
        form.addRow(self.result_label)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.check_button = QPushButton(self.tr("Check latest firmware"), self)
        self.buttons.addButton(self.check_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.check_button.clicked.connect(self.check_latest)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.edition_combo.currentIndexChanged.connect(self.result_label.clear)
        self.vendor_combo.currentTextChanged.connect(self.update_models)
        self.model_combo.currentIndexChanged.connect(self.update_revisions)
        self.revision_combo.currentIndexChanged.connect(self.update_editions)
        self.update_models(self.vendor_combo.currentText())
        self.set_prefills(vendor, model_id, revision, edition)
        for field, hidden in (
            (self.vendor_combo, hide_vendor),
            (self.model_combo, hide_model),
            (self.revision_combo, hide_revision),
            (self.edition_combo, hide_edition),
        ):
            form.setRowVisible(field, not hidden)

    def set_prefills(
        self,
        vendor: str | None = None,
        model_id: str | None = None,
        revision: str | None = None,
        edition: str | None = None,
    ) -> None:
        """Validate and apply any known firmware selections."""
        model = SignerModels.from_id(model_id) if model_id is not None else None
        if model_id is not None and (model is None or not model.revisions):
            raise ValueError(f"Unsupported firmware model: {model_id}")
        if revision is not None and model is None:
            matches = [m for m in SignerModels.as_list() if any(r.id == revision for r in m.revisions)]
            if vendor is not None:
                matches = [m for m in matches if m.brand_name == vendor]
            if len(matches) != 1:
                raise ValueError(f"Firmware revision {revision} does not identify a unique model.")
            model = matches[0]
        if model is not None and vendor is not None and model.brand_name != vendor:
            raise ValueError(f"Firmware model {model.id} does not match vendor {vendor}.")
        if model is not None and revision is not None and revision not in {r.id for r in model.revisions}:
            raise ValueError(f"Firmware revision {revision} does not match {model.id}.")
        known_editions = {"multi"} | {item for options in EDITION_OPTIONS.values() for item in options}
        if edition is not None and edition not in known_editions:
            raise ValueError(f"Unsupported firmware edition: {edition}")
        selected_revision = revision or (
            model.revisions[0].id if model and len(model.revisions) == 1 else None
        )
        if (
            edition is not None
            and selected_revision
            and edition not in EDITION_OPTIONS.get(selected_revision, ("multi",))
        ):
            raise ValueError(f"Unsupported firmware edition {edition} for {selected_revision}.")
        selected_vendor = model.brand_name if model else vendor
        if selected_vendor is not None:
            index = self.vendor_combo.findText(selected_vendor)
            if index < 0:
                raise ValueError(f"Unsupported firmware vendor: {selected_vendor}")
            self.vendor_combo.setCurrentIndex(index)
        if model is not None:
            self.model_combo.setCurrentIndex(self.model_combo.findData(model.id))
        if revision is not None:
            self.revision_combo.setCurrentIndex(self.revision_combo.findData(revision))
        if edition is not None:
            index = self.edition_combo.findData(edition)
            if index < 0:
                index = self.edition_combo.findText(edition)
            if index < 0:
                raise ValueError(f"Firmware edition {edition} is not available for the initial revision.")
            self.edition_combo.setCurrentIndex(index)

    def update_models(self, brand: str) -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model in SignerModels.as_list():
            if model.brand_name == brand and model.revisions:
                self.model_combo.addItem(model.display_name, model.id)
        self.model_combo.blockSignals(False)
        self.model_combo.setEnabled(self.model_combo.count() > 1)
        self.update_revisions()

    def update_revisions(self) -> None:
        self.revision_combo.blockSignals(True)
        self.revision_combo.clear()
        model: SignerModel | None = SignerModels.from_id(self.model_combo.currentData())
        if model:
            if len(model.revisions) > 1:
                self.revision_combo.addItem(self.tr("Select a revision"), None)
            for revision in model.revisions:
                self.revision_combo.addItem(revision.name, revision.id)
            self.revision_combo.setEnabled(len(model.revisions) > 1)
        self.revision_combo.blockSignals(False)
        self.update_editions()

    def update_editions(self) -> None:
        revision = self.revision_combo.currentData()
        editions = EDITION_OPTIONS.get(revision, ())
        self.edition_combo.clear()
        if editions:
            self.edition_combo.addItems(list(editions))
        else:
            self.edition_combo.addItem(self.tr("Not applicable"), "multi")
        self.edition_combo.setEnabled(bool(editions))
        self.check_button.setEnabled(bool(revision))
        self.result_label.clear()

    def selected_edition(self) -> str:
        return self.edition_combo.currentData() or self.edition_combo.currentText()

    def show_result(self, message: str, source_url: str | None = None) -> None:
        text = html.escape(message).replace("\n", "<br>")
        if source_url:
            url = html.escape(source_url, quote=True)
            text += f'<br>{html.escape(self.tr("Source:"))} <a href="{url}">{url}</a>'
        self.result_label.setText(text)

    def check_latest(self) -> None:
        self.check_button.setEnabled(False)
        self.result_label.setText(self.tr("Checking latest firmware…"))
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            result = latest_version(
                self.model_combo.currentData(),
                self.selected_edition(),
                proxy_info=self.proxy_info,
                downloader=_download_with_events,
                revision=self.revision_combo.currentData(),
            )
            self.show_result(
                self.tr("Latest available firmware: {version}").format(version=result.version),
                result.source_url,
            )
        except LedgerFirmwareCheckRequired as exc:
            self.show_result(
                self.tr("Ledger firmware versions must be checked in Ledger Wallet or its release notes."),
                exc.source_url,
            )
        except Exception as exc:
            self.show_result(self.tr("Could not check firmware: {error}").format(error=exc))
        finally:
            self.check_button.setEnabled(bool(self.revision_combo.currentData()))


class ToolGui(QMainWindow):
    def __init__(
        self, network: bdk.Network, loop_in_thread: LoopInThread, proxy_info: ProxyInfo | None = None
    ):
        super().__init__()
        self.setWindowTitle(self.tr("USB Signer Tools"))
        self.resize(760, 650)
        self.usb = USBGui(network=network, loop_in_thread=loop_in_thread, proxy_info=proxy_info)

        main_widget = QWidget()
        main_widget_layout = QVBoxLayout(main_widget)
        self.setCentralWidget(main_widget)

        controls_layout = QHBoxLayout()
        main_widget_layout.addLayout(controls_layout)
        network_label = QLabel(self.tr("Network:"), self)
        controls_layout.addWidget(network_label)
        self.combo_network = QComboBox(self)
        for n in bdk.Network:
            self.combo_network.addItem(n.name, userData=n)
        self.combo_network.setCurrentText(network.name)
        network_label.setBuddy(self.combo_network)
        controls_layout.addWidget(self.combo_network)
        controls_layout.addStretch()
        button = SpinningButton(
            text=self.tr("Unlock Devices"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=main_widget,
        )
        button.clicked.connect(self.on_button_unlock_clicked)
        controls_layout.addWidget(button)

        tab_widget = QTabWidget(self)
        main_widget_layout.addWidget(tab_widget)

        wallet_tab = QWidget()
        wallet_layout = QVBoxLayout(wallet_tab)
        xpubs_group = QGroupBox(self.tr("XPUBs"), wallet_tab)
        xpubs_layout = QVBoxLayout(xpubs_group)
        self.xpub_account_index_spin_box = QSpinBox(xpubs_group)
        self.xpub_account_index_spin_box.setMinimum(0)
        self.xpub_account_index_spin_box.setValue(0)
        self.xpub_account_index_spin_box.setPrefix(self.tr("Account index: "))
        xpubs_layout.addWidget(self.xpub_account_index_spin_box)
        self.button = SpinningButton(
            text=self.tr("Get xpubs"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=xpubs_group,
        )
        self.button.clicked.connect(self.on_button_xpubs_clicked)
        xpubs_layout.addWidget(self.button)
        self.xpubs_text_edit = QTextEdit(xpubs_group)
        self.xpubs_text_edit.setReadOnly(True)
        xpubs_layout.addWidget(self.xpubs_text_edit)
        wallet_layout.addWidget(xpubs_group)

        address_group = QGroupBox(self.tr("Display address"), wallet_tab)
        address_layout = QVBoxLayout(address_group)
        self.descriptor_text_edit = QTextEdit(address_group)
        self.descriptor_text_edit.setPlaceholderText(
            self.tr("Paste your address descriptor, e.g. wpkh([fingerprint/84'/0'/0']xpub/0/0)")
        )
        address_layout.addWidget(self.descriptor_text_edit)
        self.display_address_button = SpinningButton(
            text=self.tr("Display Address"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=address_group,
        )
        self.display_address_button.clicked.connect(self.display_address)
        address_layout.addWidget(self.display_address_button)
        wallet_layout.addWidget(address_group)
        sign_tab = QWidget()
        sign_layout = QVBoxLayout(sign_tab)
        sign_tabs = QTabWidget(sign_tab)
        sign_layout.addWidget(sign_tabs)
        tab_widget.addTab(sign_tab, self.tr("Sign"))
        tab_widget.addTab(wallet_tab, self.tr("Wallet"))

        psbt_tab = QWidget()
        psbt_layout = QVBoxLayout(psbt_tab)
        self.psbt_text_edit = QTextEdit(psbt_tab)
        self.psbt_text_edit.setPlaceholderText(self.tr("Paste your PSBT in here"))
        psbt_layout.addWidget(self.psbt_text_edit)
        self.psbt_button = SpinningButton(
            text=self.tr("Sign PSBT"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=psbt_tab,
        )
        self.psbt_button.clicked.connect(self.sign)
        psbt_layout.addWidget(self.psbt_button)
        sign_tabs.addTab(psbt_tab, self.tr("Transaction (PSBT)"))

        message_tab = QWidget()
        message_layout = QVBoxLayout(message_tab)
        self.message_text_edit = QTextEdit(message_tab)
        self.message_text_edit.setPlaceholderText(self.tr("Paste your text to be signed"))
        message_layout.addWidget(self.message_text_edit)
        self.message_address_index_line_edit = QLineEdit(message_tab)
        self.message_address_index_line_edit.setText("m/84h/0h/0h/0/0")
        self.message_address_index_line_edit.setPlaceholderText(self.tr("Address index"))
        message_layout.addWidget(self.message_address_index_line_edit)
        self.sign_message_button = SpinningButton(
            text=self.tr("Sign Message"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=message_tab,
        )
        self.sign_message_button.clicked.connect(self.sign_message)
        message_layout.addWidget(self.sign_message_button)
        sign_tabs.addTab(message_tab, self.tr("Message"))

        device_tab = QWidget()
        device_layout = QVBoxLayout(device_tab)
        version_group = QGroupBox(self.tr("Firmware version"), device_tab)
        version_layout = QVBoxLayout(version_group)
        version_description = QLabel(
            self.tr(
                "Supported over USB: BitBox02, Coldcard, Jade, KeepKey and Trezor Model T and Safe models."
            ),
            version_group,
        )
        version_description.setWordWrap(True)
        version_layout.addWidget(version_description)
        version_buttons = QHBoxLayout()
        self.firmware_version_button = SpinningButton(
            text=self.tr("Show firmware version"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=version_group,
        )
        self.firmware_version_button.clicked.connect(self.show_firmware_version)
        version_buttons.addWidget(self.firmware_version_button)
        self.latest_firmware_button = QPushButton(self.tr("Check latest firmware"), version_group)
        self.latest_firmware_button.clicked.connect(self.show_latest_firmware)
        version_buttons.addWidget(self.latest_firmware_button)
        version_layout.addLayout(version_buttons)
        device_layout.addWidget(version_group)

        recovery_group = QGroupBox(self.tr("Recovery"), device_tab)
        recovery_layout = QVBoxLayout(recovery_group)
        recovery_description = QLabel(
            self.tr("Supported: BitBox02. The recovery words appear on the device."), recovery_group
        )
        recovery_description.setWordWrap(True)
        recovery_layout.addWidget(recovery_description)
        self.show_seed_button = SpinningButton(
            text=self.tr("Show Seed"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=recovery_group,
        )
        self.show_seed_button.clicked.connect(self.write_down_seed)
        recovery_layout.addWidget(self.show_seed_button)
        device_layout.addWidget(recovery_group)

        reset_group = QGroupBox(self.tr("Reset"), device_tab)
        reset_layout = QVBoxLayout(reset_group)
        reset_description = QLabel(self.tr("Supported: Trezor, KeepKey and BitBox02."), reset_group)
        reset_description.setWordWrap(True)
        reset_layout.addWidget(reset_description)
        self.wipe_button = SpinningButton(
            text=self.tr("Wipe Device"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=reset_group,
        )
        self.wipe_button.clicked.connect(self.wipe_device)
        reset_layout.addWidget(self.wipe_button)
        device_layout.addWidget(reset_group)

        if platform.system() == "Linux":
            system_group = QGroupBox(self.tr("System"), device_tab)
            system_layout = QVBoxLayout(system_group)
            system_description = QLabel(
                self.tr("Install Linux USB access rules for supported hardware wallets."), system_group
            )
            system_description.setWordWrap(True)
            system_layout.addWidget(system_description)
            self.udev_button = QPushButton(self.tr("Install udev rules"), system_group)
            self.udev_button.clicked.connect(self.install_udev)
            system_layout.addWidget(self.udev_button)
            device_layout.addWidget(system_group)
        experimental_checkbox = QCheckBox(self.tr("Activate experimental features"), device_tab)
        device_layout.addWidget(experimental_checkbox)
        firmware_group = QGroupBox(self.tr("Firmware (experimental)"), device_tab)
        firmware_group.setEnabled(False)
        experimental_checkbox.toggled.connect(firmware_group.setEnabled)
        firmware_layout = QVBoxLayout(firmware_group)
        firmware_description = QLabel(supported_devices_text(), firmware_group)
        firmware_description.setWordWrap(True)
        firmware_layout.addWidget(firmware_description)
        firmware_button = QPushButton(
            self.tr("Update hardware wallet firmware (experimental)"), firmware_group
        )
        firmware_button.clicked.connect(lambda: self.usb.update_firmware(self))
        firmware_layout.addWidget(firmware_button)
        device_layout.addWidget(firmware_group)
        device_layout.addStretch()
        tab_widget.addTab(device_tab, self.tr("Device"))

        self.combo_network.currentIndexChanged.connect(self.set_network)

        self.shortcut_close = QShortcut(QKeySequence("Ctrl+W"), self)
        self.shortcut_close.activated.connect(self.close)
        self.shortcut_close2 = QShortcut(QKeySequence("ESC"), self)
        self.shortcut_close2.activated.connect(self.close)

    def show_firmware_version(self) -> None:
        version = self.usb.get_firmware_version()
        if version is not None:
            QMessageBox.information(
                self,
                self.tr("Firmware version"),
                self.tr("Installed firmware version: {version}").format(version=version),
            )

    def show_latest_firmware(self) -> None:
        FirmwareModelDialog(self, self.usb.proxy_info).exec()

    def set_network(self):
        self.usb.set_network(self.combo_network.currentData())

    def set_proxy_info(self, proxy_info: ProxyInfo | None) -> None:
        self.usb.proxy_info = proxy_info

    def install_udev(self):
        self.usb.linux_cmd_install_udev_as_sudo()

    def wipe_device(self) -> bool | None:
        return self.usb.wipe_device()

    def write_down_seed(self) -> bool | None:
        return self.usb.write_down_seed()

    def display_address(self) -> str | None:
        return self.usb.display_address(address_descriptor=self.descriptor_text_edit.toPlainText())

    def sign_message(self) -> None:
        signed_message = self.usb.sign_message(
            self.message_text_edit.toPlainText(),
            self.message_address_index_line_edit.text(),
        )
        if signed_message:
            self.message_text_edit.setText(signed_message)

    def sign(self) -> None:
        try:
            psbt = bdk.Psbt(self.psbt_text_edit.toPlainText())
            self.psbt_text_edit.setText("")
            signed_psbt = self.usb.sign(psbt)
            if signed_psbt:
                self.psbt_text_edit.setText(signed_psbt.serialize())
        except Exception as e:
            QMessageBox.warning(None, "Error", str(e))
        self.psbt_button.enable_button()

    def on_button_unlock_clicked(self) -> None:
        self.usb.get_fingerprint_and_xpubs()

    def on_button_xpubs_clicked(self) -> None:
        self.xpubs_text_edit.setText("")
        account_index = self.xpub_account_index_spin_box.value()
        fingerprint_and_xpus = self.usb.get_fingerprint_and_xpubs(account_index=account_index)

        if not fingerprint_and_xpus:
            return
        device, fingerprint, xpubs = fingerprint_and_xpus

        if xpubs:
            txt = "\n".join(
                [
                    f"{str(k)}: [{k.key_origin(self.usb.network, account_index).replace('m/', f'{fingerprint}/')}]  {v}"
                    for k, v in xpubs.items()
                ]
            )

            self.xpubs_text_edit.setText(txt)
