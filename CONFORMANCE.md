# Public package conformance

Observed: 2026-12-16T01:12:58.776707+00:00 · mode: online

GitHub Release pages are optional. Unpublished source versions are preparation states.

| Package | Pass | Fail | Known gap | Unknown | Findings |
|---|---:|---:|---:|---:|---|
| qis | 56 | 1 | 2 | 1 | release_templates: .github/workflows/release.yml; historical_provenance: 5.15.0: Multiple matching packaged-source commits; release commit not uniquely established; historical_provenance: 5.18.0: Multiple matching packaged-source commits; release commit not uniquely established; github: HTTP Error 403: rate limit exceeded |
| factormodels | 15 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| optimalportfolios | 51 | 1 | 5 | 1 | release_templates: .github/workflows/release.yml; historical_provenance: 6.21.1: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.2: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.3: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.4: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 7.1.0: Published settings.yaml differs from all checked repository candidates; provenance unresolved; github: HTTP Error 403: rate limit exceeded |
| factorlasso | 33 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| bbg-fetch | 11 | 3 | 0 | 1 | source_metadata: canonical Documentation URL; release_templates: .github/workflows/release.yml; pypi_metadata: latest published metadata differs; requires next release; github: HTTP Error 403: rate limit exceeded |
| stochvolmodels | 22 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| trendfollowing | 7 | 3 | 0 | 1 | release_templates: .github/workflows/release.yml; published_tag: 1.0.5: missing or unreadable v1.0.5; published_tag: 2.0.0: missing or unreadable v2.0.0; github: HTTP Error 403: rate limit exceeded |
| privateassets | 10 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| goal-based-allocation | 14 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| vanilla-option-pricers | 13 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |
| option-chain-analytics | 21 | 1 | 0 | 1 | release_templates: .github/workflows/release.yml; github: HTTP Error 403: rate limit exceeded |

Recorded runtime licence review: **unknown** — No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.

This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.
