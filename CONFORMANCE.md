# Public package conformance

Observed: 2026-12-20T10:51:16.695565+00:00 · mode: online

GitHub Release pages are optional. Unpublished source versions are preparation states.

| Package | Pass | Fail | Known gap | Unknown | Findings |
|---|---:|---:|---:|---:|---|
| qis | 59 | 1 | 2 | 0 | release_templates: .github/workflows/release.yml; historical_provenance: 5.15.0: Multiple matching packaged-source commits; release commit not uniquely established; historical_provenance: 5.18.0: Multiple matching packaged-source commits; release commit not uniquely established |
| factormodels | 17 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| optimalportfolios | 53 | 1 | 5 | 0 | release_templates: .github/workflows/release.yml; historical_provenance: 6.21.1: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.2: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.3: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.4: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 7.1.0: Published settings.yaml differs from all checked repository candidates; provenance unresolved |
| factorlasso | 36 | 3 | 0 | 0 | source_metadata: canonical Documentation URL; release_templates: .github/workflows/release.yml; pypi_metadata: latest published metadata differs; requires next release |
| bbg-fetch | 12 | 3 | 0 | 0 | source_metadata: canonical Documentation URL; release_templates: .github/workflows/release.yml; pypi_metadata: latest published metadata differs; requires next release |
| stochvolmodels | 23 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| trendfollowing | 9 | 3 | 0 | 0 | release_templates: .github/workflows/release.yml; published_tag: 1.0.5: missing or unreadable v1.0.5; published_tag: 2.0.0: missing or unreadable v2.0.0 |
| privateassets | 12 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| goal-based-allocation | 15 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| vanilla-option-pricers | 14 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| option-chain-analytics | 22 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |

Recorded runtime licence review: **unknown** — No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.

This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.
