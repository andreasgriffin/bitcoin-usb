# Latest firmware versions

`ToolGui` → Device → Check latest available firmware can look up a release
without connecting a signer. Select its exact model and, when prompted, its
installed edition or Jade configuration. The installed-version button remains
a separate USB operation. Ledger models direct users to Ledger Wallet and
Ledger's release notes; their dynamic support site does not expose a reliable
version feed to this library.

Applications can use the independent lookup directly:

```python
from bitcoin_usb.firmware.latest import latest_version

release = latest_version("trezor-safe-5", "bitcoin-only", proxy_info=proxy_info)
print(release.version, release.source_url)
```

`SUPPORTED_MODELS` contains the machine-readable identifiers. Supported sources
are Trezor's release metadata (including both Safe 3 hardware revisions),
Blockstream's board/configuration-specific Jade index, BitBox's model/edition
release assets, COLDCARD's current standard Mk4/Mk5 and Q releases, and official
GitHub releases for Passport Core, Passport Prime, Keystone 3, Specter DIY /
Shield, SeedSigner, Krux, MetroVault and Keycard Shell. Jade requires the exact
configuration (`noradio` or `ble`); the Trezor and BitBox editions are `multi`
and `bitcoin-only`. Keystone 3 additionally supports `cypherpunk`, and only
releases listing a checksum for the requested edition are considered. Keycard
Shell's editions are selected from published firmware assets. Other GitHub
models use their single release stream. GitHub results cover the latest 100
releases. When metadata cannot be interpreted, the lookup raises an error
instead of returning a guessed version.

The result is vendor-advertised information, not proof that a release is
applicable to a particular device or can be installed directly. Vendors may
require intermediate updates, and network metadata can be unavailable or stale.
Follow the vendor's instructions and verify firmware independently before
installing. This lookup does not download or install firmware. The experimental
USB updater's existing validation and confirmation remain separate.
