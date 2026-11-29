# A19 prospective estimator for owner approval

**Decision requested.** Approve supplied-depth quantity concentration v1 as the
prospective research definition for the current engine. The retained H02 text
names liquidity concentration without specifying an estimator. An approval now
would apply from the recorded decision date. Historical A19 remains unresolved
unless its original authority is recovered. [H08 and H02 trace](H08_REQUIREMENT_TRACE.md)

## Population and calculation

Use one admitted book snapshot for one instrument and source, at the snapshot's
own revision, position and recorded clock. Take up to the first `d` levels in
best-price order on each selected side. The default is both sides and `d=10`.
Single-side views are valid, with `1 ≤ d ≤ 20` per selected side. One bucket is
one selected side and price. A bid and an ask are separate buckets even if their
prices coincide in the source. Each bucket has positive quantity `qᵢ`, expressed
in the same source quantity unit. Combining sources, instruments, incompatible
quantity units or different instants is outside this contract. Every selected
side is independently bounded at 20 supplied levels. Its prices must be unique,
positive signed 64-bit integers, strictly descending on bids and ascending on
asks. Quantities are unsigned 64-bit integers.

For `n` selected buckets let `Q = Σqᵢ`. The raw index is
`H = Σqᵢ² / Q²`, the probability that two independently sampled units of the
supplied quantity occupy the same bucket. Normalize to
`N = (nH − 1)/(n − 1)` for `n > 1`. With a single positive bucket, define
`H = N = 1` by convention. For `n > 1`, equal quantities give `N = 0` and
a distribution tending to a single occupied bucket tends to `N = 1`. Both
scores are dimensionless and invariant under uniform rescaling of quantity.
Emit reduced exact fractions with decimal strings for the numerator and
denominator. At most 40 uint64 quantities contribute, so the sum is below
`2^70` and its square is below `2^140`.

Report requested depth, available and selected counts, side, source provenance
and whether all selected sides supply the requested depth. A short side is a
valid supplied subset when the combined selected population is nonempty and all
selected quantities are positive. An empty population, all-zero selected
quantity, a mixture of zero and positive selected quantities, malformed source
levels and unavailable source have separate unavailable reasons and null scores.
Validate ordering and numeric bounds for every supplied level on each selected
side, including levels beyond requested depth. Keep a recorded zero beyond the
requested subset out of the measured population.

## Independent acceptance examples

Use these exact values against the calculator and its existing API output.
For `n > 1`, the normalization can be checked independently with
`N = Σᵢ<ⱼ(qᵢ − qⱼ)² / ((n − 1)Q²)`, obtained by expanding squared pair
differences. Thus the examples check both the shares and the normalization
without taking an expected value from the implementation.

| Authored input | Selected quantities | Expected raw `H` | Expected normalized `N` |
| --- | --- | --- | --- |
| Three bid levels of equal size | 4, 4, 4 | 1/3 | 0/1 |
| Two bid levels with a 3:1 split | 3, 1 | 5/8 | 1/4 |
| Bids 2 and 8, ask 4, both sides at depth 1 | 2, 4 | 5/9 | 1/9 |
| Same snapshot, both sides at depth 2 | 2, 8, 4 | 3/7 | 1/7 |
| One positive ask, no bids, both sides at depth 10 | 7 | 1/1 | 1/1 |
| Twenty levels on each side, every quantity `2^64 − 1` | 40 equal buckets | 1/40 | 0/1 |

The asymmetric depth-2 and single-ask examples report incomplete requested depth.
An empty snapshot returns `no_supplied_levels`, a selected `[0,0]` returns
`zero_quantity_denominator`, and selected `[0,1]` returns `zero_quantity_level`.
Duplicate prices, unordered levels and quantities above `2^64 − 1` return
`invalid_supplied_levels`. The oracle and endpoint checks are already supported
by the independent rational and Decimal tests. [Existing tests](../../../terminal/test_concentration.py)

## Interpretation and approval

This statistic describes displayed quantity concentration across supplied price
buckets at a single snapshot. It is sensitive to tick size, available depth,
venue, timestamp and the selected side. Compare observations only under like
instrument/source, sampling, tick, side and depth conventions, with comparable
coverage. Report actual coverage separately. The score supplies no inference
about hidden orders, order ownership, consolidated depth, time-averaged
liquidity, trading readiness or returns.

Suggested approval text for the owner: “Approve the supplied-depth quantity HHI
and normalization in A19_PROSPECTIVE_ESTIMATOR.md for prospective research use,
including the default both-side depth of 10, the single-bucket convention and
explicit subset coverage. Keep historical A19 acceptance open.”
