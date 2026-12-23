"""Exercise the read-only instruction checks in Test-PortfolioPolicy.ps1."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7 is required")
class AgentPolicyTests(unittest.TestCase):
    def check_policy(self, cases):
        governance = Path(__file__).resolve().parents[1] / "repo_governance"
        script = r"""
$ErrorActionPreference = 'Stop'
$ast = [Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $PWD 'Test-PortfolioPolicy.ps1'), [ref]$null, [ref]$null)
$check = $ast.Find({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Test-AgentPolicyBlock'
}, $true)
. ([scriptblock]::Create($check.Extent.Text))
""" + cases + r"""
$block = $template.Trim().Replace("`r`n", "`n")
foreach ($valid in @($block, $block.Replace("`n", "`r`n"))) {
    if (!(Test-AgentPolicyBlock "preface`n$valid`nlocal exception" $template $marker)) {
        throw "Valid $marker policy rejected"
    }
}
foreach ($bad in @('', "$block`n$block", "<!-- BEGIN $marker -->`n$block",
                   "$block`n<!-- END $marker -->") + $mutations) {
    if (Test-AgentPolicyBlock $bad $template $marker) {
        throw "Unexpected $marker policy accepted"
    }
}
"""
        subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
            cwd=governance,
            check=True,
        )

    def test_environment_policy_is_repository_specific(self):
        self.check_policy(r"""
$marker = 'ENVIRONMENT REUSE'
$source = [IO.File]::ReadAllText((Join-Path $PWD 'environment_reuse.md'))
$template = $source.Replace('{{repository}}', 'Sample').Replace('{{environment}}', 'Sample082312')
if (!$template.Contains('C:\Python\Sample082312') -or !$template.Contains('C:\Python\SampleCheck312')) {
    throw 'Primary environment and scratch path must be distinct'
}
$mutations = @($template.Replace('Sample082312', 'Sample312'),
               $template.Replace('SampleCheck312', 'SampleRetry312'), $template.Replace('finally', 'maybe'))
""")

    def test_local_runners_require_direct_dispatch_in_research_scripts(self):
        self.check_policy(r"""
$marker = 'LOCAL RUNNERS'
$template = [IO.File]::ReadAllText((Join-Path $PWD 'local_runners.md'))
$mutations = @($template.Replace('including research scripts', 'excluding research scripts'),
               $template.Replace('class Locals(Enum)', 'class Cases(Enum)'),
               $template.Replace('run_local(local=Locals.<CASE>)', 'main()'),
               $template.Replace('Never replace', 'Replace'))
""")

    def test_private_ci_preserves_limits_and_local_verification(self):
        self.check_policy(r"""
$marker = 'PRIVATE CI'
$template = [IO.File]::ReadAllText((Join-Path $PWD 'private_ci.md'))
$mutations = @($template.Replace('$12 monthly', '$120 monthly'), $template.Replace('$0', '$5'),
               $template.Replace('limit enabled', 'limit disabled'),
               $template.Replace('Invoke-Repo.ps1 -Task verify', 'gh workflow run'),
               $template.Replace('one push per milestone', 'one push per edit'))
""")
