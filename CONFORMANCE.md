# Public package conformance

Observed: 2027-01-01T13:40:32.701054+00:00 · mode: online

GitHub Release pages are optional. Unpublished source versions are preparation states.

| Package | Pass | Fail | Known gap | Unknown | Findings |
|---|---:|---:|---:|---:|---|
| qis | 64 | 1 | 2 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; historical_provenance: 5.15.0: Multiple matching packaged-source commits; release commit not uniquely established; historical_provenance: 5.18.0: Multiple matching packaged-source commits; release commit not uniquely established |
| factormodels | 18 | 2 | 0 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml |
| optimalportfolios | 55 | 2 | 5 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml; historical_provenance: 6.21.1: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.2: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.3: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 6.21.4: Published settings.yaml differs from all checked repository candidates; provenance unresolved; historical_provenance: 7.1.0: Published settings.yaml differs from all checked repository candidates; provenance unresolved |
| factorlasso | 41 | 2 | 0 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml |
| bbg-fetch | 16 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| stochvolmodels | 21 | 5 | 0 | 0 | source_metadata: summary; hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml; pypi_metadata: latest published metadata differs; requires next release; github_about: description |
| trendfollowing | 10 | 3 | 0 | 0 | release_templates: .github/workflows/release.yml; published_tag: 1.0.5: missing or unreadable v1.0.5; published_tag: 2.0.0: missing or unreadable v2.0.0 |
| privateassets | 12 | 2 | 0 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml |
| goal-based-allocation | 16 | 1 | 0 | 0 | release_templates: .github/workflows/release.yml |
| vanilla-option-pricers | 15 | 2 | 0 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml |
| option-chain-analytics | 25 | 2 | 0 | 0 | hygiene: agent core stamp differs from v1.6; agent core content differs from reviewed manifest; release_templates: .github/workflows/release.yml |
| vol-trading-strats | 10 | 0 | 0 | 0 | checked contracts pass |

Recorded runtime licence review: **unknown** — No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.

This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.
