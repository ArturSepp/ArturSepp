# Public package conformance

Observed: 2027-01-02T12:15:52.600375+00:00 · mode: online

GitHub Release pages are optional. Unpublished source versions are preparation states.

| Package | Pass | Fail | Known gap | Unknown | Findings |
|---|---:|---:|---:|---:|---|
| qis | 65 | 0 | 2 | 0 | historical_provenance: 5.15.0: Multiple matching packaged-source commits; release commit not uniquely established; historical_provenance: 5.18.0: Multiple matching packaged-source commits; release commit not uniquely established |
| factormodels | 21 | 0 | 0 | 0 | checked contracts pass |
| optimalportfolios | 57 | 0 | 5 | 0 | historical_provenance: 6.21.1: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.2: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.3: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.4: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 7.1.0: Published settings.yaml differs from all checked repository candidates; provenance unresolved |
| factorlasso | 43 | 0 | 0 | 0 | checked contracts pass |
| bbg-fetch | 17 | 0 | 0 | 0 | checked contracts pass |
| stochvolmodels | 26 | 0 | 0 | 0 | checked contracts pass |
| trendfollowing | 11 | 2 | 0 | 0 | published_tag: 1.0.5: missing or unreadable v1.0.5; published_tag: 2.0.0: missing or unreadable v2.0.0 |
| privateassets | 15 | 0 | 0 | 0 | checked contracts pass |
| goal-based-allocation | 17 | 0 | 0 | 0 | checked contracts pass |
| vanilla-option-pricers | 17 | 0 | 0 | 0 | checked contracts pass |
| option-chain-analytics | 27 | 0 | 0 | 0 | checked contracts pass |
| vol-trading-strats | 10 | 0 | 0 | 0 | checked contracts pass |

Recorded runtime licence review: **unknown** — No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.

This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.
