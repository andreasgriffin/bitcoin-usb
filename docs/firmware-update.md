# Experimental USB firmware updater

This is an opt-in development feature. It is not a hardware-qualified firmware
release tool yet. Use expendable test devices and known-good recovery backups
before enabling it in a production application. Do not flash a device holding
real funds as an initial test.

## Scope

- Trezor: select the device in normal USB mode; automatically detect the installed
  edition and latest matching official release from `data.trezor.io`. Verify
  production signatures and digest. Request automatic bootloader entry with the
  official `INSTALL_UPGRADE` command after confirmation; approve on the device.
  Requires a same-vendor, fully trusted upgrade and normal/bootloader WebUSB
  identities on the same physical port. No manual bootloader fallback: unsupported
  models (including Trezor One), unknown installed versions, and required
  intermediate updates must use Trezor Suite. Fresh devices retain the legacy
  onboarding installer. Safe 7/THP automatic reboot requires physical testing.
- Jade: direct USB serial, full stable images only, existing board and firmware
  configuration preserved. Requires compressed and final hashes. The device
  enforces secure boot; the metadata hash is not independent authentication.
  Authentication may contact Blockstream's PIN server if the Jade is locked.
- BitBox02 and BitBox02 Nova: main firmware for Bitcoin-only and Multi editions. Automatically select
  the latest matching stable firmware asset from the official GitHub release list
  (most recent 100 releases), and verify its GitHub-provided SHA-256. The digest
  is not independent signature authentication. Container edition and monotonic
  signing/firmware counters are checked before erase; the device validates signatures.
  Nova radio firmware, recovery from bootloader-only state and
  unsigned/development images are outside scope. Use the BitBoxApp for those.
- No BLE, downgrades, beta images, delta updates, automatic intermediate updates,
  automatic background downloads, or unattended flashing. Some legitimate vendor
  images may be refused by the conservative validation rules.

Connect only one device from the manufacturer being updated and keep it connected.
Other manufacturers' wallets do not block the update. The checks cannot prevent a
device from being swapped during a reboot; BitBox02 has no device identifier that
survives bootloader transitions. For Jade, other devices with matching USB serial
adapter IDs can be detected as potential Jades. The shared lock excludes ordinary
`USBDevice` operations in this process, not other applications or independent USB
enumeration. Close other wallet software.

## Integration

`python demo.py` → Device → Activate experimental features → Firmware (experimental) → select the connected USB device. The same
`DeviceDialog` used for xpub operations is reused, with Bluetooth and emulators
excluded. The dialog displays the current and latest stable firmware versions
and asks for one explicit upgrade confirmation. No manufacturer, edition, version,
file or hash input is needed. Already-current devices show an informational message.
Other Qt applications can use:

```python
usb_gui.update_firmware(parent_widget)
```

Returns `True` only if the device reports the expected version after the update.
A failure after erase/write is an **unconfirmed** installation, not evidence
that nothing was written. Follow vendor recovery instructions instead of retrying
blindly. Do not disconnect during flash. If automatic Trezor reboot or version
verification cannot be confirmed, check the device using Trezor Suite.

The existing Trezor onboarding flow is preserved: `USBDevice._init_client()`
invokes `device_scripts/trezor_firmware.py` through `run_script()` when a Trezor
is found in bootloader mode, including factory-new devices. The existing USB
connection is closed first. The legacy helper does not verify the installed
version; reconnect the device before continuing. The explicit update dialog
remains available separately and verifies the installed version.

## Developer validation checklist

Run `python -m pytest -q tests/test_firmware_update.py` and the full test suite.
Test the legacy Trezor bootloader initialization path as well.
Confirm the exact versions in `poetry.lock` expose the inspected APIs (trezorlib
0.20.x, Jade pinned revision, HWI vendored BitBox02 bootloader); no new direct
requirements were added. Test packaged/frozen builds and USB permissions.

For each model/edition on Linux, Windows, macOS:

- Prepare without changing firmware; cancel the confirmation, check no erase.
- Reject no device, multiple devices of the selected vendor, wrong model/edition, non-stable or older
  version, corrupt downloads, interrupted downloads and missing hashes.
- Approve update on device; verify progress, automatic restart, expected version,
  recovery backup still valid, fingerprint and signing functionality unchanged.
- Decline device confirmation; disconnect before flash; check error handling.
- Use dedicated expendable development devices for interrupted-write and
  vendor recovery testing. Never interrupt a real-wallet flash deliberately.
- Test other signing calls against the shared lock and check that failures close
  handles and release locks. Check macOS responsiveness and Qt modal behavior.
- Test Safe 7, supported Trezor Core models, both Jade generations/board variants,
  and both editions of BitBox02 and Nova independently before advertising support.
  Confirm that Trezor One is refused by the explicit updater.

Reference implementations inspected:

- https://github.com/trezor/trezor-firmware/blob/python/v0.20.2/python/src/trezorlib/cli/firmware.py
- https://github.com/Blockstream/Jade/blob/master/update_jade_fw.py
- https://github.com/BitBoxSwiss/bitbox02-firmware/blob/master/py/load_firmware.py
- https://github.com/bitcoin-core/HWI/blob/master/hwilib/devices/bitbox02_lib/bitbox02/bootloader.py
