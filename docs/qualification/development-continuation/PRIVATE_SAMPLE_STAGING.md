# Stage the two owner-held samples locally

Use a local Linux terminal on an approved machine, in a home directory that does
not sync to cloud storage. On Windows, use a local WSL Linux home directory if it
is within the approved storage scope. The commands assume the files are in
`$HOME/Downloads`. Change that path if your browser saved them elsewhere. Run
this from outside the Git checkout.

Nasdaq and LOBSTER permission was reported by the owner and the original emails
are unavailable. Keep the files and any receipts private. Confirm that your
local copy and inspection are within the applicable vendor terms. Leave cloud
processing, record retention beyond the approved period and public derivative
reporting disabled while their scope is unresolved. The [Nasdaq sample
listing](https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/), [LOBSTER sample
page](https://php.lobsterdata.com/info/DataSamples.php) and [LOBSTER published
terms](https://php.lobsterdata.com/termsAndConditions.php) describe the sources.

## Copy and pin

```bash
umask 077
private="$HOME/gig-private-samples"
install -d -m 700 "$private"
ls -lh "$HOME/Downloads/12302019.NASDAQ_ITCH50.gz" \
  "$HOME/Downloads/LOBSTER_SampleFile_AAPL_2012-06-21_5.zip"
df -h "$HOME"
```

The Nasdaq publisher lists exactly **3,524,013,057 bytes** (about **3.28 GiB**).
Staging it makes a second copy. Allow at least **4 GiB plus the size reported for
your LOBSTER ZIP**, beyond space already used by the Downloads copies. No decoded
Nasdaq file is created by staging. If a later approved reference tool requires
full decompression, budget at least **15 GiB of additional free space before
starting that separate analysis**, with extra space for any reference tables.
The current LOBSTER archive inspector caps compressed input at 32 MiB and total
expanded content at 128 MiB. Leave at least 200 MiB beyond the ZIP for a later
inspection and optional extract. The current staging procedure leaves the ZIP
closed apart from reading its bytes to hash it.

Run the following in Bash. The subshell refuses to replace existing copies or
receipts. A failure leaves any successfully copied file in place.

```bash
(
  set -e
  set -o noclobber
  cd "$private"
  for name in 12302019.NASDAQ_ITCH50.gz LOBSTER_SampleFile_AAPL_2012-06-21_5.zip; do
    cat "$HOME/Downloads/$name" > "$name"
    sha256sum -- "$name" > "$name.sha256"
    sha256sum --check -- "$name.sha256"
  done
  stat -c '%n %s bytes %a' -- *.gz *.zip
)
```

Expect two `OK` lines, mode `600` for both samples, and exactly
`3524013057` bytes for the Nasdaq file. Each `.sha256` file contains the
fingerprint of the local bytes. Preserve these receipts beside the local copies.
A locally generated hash establishes reproducible file identity. The separately
listed Nasdaq MD5 sidecar returned HTTP 404 during the source check.

If you already have the current GIG Python package installed in a local
environment, run the Nasdaq-specific receipt command from the checkout. Replace
the permission reference with a short identifier from your private record.

```bash
python scripts/fingerprint_nasdaq_itch_sample.py \
  "$HOME/gig-private-samples/12302019.NASDAQ_ITCH50.gz" \
  --permission-reference 'local-permission-record' \
  --expected-sha256 "$(cut -d ' ' -f 1 "$HOME/gig-private-samples/12302019.NASDAQ_ITCH50.gz.sha256")" \
  --receipt "$HOME/gig-private-samples/nasdaq-fingerprint.json"
```

Expect `Private sample fingerprint written.` The receipt records the archive
hash, size and scope reference. It reports `decoded: false` and
`full_l3_complete: false`. The existing LOBSTER observed inspection and analysis
commands require a separately approved processing manifest and exact hashes.
Stop after staging while that scope remains unresolved. Leave
`cloud_processing_approved` false.

## Independent Nasdaq comparisons

A zero-cost candidate for **independent software comparison** is
[itch-book](https://github.com/groovg/itch-book/tree/b502b002abf650760b79c010b3ae3a8f82896ae8),
an MIT-licensed implementation whose project reports running against the same
Nasdaq main-market sample. The linked revision was the public repository HEAD
when checked. Before using it, review its source and validate it on small
authored fixtures. Run it
locally on the same pinned bytes. Compare per-symbol and per-boundary order IDs,
FIFO priority, side, price and remaining quantity where exported. Compare
separately the message counts, trades, and top/depth snapshots. Keep mismatches
and the tools' exact assumptions in a private receipt. No candidate comparison
was run in this checkpoint.

[Nasdaq ITCH 5.0](https://www.nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQTVITCHSpecification_5.0.pdf)
provides documented event semantics and internal checks. An independent decoder
shares any omissions in the input. Official top-of-book, closing prices,
aggregate snapshots, a different venue's sample or a different date cannot
supply complete same-session order identities. I found no verified zero-cost
exchange-certified matching reference or initial-order snapshot for this file.

## Prepare source configuration without opening a feed

Keep credentials in the existing Codespaces Secrets and prepare permission
references in the private runtime configuration. These are separate from the
two local file receipts. Leave enable flags unset while scope is unresolved.

| Source | Existing gate and configuration |
| --- | --- |
| SEC EDGAR | `GIG_SEC_ENABLED`, `GIG_SEC_POLICY_REVIEWED` and an identifying `GIG_SEC_USER_AGENT`. Original XBRL filing ingestion separately requires `GIG_SEC_XBRL_INGEST_ENABLED` and `GIG_SEC_XBRL_PERMISSION_REFERENCE`. Checkpoint retention is separately approved. [EDGAR fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) |
| Nasdaq Trader listings | `GIG_DIRECTORY_USE_APPROVED` and `GIG_DIRECTORY_PERMISSION_REFERENCE` cover the two official directory responses. Directory identity carries no trading or feed entitlement. [Directory definitions](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs) |
| Alpaca IEX | The owner confirmed `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` in Codespaces Secrets. The server checks `GIG_ALPACA_ENABLED`, `GIG_ALPACA_PROTOCOL_REVIEWED`, `GIG_ALPACA_PRIVATE_DISPLAY_APPROVED`, `GIG_ALPACA_CLOUD_PROCESSING_APPROVED`, `GIG_ALPACA_NO_COST_CONFIRMED` and `GIG_ALPACA_PERMISSION_REFERENCE`. Streaming also checks `GIG_ALPACA_LIVE_ENABLED`. [Setup](../../product/ALPACA_RESEARCH_DATA_SETUP.md) |
| Kraken and Coinbase | Kraken uses `GIG_LIVE_` and Coinbase `GIG_COINBASE_` for `ENABLED`, `PROTOCOL_REVIEWED`, `PRIVATE_DISPLAY_APPROVED`, `CLOUD_PROCESSING_APPROVED` and `PERMISSION_REFERENCE`. Kraken recording also requires separate retention approval and an explicit recording enable. [Provider operation](../../LIVE_PROVIDER_OPERATIONS.md) · [Coinbase market-data terms](https://www.coinbase.com/legal/market_data) |
