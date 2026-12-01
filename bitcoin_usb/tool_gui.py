import platform

import bdkpython as bdk
from bitcoin_safe_lib.async_tools.loop_in_thread import LoopInThread
from bitcoin_safe_lib.gui.qt.spinning_button import SpinningButton
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QComboBox,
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

from bitcoin_usb.usb_gui import USBGui


class ToolGui(QMainWindow):
    def __init__(self, network: bdk.Network, loop_in_thread: LoopInThread):
        super().__init__()
        self.setWindowTitle(self.tr("USB Signer Tools"))
        self.usb = USBGui(network=network, loop_in_thread=loop_in_thread)

        main_widget = QWidget()
        main_widget_layout = QVBoxLayout(main_widget)
        self.setCentralWidget(main_widget)

        self.combo_network = QComboBox(self)
        for n in bdk.Network:
            self.combo_network.addItem(n.name, userData=n)
        self.combo_network.setCurrentText(network.name)
        main_widget_layout.addWidget(self.combo_network)

        # Create a tab widget and set it as the central widget
        tab_widget = QTabWidget(self)
        main_widget_layout.addWidget(tab_widget)

        # Tab 0: Unlock
        unlock_tab = QWidget()
        unlock_layout = QVBoxLayout(unlock_tab)
        button = SpinningButton(
            text=self.tr("Unlock Devices"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=unlock_tab,
        )
        button.clicked.connect(self.on_button_unlock_clicked)
        unlock_layout.addWidget(button)
        tab_widget.addTab(unlock_tab, self.tr("Unlock"))

        # Tab 1: XPUBs
        xpubs_tab = QWidget()
        xpubs_layout = QVBoxLayout(xpubs_tab)
        self.xpub_account_index_spin_box = QSpinBox(xpubs_tab)
        self.xpub_account_index_spin_box.setMinimum(0)
        self.xpub_account_index_spin_box.setValue(0)
        self.xpub_account_index_spin_box.setPrefix(self.tr("Account index: "))
        xpubs_layout.addWidget(self.xpub_account_index_spin_box)
        self.button = SpinningButton(
            text=self.tr("Get xpubs"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=xpubs_tab,
        )
        self.button.clicked.connect(self.on_button_xpubs_clicked)
        xpubs_layout.addWidget(self.button)
        self.xpubs_text_edit = QTextEdit(xpubs_tab)
        self.xpubs_text_edit.setReadOnly(True)
        xpubs_layout.addWidget(self.xpubs_text_edit)
        tab_widget.addTab(xpubs_tab, self.tr("XPUBs"))

        # Tab 2: PSBT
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
        tab_widget.addTab(psbt_tab, self.tr("PSBT"))

        # Tab 3: Message Signing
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
        tab_widget.addTab(message_tab, self.tr("Sign Message"))

        # Tab 4: Show Address
        address_tab = QWidget()
        address_tab_layout = QVBoxLayout(address_tab)
        self.descriptor_text_edit = QTextEdit(address_tab)
        self.descriptor_text_edit.setPlaceholderText(
            self.tr("Paste your address descriptor, .e.g. wpkh([fingerprint/84'/0'/0']xpub/0/0)")
        )
        address_tab_layout.addWidget(self.descriptor_text_edit)
        self.display_address_button = SpinningButton(
            text=self.tr("Display Address"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=address_tab,
        )
        self.display_address_button.clicked.connect(self.display_address)
        address_tab_layout.addWidget(self.display_address_button)
        tab_widget.addTab(address_tab, self.tr("Display Address"))

        # Tab 5: Wipe device
        wipe_tab = QWidget()
        wipe_tab_layout = QVBoxLayout(wipe_tab)
        self.wipe_button = SpinningButton(
            text=self.tr("Wipe Device"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=wipe_tab,
        )
        self.wipe_button.clicked.connect(self.wipe_device)
        wipe_tab_layout.addWidget(self.wipe_button)
        tab_widget.addTab(wipe_tab, self.tr("Wipe Device"))

        # Tab 6: Show seed
        show_seed_tab = QWidget()
        show_seed_tab_layout = QVBoxLayout(show_seed_tab)
        self.show_seed_button = SpinningButton(
            text=self.tr("Show Seed"),
            signal_stop_spinning=self.usb.signal_end_hwi_blocker,
            parent=show_seed_tab,
        )
        self.show_seed_button.clicked.connect(self.write_down_seed)
        show_seed_tab_layout.addWidget(self.show_seed_button)
        tab_widget.addTab(show_seed_tab, self.tr("Show Seed"))

        firmware_tab = QWidget()
        firmware_layout = QVBoxLayout(firmware_tab)
        firmware_button = QPushButton(self.tr("Update hardware wallet firmware"), firmware_tab)
        firmware_button.clicked.connect(lambda: self.usb.update_firmware(self))
        firmware_layout.addWidget(firmware_button)
        tab_widget.addTab(firmware_tab, self.tr("Firmware Update"))

        # Tab 7: udev
        if platform.system() == "Linux":
            udev_tab = QWidget()
            udev_tab_layout = QVBoxLayout(udev_tab)
            self.udev_button = QPushButton(self.tr("Install udev rules"), udev_tab)
            self.udev_button.clicked.connect(self.install_udev)
            udev_tab_layout.addWidget(self.udev_button)
            tab_widget.addTab(udev_tab, ("udev"))

        # Initialize the network selection

        self.combo_network.currentIndexChanged.connect(self.set_network)

        self.shortcut_close = QShortcut(QKeySequence("Ctrl+W"), self)
        self.shortcut_close.activated.connect(self.close)
        self.shortcut_close2 = QShortcut(QKeySequence("ESC"), self)
        self.shortcut_close2.activated.connect(self.close)

    def set_network(self):
        self.usb.set_network(self.combo_network.currentData())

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
