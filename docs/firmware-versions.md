# Latest firmware versions

`ToolGui` → Device → Check latest firmware can look up a release without
connecting a signer. Choose the vendor and model, then the hardware revision and
firmware edition or Jade configuration when applicable. Ambiguous revisions
must be selected explicitly. Ledger models direct users to Ledger Wallet and
Ledger's release notes; their dynamic support site does not expose a reliable
version feed to this library.

Applications can use the shared signer identities and lookup directly:

```python
from bitcoin_usb.firmware.latest import latest_version
from bitcoin_usb.signer_models import SignerModels

release = latest_version(SignerModels.trezor5.id, "bitcoin-only", proxy_info=proxy_info)
# Safe 3 has multiple hardware revisions and needs an explicit choice.
release = latest_version(
    SignerModels.trezor3.id, "bitcoin-only", proxy_info=proxy_info, revision="trezor-safe-3-rev-b"
)
print(release.version, release.source_url)
```

`source_url` links to an official firmware download, update, or release page.
Jade Plus has a dedicated download page; other Jade models use Blockstream's
web updater. Trezor links to the firmware files for the selected hardware
revision, and BitBox links to the selected release.

`SignerModels` provides stable signer IDs, brand names, display names and the
available firmware revisions. The signer IDs are shared with Bitcoin Safe and
are distinct from vendor release-stream revision IDs. Keystone is a broad
signer category; Keystone 3 is the only supported firmware revision, so verify
that it matches your device.

Supported sources are Trezor's release metadata (including both Safe 3 hardware
revisions), Blockstream's board/configuration-specific Jade index, BitBox's
model/edition release assets, COLDCARD's current standard Mk4/Mk5 and Q
releases, and official GitHub releases for Passport Core, Passport Prime,
Keystone 3, Specter DIY / Shield, SeedSigner, Goldfish, Krux, MetroVault and Keycard Shell.
Jade requires the exact configuration (`noradio` or `ble`); the Trezor and
BitBox editions are `multi` and `bitcoin-only`. Keystone 3 additionally supports
`cypherpunk`, and only releases listing a checksum for the requested edition
are considered. Keycard Shell's editions are selected from published firmware
assets. Single-stream models use the default `multi` edition; unsupported editions
are rejected before any network request. Passport Core, Specter DIY, SeedSigner, Goldfish, Krux and MetroVault releases
must include the corresponding firmware asset. Passport Prime publishes some
releases outside GitHub, so those releases do not require a GitHub asset. GitHub
results cover the latest 100 releases. When metadata cannot be interpreted, the
lookup raises an error instead of returning a guessed version.

The result is vendor-advertised information, not proof that a release is
applicable to a particular device or can be installed directly. Vendors may
require intermediate updates, and network metadata can be unavailable or stale.
Follow the vendor's instructions and verify firmware independently before
installing. This lookup does not download or install firmware. The experimental
USB updater's existing validation and confirmation remain separate.

## Checking action availability

Applications can query supported signer model IDs without a USB device or network access:

```python
from bitcoin_usb.firmware.capabilities import FirmwareAction, supported_model_ids
from bitcoin_usb.signer_models import SignerModels

if SignerModels.bitbox02.id in supported_model_ids(FirmwareAction.UPDATE):
    print("USB firmware updating is implemented")
```

The actions are `INSTALLED_VERSION`, `LATEST_VERSION`, and `UPDATE`. The
function returns a set of stable IDs from `SignerModels`; each ID identifies the
manufacturer and model. A model is included if at least one revision and
edition is supported, even when those details are unknown. The connected device
identifies its revision and edition for a USB update. The latest-version lookup
requires an explicit revision for ambiguous models, and a valid edition or
Jade configuration; see the examples above. Ledger models are excluded from
latest-version support because they require a manual vendor check. Some USB
readers, such as KeepKey and Digital BitBox, have no `SignerModels` ID and cannot
be queried through this model-based API.

The set describes what the library implements, not a guarantee that an
operation will succeed. A particular revision or edition may be unsupported,
a USB device may be disconnected or in an incompatible mode, or a device may
require an intermediate update. Vendor metadata and networks can also fail.
Callers should still handle operational errors. USB updates are experimental
and subject to the restrictions in [the update guide](firmware-update.md).
