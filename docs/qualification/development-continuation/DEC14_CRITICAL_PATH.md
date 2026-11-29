# December 14 development target

Prioritize repository-owned engineering and authored verification. The dates
below are planning cutoffs. Observed reconciliation and other external
acceptance remain conditional on the sources, permissions and evidence actually
available.

| # | Workstream | Next completion criterion |
| --- | --- | --- |
| 1 | IEX | Offline correction/cancellation and reconnect/backfill checks pass. Observed closure still requires authorized venue/session evidence and reconciliation of bounded gaps and actions. Record sequence and tape coverage limits. |
| 2 | Nasdaq ITCH | Pinned software candidate passed authored checks. The private full-archive gzip verifier is ready. GIG still needs a bounded full-size replay/compare path with restart and integrity checks, plus an authorized local comparison. Record initial-state authority and separate shared-input agreement from source completeness. |
| 3 | LOBSTER | Apply the separate processing gate to the staged sample. Validate original archive and exact member hashes, verify aligned message/reference rows, and compare only the supplied five levels. Keep receipts private. |
| 4 | Native recovery | Active checkpoints and supported finished and partial v1 capsules can be rebound explicitly, with binary/single-gzip/multi-member evidence and immutable CLI publication. Remaining work concerns supported full-size source recovery and any future format with an explicit migration contract. |
| 5 | Complex DRS | V22 admits source-bound local empty cubes, and legacy open-typed evaluation passes again. Complex typed-domain structures and broader cross-base cases remain open where the original relationships support them. |
| 6 | Inline XBRL and OIM | Registry 4/5 short-year Gregorian date slice is admitted under V4. Bounded fraction and named target representations and their exact source and OIM conversion semantics remain open. |
| 7 | Issuer accounting | Exact fixed-point values and limits agree across Python and the browser. Prove original issuer/declaration binding and statement/vintage reconstruction against a vetted reference. Record unknowns and incomplete statements. |
| 8 | Nasdaq Trader and SEC | Authored exact-ticker reconciliation with both source hashes and browser checks passes. For observed closure, use authorized official directory and SEC issuer sources and retain a source-bound discrepancy report. |
| 9 | A18 and A19 | Finish remaining A18 source-to-evidence gaps explicitly. Present the prospective A19 decision to the owner. Keep H02 wording and historical estimator acceptance distinct from the proposed decision. [A18 mapping](H08_REQUIREMENT_TRACE.md) · [A19 proposal](A19_PROSPECTIVE_ESTIMATOR.md) |

## Shortest critical path

- **Through December 3.** Freeze supported contract slices and fixtures for the
  native and XBRL lanes. Finish the authored data/recovery validation steps and
  collect owner decisions in parallel. IEX, listings and issuer-source tests can
  run independently. A19 approval does not gate any engineering lane.
- **December 4–9.** Integrate and push supported native and XBRL slices with
  focused checks. Start any approved local source comparison as soon as fixtures
  and permissions pass, so discrepancies can be addressed before integration.
  SEC/listings and provider reconciliation can proceed independently once their
  own gates are satisfied.
- **December 10–14.** Finish discrepancy triage, rerun affected regression,
  sanitizer and numerical checks, and bind results to the verified branch SHA.
  Each workstream closes only when its stated evidence is present. Record
  outstanding claims and their exact dependencies if the deadline arrives first.

## Owner-only checklist

- [ ] For each owner-held Nasdaq and LOBSTER file, confirm the actual scope for
  local processing, retention and private reporting. Leave cloud execution and
  redistribution disabled. Identify the local machine and available disk space
  for the staging operator. [Private runbook](PRIVATE_SAMPLE_STAGING.md)
- [ ] For each official source desired in the observed comparison, approve only
  its stated observation scope and permission reference. Include IEX live or
  historical scope separately as applicable, SEC identifying configuration,
  and Nasdaq directory use. If Kraken or Coinbase observation is requested,
  approve each separately. Recording and storage require separate approval.
  Alpaca secrets are already confirmed. There is no request for new credentials.
  [Provider gates](PRIVATE_SAMPLE_STAGING.md)
- [ ] If available, identify a legitimate same-session Nasdaq initial-state or
  L3 reference, and provide its permitted-use scope. An open-source comparator
  can proceed with fixtures while that independent external source is pending.
- [ ] Approve or revise the prospective A19 definition. Supply any remaining
  original H02 or documented owner acceptance authority only if available.
  [Decision and acceptance examples](A19_PROSPECTIVE_ESTIMATOR.md)

Use zero additional spending. Protect main. Keep work development-only and
private. Preserve source gates and exclude live trading and public data
redistribution.
