# Portfolio repository workflow

This directory is the versioned control plane for local work across the registered repositories in the
adjacent `my_github` folder. It provides one registry and one command interface without erasing
repository-specific test, lint, numerical, or release constraints.

The local execution registry is `portfolio_registry.json`. Public package identity, metadata,
dependency edges, and release policy remain in `../public_registry.json`; the policy check proves
that the public-package entries in both registries agree.

From any registered checkout:

```powershell
& "$env:USERPROFILE\OneDrive\analytics\my_github\ArturSepp\scripts\repo_governance\Invoke-Repo.ps1" -Task check
& "$env:USERPROFILE\OneDrive\analytics\my_github\ArturSepp\scripts\repo_governance\Invoke-Repo.ps1" -Task test
& "$env:USERPROFILE\OneDrive\analytics\my_github\ArturSepp\scripts\repo_governance\Invoke-Repo.ps1" -Task verify
```

Use `-Repo <name>` from elsewhere, `-All` for a sequential portfolio run, and `-DryRun` to inspect
the exact external-interpreter commands. `verify` runs the registered `check`, `test`, and any
additional repository verification steps. The launcher reports any unsupported phases as skips.

SigmaStrats compiles `src`, `papers`, `examples` and `tests` and runs the offline pytest suite from
the checkout root. Its module steps set `no_bytecode` to pass `-B` before `-m`. Install the project
in editable mode with the locked test group in its external environment. The private replay
requires market data and runs separately with `-m pytest -q -rs -m local_data` after the input
preparation described in the SigmaStrats QF replication guide.

A single-repository command or commit hook does not require other registered checkouts to
exist on this machine. Selecting a missing checkout still fails; the portfolio-wide policy
check continues to report missing repositories.

`Enter-AgentRepo.ps1` selects `C:\Python\<environment>\Scripts\python.exe`, rejects environments
inside OneDrive, and routes Python, pytest, Ruff, mypy, coverage, build, output, and temporary state
below `%LOCALAPPDATA%\AgentWork\<machine>\<repository>`. It can also be dot-sourced before a manual
repository-specific command. It sets `OPTIMALPORTFOLIOS_OUTPUT_PATH` to that directory's
`outputs` folder, so `optimalportfolios.local_path.get_output_path()` writes there and not into
the OneDrive checkout.

Run the governance checks with:

```powershell
& "$env:USERPROFILE\OneDrive\analytics\my_github\ArturSepp\scripts\repo_governance\Test-PortfolioPolicy.ps1"
& "$env:USERPROFILE\OneDrive\analytics\my_github\ArturSepp\scripts\repo_governance\Update-AgentCoreManifest.ps1"
```

The first command verifies registry consistency, external environments, agent pointers, ignored
artifact placement across each repository tree, declared task paths, and the reviewed public
agent-core hashes. Repository-specific retained documentation or output trees are explicit
`artifact_policy.roadmap_exclusions` entries in the registry. The second command is read-only by
default; `-Write` regenerates the manifest after a deliberate shared-core update.

Build LaTeX through `Build-AgentLatex.ps1 -MainTex <path>`. Auxiliary files and the default PDF
stay on C:. `-Publish` copies the final PDF beside the source and refuses to overwrite it;
`-ForcePublish` is the explicit overwrite operation.

## External Python inventory

The portfolio policy runs [check_python_layout.py](check_python_layout.py) once per
governance check. It reads the registry's external environment root with the ArturSepp
interpreter in isolated mode. The scanner never launches the interpreters it finds, imports
their packages, follows links or removes files. An incomplete scan fails verification.

The check reports nested environments, unregistered top-level environments, leftover
`*Check312` folders, duplicate distribution names within an installation, and unexpected
package directories such as old test installations. It looks for `pyvenv.cfg` and Windows
Python launchers, then groups `.dist-info`, `.egg-info` and `.egg-link` records by their
immediate parent. Package names are normalized across case, hyphens, dots and underscores.
The same dependency in different project environments is normal. Metadata shipped within
pip, setuptools and py is recognized at their specific vendor paths. Unpacked files with
no installation metadata are outside the scope of this check.

