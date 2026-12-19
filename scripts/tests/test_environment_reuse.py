"""Exercise the same read-only instruction check as Test-PortfolioPolicy.ps1."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7 is required")
class EnvironmentReuseTests(unittest.TestCase):
    def test_policy_is_repository_specific_and_preserves_exceptions(self):
        governance = Path(__file__).resolve().parents[1] / "repo_governance"
        script = r"""
$ErrorActionPreference = 'Stop'
$ast = [Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $PWD 'Test-PortfolioPolicy.ps1'), [ref]$null, [ref]$null)
$check = $ast.Find({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Test-EnvironmentReusePolicy'
}, $true)
. ([scriptblock]::Create($check.Extent.Text))
$template = [IO.File]::ReadAllText((Join-Path $PWD 'environment_reuse.md'))
$block = $template.Replace('{{repository}}', 'Sample').Replace('{{environment}}', 'Sample082312')
$block = $block.Trim().Replace("`r`n", "`n")
if (!$block.Contains('C:\Python\Sample082312') -or !$block.Contains('C:\Python\SampleCheck312')) {
    throw 'Primary environment and scratch path must be distinct'
}
foreach ($valid in @($block, $block.Replace("`n", "`r`n"))) {
    if (!(Test-EnvironmentReusePolicy "preface`n$valid`nlocal exception" $template 'Sample' 'Sample082312')) {
        throw 'Valid policy rejected'
    }
}
foreach ($bad in @('', "$block`n$block", $block.Replace('Sample082312', 'Sample312'),
                   $block.Replace('SampleCheck312', 'SampleRetry312'), $block.Replace('finally', 'maybe'))) {
    if (Test-EnvironmentReusePolicy $bad $template 'Sample' 'Sample082312') {
        throw 'Unexpected policy accepted'
    }
}
"""
        subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
            cwd=governance,
            check=True,
        )
