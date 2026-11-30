# Stage, validate and replay the two owner-held samples locally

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

## 1. Copy and pin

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

## 2. Run authored checks first

Start from the GIG checkout with a local GCC or Clang toolchain, CMake, Ninja and
Python. The following commands use only authored fixtures.

```bash
cmake --preset debug
cmake --build --preset debug --target gig_itch_l3_reference_driver gig_lobster_validate
python3 scripts/check_itch_l3_reference.py build/debug/gig_itch_l3_reference_driver
python3 tests/test_lobster_workflow.py build/debug/gig_lobster_validate
```

## 3. Validate and replay Nasdaq on the approved local machine

The current GIG source-recovery APIs operate on bounded admitted artifacts
(container cap 32 MiB). The full 3.28 GiB archive is outside that cap. For a
smaller, separately pinned source and matching checkpoint, see
`python3 scripts/manage_itch_session.py --help`. A prefix or selected member
does not represent a complete exchange session.

A zero-cost **independent software comparison** candidate is
[itch-book](https://github.com/groovg/itch-book/tree/b502b002abf650760b79c010b3ae3a8f82896ae8).
The revision passed the five upstream authored parser, streaming, book,
steady-state and differential tests on GCC 14.2/Linux using the repository's
hash-pinned fixed-decimal dependency. A separate directed wire fixture built with
GIG’s authored ITCH fixture encoder independently checked the reference
library’s reconstruction. Nine frames opened the session, defined one symbol,
added bids 11 and 12 at 10000 with quantities 10 and 20, added ask 30 at 10200
with quantity 9, executed 3 from 11, canceled 4 from 12, replaced 11 with
order 13 at 10000 and quantity 5, and closed the session. The reference produced
bid quantity 21, ask quantity 9, FIFO 12 then 13, and zero missing, duplicate,
rejected or clamped references. Fixture SHA-256
`5ab52ccd557f932a4f6736a30ec825dd91df3ee9df5290ec4891e73a94caeeb2`.
These checks establish bounded software behavior. No observed comparison was run.

To reproduce those checks, clone into a directory outside the repository, then
configure and build. Git and the initial CMake configure fetch public source
code and a pinned dependency. They do not require either sample.

```bash
private="$HOME/gig-private-samples"
reference="$private/itch-book-src"
git clone https://github.com/groovg/itch-book.git "$reference"
git -C "$reference" checkout --detach b502b002abf650760b79c010b3ae3a8f82896ae8
cmake -S "$reference" -B "$reference/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$reference/build" --target parse_test stream_test book_test steady_state_test differential_test itch-replay
ctest --test-dir "$reference/build" --output-on-failure
```

Only after confirming local-processing permission, reviewing the tool and
checking available storage, run from the GIG checkout on the approved machine.
This first checks gzip integrity and hashes the decoded bytes without creating
a decoded file. The check is capped at 12 GiB of decoded bytes. It does not
validate ITCH messages or establish exchange completeness.

```bash
private="$HOME/gig-private-samples"
archive="$private/12302019.NASDAQ_ITCH50.gz"
python scripts/fingerprint_nasdaq_itch_sample.py "$archive" \
  --permission-reference 'local-permission-record' \
  --expected-sha256 "$(cut -d ' ' -f 1 "$archive.sha256")" \
  --verify-gzip --receipt "$private/nasdaq-gzip-integrity.json"
```

The independent replay below requires a new private decoded file. Keep the
decoded copy and the candidate's private summary only for the approved period.
Build GIG's bounded structural scanner from the checkout first with
`cmake --build --preset debug --target gig_itch_frame_scan`. Capture its
absolute path there with `scanner="$PWD/build/debug/gig_itch_frame_scan"`.
Capture the comparison script path with `compare="$PWD/scripts/compare_itch_frame_counts.py"`.
The scanner checks framing, the final End of Messages event, and the decoded
digest. Its aggregate counts support comparisons with independent software.

```bash
(
  set -e
  set -o noclobber
  umask 077
  cd "$private"
  sha256sum --check 12302019.NASDAQ_ITCH50.gz.sha256
  gzip -dc -- 12302019.NASDAQ_ITCH50.gz > nasdaq.raw.itch
  sha256sum -- nasdaq.raw.itch > nasdaq.raw.itch.sha256
  python3 - <<'PY'
import json
from pathlib import Path
receipt = json.loads(Path('nasdaq-gzip-integrity.json').read_text())
decoded = Path('nasdaq.raw.itch')
digest = Path('nasdaq.raw.itch.sha256').read_text().split()[0]
if (receipt['decoded_sha256'] != digest or receipt['decoded_bytes'] != decoded.stat().st_size):
    raise SystemExit('Decoded file does not match the verified private receipt.')
PY
  "$scanner" "$(cut -d ' ' -f 1 nasdaq.raw.itch.sha256)" \
    < nasdaq.raw.itch > gig-itch-frame-receipt.json
  "$reference/build/itch-replay" nasdaq.raw.itch > itch-book-counts.txt
  python3 "$compare" gig-itch-frame-receipt.json itch-book-counts.txt \
    --decoded-sha256 "$(cut -d ' ' -f 1 nasdaq.raw.itch.sha256)" > itch-count-comparison.json
  "$reference/build/itch-replay" nasdaq.raw.itch --book > itch-book-summary.txt
)
```

The CLI summary exposes counts and selected top-of-book data. To compare full
order-level state, use separately reviewed per-symbol, per-boundary exports and
compare order IDs, FIFO priority, side, price and remaining quantity. Preserve
the archive and decoded hashes, both tool revisions, event boundaries, exact
limits and mismatches in a private receipt. Failed decode or replay leaves any
partial output private and must not be counted as a successful run.

[Nasdaq ITCH 5.0](https://www.nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQTVITCHSpecification_5.0.pdf)
provides documented event semantics and internal checks. An independent decoder
shares any omissions in the input. Official top-of-book, closing prices,
aggregate snapshots, a different venue's sample or a different date cannot
supply complete same-session order identities. I found no verified zero-cost
exchange-certified matching reference or initial-order snapshot for this file.

## 4. Validate and replay LOBSTER after the applicable processing gate clears

Use `gig.lobster.local_run.v1` and pass `--local-only` on the approved
local machine. In the manifest's permission object, set
`local_processing_approved: true` only within the permitted provider scope,
and keep `cloud_processing_approved` and `derivative_reporting_approved` false.
The CLI refuses the local contract in known hosted environments. The operator
must still verify that the machine and storage are local. The owner authorized
local research subject to provider terms and reported prior provider permission.
There is no written cloud permission on record. Existing cloud manifests retain
their separate permission gate.

Once the documented processing gate is satisfied, list the ZIP member names
locally with `unzip -Z1 "$archive"`. Use the exact message and order-book CSV
names shown. Stream the individual members into SHA-256 without extracting
them. Run these lines in Bash and replace the example member names and private
permission reference before use.

```bash
(
  set -e -o pipefail -o noclobber
  umask 077
  private="$HOME/gig-private-samples"
  archive="$private/LOBSTER_SampleFile_AAPL_2012-06-21_5.zip"
  (cd "$private" && sha256sum --check --status "${archive##*/}.sha256")
  message_sha=$(unzip -p "$archive" 'EXACT_MESSAGE_FILE.csv' | sha256sum | cut -d ' ' -f 1)
  reference_sha=$(unzip -p "$archive" 'EXACT_REFERENCE_FILE.csv' | sha256sum | cut -d ' ' -f 1)
  cat > "$private/lobster-manifest.json" <<JSON
{"schema":"gig.lobster.local_run.v1","origin":"observed","dataset":"LOBSTER_AAPL_2012-06-21_5","session":"2012-06-21","instrument":{"symbol":"AAPL","native_id":1,"venue_id":1},"initialization":"unknown","message_sha256":"$message_sha","reference_sha256":"$reference_sha","permission":{"scope":"private-research","evidence_reference":"local-permission-record","local_processing_approved":true,"cloud_processing_approved":false,"derivative_reporting_approved":false}}
JSON
)
```

From the GIG checkout, with `umask 077`, run:

```bash
private="$HOME/gig-private-samples"
archive="$private/LOBSTER_SampleFile_AAPL_2012-06-21_5.zip"
python3 scripts/lobster_archive.py "$private/lobster-manifest.json" "$archive" \
  --sha256 "$(cut -d ' ' -f 1 "$archive.sha256")" \
  --local-only --extract-to "$private/lobster-extracted" \
  --report "$private/lobster-inventory.json"
```

After `INTEGRITY_VERIFIED`, read the exact `validation_pair.messages` and
`validation_pair.reference` names from the private inventory. Substitute those
names below and retain the results privately.

```bash
python3 scripts/run_lobster_validation.py "$private/lobster-manifest.json" \
  "$private/lobster-extracted/EXACT_MESSAGE_FILE.csv" \
  "$private/lobster-extracted/EXACT_REFERENCE_FILE.csv" \
  --local-only --driver build/debug/gig_lobster_validate \
  --output "$private/lobster-analysis.json"
```

The expected status is `ANALYZED_WITH_UNKNOWN_INITIAL_STATE`. Review row
alignment, mismatches, and each metric's eligible denominator. The five-level
reference and the partial-observation analysis yield `full_l3_complete: false`.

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

## Run the consolidated validator after staging

From the GIG checkout on the approved local machine, replace
`local-permission-record` with the identifier for your private provider-use
record. Use the current GIG Python environment for Nasdaq. The output paths
must be new. To include the independent count comparison, append
`--reference /absolute/path/to/itch-replay --reference-sha256 SHA256` to the
Nasdaq command. Replace `SHA256` with the checksum from `sha256sum` after
building and verifying the pinned reference revision above.

```bash
private="$HOME/gig-private-samples"
cmake --preset debug
cmake --build --preset debug --target gig_itch_frame_scan gig_lobster_validate
python3 scripts/local_market_validation.py nasdaq \
  --private-directory "$private" --result-directory "$private/nasdaq-run-1" \
  --driver build/debug/gig_itch_frame_scan \
  --permission-reference local-permission-record --confirm-local-processing
python3 scripts/local_market_validation.py lobster \
  --private-directory "$private" --result-directory "$private/lobster-run-1" \
  --driver build/debug/gig_lobster_validate \
  --permission-reference local-permission-record --confirm-local-processing
```

The Nasdaq workflow retains the decoded file for comparison. The LOBSTER
workflow builds the local-only manifest and validates the exact archive and
member hashes before running the native driver. It leaves cloud processing
and derivative reporting disabled.

For a selected-stock Nasdaq replay, append `--stock-locate N`, using the
locate from that file's Stock Directory. To compare at an exact prefix, also
append `--frame-count N`, the number of frames from the beginning of the file.
The scanner still verifies the full source pin and reports only a SHA-256 of
the selected active orders. Its digest input is one row per active order, sorted
by numeric order reference, with comma-separated reference, wire side, Price(4),
remaining shares and zero-based priority frame ordinal. Each row ends with LF.
The mode assumes an empty selected book at the supplied Start of Messages and
does not certify that initialization against another source. The independent
`--reference` option still compares frame counts only.

Use `--all-locates` instead of `--stock-locate` to reconstruct all supplied
locates in one pass. The shared limits are 8 million active orders and a 1 GiB
tracked allocation budget. That digest adds the locate as the first field of
each row. For independent order-level comparison, use `--compare-orders`
with `--stock-locate` or `--all-locates` and, optionally, `--frame-count`. A separate Python
parser hashes the input and reconstructs the same selected order identities,
prices, quantities and FIFO ordinals. The private comparison receipt records
agreement or disagreement. The extra full-file pass can take substantially
longer than native replay.

### Save and resume the whole-market book on Linux or macOS

Use the verified **decoded** file and decoded SHA-256 from the private Nasdaq
workflow. Keep the checkpoint and its receipt inside the same private local
directory. The checkpoint contains order-level state.

```bash
umask 077
"$SCAN" "$DECODED_SHA256" --all-locates --save "$PRIVATE/market.state" 5000000 \
  < "$DECODED" > "$PRIVATE/market-saved.json"
# Set CHECKPOINT_SHA256 to the checkpoint_sha256 value in market-saved.json.
"$SCAN" "$DECODED_SHA256" --all-locates --resume "$PRIVATE/market.state" "$CHECKPOINT_SHA256" \
  < "$DECODED" > "$PRIVATE/market-resumed.json"
```

Use `--save-prefix` instead of `--save` to publish at the frame boundary
without waiting for EOF. Keep its separate receipt and use the same resume
command. A prefix receipt explicitly marks the full source unverified. On
resume, the scanner checks the exact consumed prefix bytes before applying the
suffix, then requires the pinned whole-source SHA-256 before releasing a
final receipt.

The save command reads through EOF and checks the source hash before publishing
the requested frame's state. The source must supply a valid stock directory
by that frame, and the checkpoint path must be unused. On restart the scanner
hashes and frames the whole file again while applying book mutations only after
the restored frame. Compare the resumed `market_book` and `market_book_frame_count`
with an uninterrupted whole-market scan. If interrupted before publication,
repeat the save with the same destination. A process killed during publication
can leave a private staging directory. A published file without a retained pin
should be replaced by a new save at a new path.

## Configure the SEC contact and check existing Alpaca secrets

Open this repository's approved Codespace on GitHub. Use its own terminal,
where GitHub injects the existing repository-authorized Codespaces Secrets.
Stop and reopen the Codespace if its secret assignment changed. Check presence
without printing either value:

```bash
if [ -n "${ALPACA_API_KEY_ID:-}" ] && [ -n "${ALPACA_API_SECRET_KEY:-}" ]; then
  echo 'Alpaca key pair present'
else
  echo 'Alpaca key pair unavailable in this terminal'
fi
```

If unavailable, confirm repository access for the existing entries under
GitHub **Settings → Codespaces → Secrets**. Keep their values in that store.
Provider flags remain governed by the individual gates in the table above.

From the checkout in the approved runtime, enter your real project or
organization name and monitored contact email when prompted:

```bash
read -r -p 'SEC identifying user agent (project-name contact-email): ' GIG_SEC_USER_AGENT
export GIG_SEC_USER_AGENT
export GIG_SEC_POLICY_REVIEWED=1
export GIG_SEC_ENABLED=1
python3 - <<'PY'
import os
from terminal.stocks.sec_config import readiness
print('SEC configuration ready' if readiness(os.environ)['ready'] else 'Check SEC name, email and flags')
PY
```

The command checks configuration locally. Repeat the environment settings when
opening a new terminal. The contact is separate from Alpaca credentials.

After both SEC and Nasdaq Trader directory gates are configured in the approved
runtime, run their read-only reconciliation without starting a server:

```bash
umask 077
install -d -m 700 "$HOME/gig-private-listing"
python3 scripts/reconcile_listing_sources.py --confirm-private-observation \
  --receipt "$HOME/gig-private-listing/listing-reconciliation-1.json"
```

This command contacts the official sources. It requires a new receipt filename
and records each source identity and the exact-ticker overlap. Overlap alone
establishes neither security equivalence nor feed entitlement.

## Android / Termux preparation

Use an ARM64 Android device with an approved Termux installation. Keep the
checkout, copied files, pins and receipts under Termux's private home. Shared
Android storage can be used to locate the original downloads, subject to the
device permissions, but does not provide the owner-only modes required by GIG.
Copy into the private directory using the staging commands above and adjust the
Downloads path for your device.

Install the local build tools using your existing Termux package repository:

```bash
pkg install clang cmake ninja python git coreutils
cmake -S . -B build/termux -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DGIG_BUILD_PYTHON=OFF -DGIG_BUILD_ITCH_STREAMING=OFF -DBUILD_TESTING=ON
cmake --build build/termux --target gig_itch_frame_scan gig_lobster_validate
ctest --test-dir build/termux -R itch.full_file_frame_scan --output-on-failure
```

In the consolidated validation commands, use the executables under
`build/termux` and set `private="$(realpath "$HOME")/gig-private-samples"`
to avoid aliases in Android's home path. Both workflows use the Python standard library plus their
native executable. For the full Nasdaq scan, check free space for the decoded
file and keep the phone awake while it runs. The independent executable must
be built separately for the device before supplying its pin.

The same core-only Clang configuration built both native drivers on x86-64
Linux. Authored scanner and local workflow checks passed with Python's site
packages disabled. Android execution and performance still need verification
on the device.
