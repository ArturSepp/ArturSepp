# Public package conformance

Observed: 2026-12-06T14:26:11.675547+00:00 · mode: online

GitHub Release pages are optional. Unpublished source versions are preparation states.

| Package | Pass | Fail | Known gap | Unknown | Findings |
|---|---:|---:|---:|---:|---|
| qis | 57 | 0 | 2 | 0 | historical_provenance: 5.15.0: Multiple matching packaged-source commits; release commit not uniquely established; historical_provenance: 5.18.0: Multiple matching packaged-source commits; release commit not uniquely established |
| factormodels | 17 | 0 | 0 | 0 | checked contracts pass |
| optimalportfolios | 52 | 0 | 5 | 0 | historical_provenance: 6.21.1: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.2: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.3: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.4: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 7.1.0: Published settings.yaml differs from all checked repository candidates; provenance unresolved |
| factorlasso | 35 | 0 | 0 | 0 | checked contracts pass |
| bbg-fetch | 14 | 0 | 0 | 0 | checked contracts pass |
| stochvolmodels | 24 | 0 | 0 | 0 | checked contracts pass |
| trendfollowing | 8 | 3 | 0 | 0 | release_templates: .github/workflows/release.yml; published_tag: 1.0.5: missing or unreadable v1.0.5; published_tag: 2.0.0: missing or unreadable v2.0.0 |
| privateassets | 12 | 0 | 0 | 0 | checked contracts pass |
| goal-based-allocation | 16 | 0 | 0 | 0 | checked contracts pass |
| vanilla-option-pricers | 15 | 0 | 0 | 0 | checked contracts pass |
| option-chain-analytics | 23 | 0 | 0 | 0 | checked contracts pass |

Recorded runtime licence review: **unknown** — No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.

This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.