Finish temporary qualification runs before verifying the portfolio. For a finding, inspect
the path, its launchers, current use and historical replay requirements. The reported
overlap counts identical metadata names in that project's primary installation. Matching
names alone cannot establish that an installation can be deleted or how many disk blocks
are shared.

### Retained local installations

Keep reviewed machine-specific exceptions in the ignored ArturSepp file
`agents/python_layout_exceptions.json`. If the file is absent, the checker permits only
registered environments and normal package locations. Each JSON array entry needs an
exact, slash-separated path relative to the external root and a reason. A top-level
environment can be recorded like this.

```json
[
  {"path": "ExamplePapers312", "reason": "Pinned interpreter for the historical paper replay"}
]
```

For a retained package directory below an approved environment, also supply the
`metadata_sha256` printed in its finding. Review the individual packages and the
reproduction instructions before recording the digest. It covers sorted, case-folded
direct metadata names, including versions, joined by LF without a final newline.
It does not attest to the contents of the installed files. A changed marker set,
an adjacent copy or an environment nested in the retained directory is still reported.
An exception never authorizes a wildcard, a temporary check environment or a subtree.
Retained paths are optional on other machines.

Run the inventory alone from the ArturSepp checkout with the registered interpreter.

```powershell
& 'C:\Python\ArturSepp312\Scripts\python.exe' -I -B -S scripts/repo_governance/check_python_layout.py --registry scripts/repo_governance/portfolio_registry.json --exceptions agents/python_layout_exceptions.json
```

## Local verification and private CI

Each root `AGENTS.md` carries the [private CI policy](private_ci.md),
[environment reuse policy](environment_reuse.md) and [local runner policy](local_runners.md)
outside the generated agent core.
Keep each block in sync with its template. Only the environment template substitutes
the repository and interpreter names. The policy check rejects missing, repeated
or changed blocks.

Run `Invoke-Repo.ps1 -Repo ArturSepp -Task verify` for the governance tests and
portfolio policy checks. Use `-All -Task verify` for all registered project suites.
These commands run locally. The policy check compares instructions offline and
does not fetch live balances, change billing or start Actions runs.

Before batching private pushes, check the billing owner's remaining included
compute and allow for concurrent jobs and required release checks. A separate
organisation has its own allowance. Check existing runs for the target commit
before requesting another. When blocked, record the repository, commit and
outstanding checks so only the current revision needs a retry after reset.

## Retained roadmap exceptions

The untracked private root `projects/` and its contents are outside the placement check.

The six exact OP file paths in artifact_policy.roadmap_exclusions preserve existing
workspace contracts reviewed on 15 October 2026:

- papers/equity_factors/ROADMAP_equity_factors.md is the execution contract explicitly
  required at that location by the study's local AGENTS.md.
- The two WBS presentations/ roadmaps are referenced by the existing deck. Its local
  AGENTS.md protects the presentation currently being edited by the user.
- Three matching WBS roadmaps in the dated 27 and 28 September draft archives remain with
  their self-contained historical decks, as required by papers/AGENTS.md.

These are file-specific retention exceptions, not permission for new agent outputs in
those folders. New paper working records belong in each paper's agents/. The policy
regression test exercises the actual registry and rejects neighbouring new roadmaps,
new draft folders and unrelated papers. No publication or ignore-rule exception is added.

The two exact FactorLasso exclusions under
papers/exposure_budget_floor_2026/submission/Downloads retain imported roadmap source
files in a self-contained submission bundle. The paper's local AGENTS.md requires the
preserved inputs and packages to remain self-contained and its archived records to remain
unchanged. These imported documents identify a different canonical working location;
they are retained source material, not new execution records for that paper.
Their bytes are preserved. The registry regression rejects neighbouring new roadmaps
and an identically named pointer in another folder. New paper working records still
belong in agents/; this adds no public tracking or distribution permission.
