[CmdletBinding()]
param(
    [string]$RegistryPath = (Join-Path $PSScriptRoot 'portfolio_registry.json'),
    [string]$RepositoriesRoot
)

$ErrorActionPreference = 'Stop'
$registryFile = (Resolve-Path -LiteralPath $RegistryPath).Path
$registry = Get-Content -LiteralPath $registryFile -Raw | ConvertFrom-Json
$registryDirectory = Split-Path -Parent $registryFile
if (-not $RepositoriesRoot) { $RepositoriesRoot = Join-Path $registryDirectory $registry.repositories_root }
$root = (Resolve-Path -LiteralPath $RepositoriesRoot).Path
$violations = [System.Collections.Generic.List[string]]::new()

function Test-AgentPolicyBlock {
    param([string]$Instructions, [string]$Template, [string]$Marker)
    $normal = $Instructions.Replace("`r`n", "`n")
    $expected = $Template.Replace("`r`n", "`n").Trim()
    $tag = [regex]::Escape($Marker)
    $edges = [regex]::Matches($normal, "(?m)^<!-- (?:BEGIN|END) $tag -->$")
    if ($edges.Count -ne 2) { return $false }
    $start = $edges[0].Index
    $length = $edges[1].Index + $edges[1].Length - $start
    return $normal.Substring($start, $length) -ceq $expected
}

$reuseTemplate = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'environment_reuse.md'))
$ciTemplate = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'private_ci.md'))
$runnerTemplate = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'local_runners.md'))

function Test-RelativePathExcluded {
    param(
        [Parameter(Mandatory)]
        [string]$RelativePath,
        [Parameter(Mandatory)]
        [string[]]$Prefixes,
        [bool]$PaperAgents = $false
    )

    $normalizedPath = $RelativePath.Replace('\', '/').Trim('/')
    if ($normalizedPath -match '^projects(?:/|$)') {
        return $true
    }
    if ($PaperAgents -and $normalizedPath -match '(?i)^papers/[^/]+/agents(?:/|$)') {
        return $true
    }
    foreach ($prefix in $Prefixes) {
        $normalizedPrefix = $prefix.Replace('\', '/').Trim('/')
        if (
            $normalizedPath -eq $normalizedPrefix -or
            $normalizedPath.StartsWith("$normalizedPrefix/", [StringComparison]::OrdinalIgnoreCase)
        ) {
            return $true
        }
    }
    return $false
}

if ($registry.schema_version -ne 1) { $violations.Add("unsupported registry schema $($registry.schema_version)") }
$names = @($registry.repositories | ForEach-Object { $_.name })
$directories = @($registry.repositories | ForEach-Object { $_.directory })
if (($names | Sort-Object -Unique).Count -ne $names.Count) { $violations.Add('duplicate repository name in portfolio registry') }
if (($directories | Sort-Object -Unique).Count -ne $directories.Count) { $violations.Add('duplicate repository directory in portfolio registry') }

$publicRegistryPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'public_registry.json'
$publicRegistry = Get-Content -LiteralPath $publicRegistryPath -Raw | ConvertFrom-Json
$publicDirectories = @($publicRegistry.packages | ForEach-Object { $_.local_dir })
$registeredPublicDirectories = @(
    $registry.repositories |
        Where-Object { $_.visibility -eq 'public-package' } |
        ForEach-Object { $_.directory }
)
if ((Compare-Object $publicDirectories $registeredPublicDirectories).Count -ne 0) {
    $violations.Add('public-package entries differ from scripts/public_registry.json')
}

foreach ($repository in $registry.repositories) {
    $repositoryRoot = Join-Path $root $repository.directory
    if (-not (Test-Path -LiteralPath $repositoryRoot -PathType Container)) {
        $violations.Add("$($repository.name): repository directory is missing")
        continue
    }
    if (-not (Test-Path -LiteralPath (Join-Path $repositoryRoot '.git'))) {
        $violations.Add("$($repository.name): .git is missing")
    }

    $agentsPath = Join-Path $repositoryRoot 'AGENTS.md'
    $claudePath = Join-Path $repositoryRoot 'CLAUDE.md'
    if (-not (Test-Path -LiteralPath $agentsPath -PathType Leaf)) {
        $violations.Add("$($repository.name): AGENTS.md is missing")
    } else {
        $agents = Get-Content -LiteralPath $agentsPath -Raw
        $reuse = $reuseTemplate.Replace('{{repository}}', $repository.directory).Replace('{{environment}}', $repository.python_environment)
        if (!(Test-AgentPolicyBlock $agents $reuse 'ENVIRONMENT REUSE')) {
            $violations.Add("$($repository.name): AGENTS.md environment reuse policy is missing or differs from environment_reuse.md")
        }
        if (!(Test-AgentPolicyBlock $agents $ciTemplate 'PRIVATE CI')) {
            $violations.Add("$($repository.name): AGENTS.md private CI policy is missing or differs from private_ci.md")
        }
        if (!(Test-AgentPolicyBlock $agents $runnerTemplate 'LOCAL RUNNERS')) {
            $violations.Add("$($repository.name): AGENTS.md local runner policy is missing or differs from local_runners.md")
        }
        if ($agents -notmatch [regex]::Escape('agents/ROADMAP_<feature>.md')) {
            $violations.Add("$($repository.name): AGENTS.md lacks the agent-artifact rule")
        }
        if ($agents -notmatch [regex]::Escape('Invoke-Repo.ps1')) {
            $violations.Add("$($repository.name): AGENTS.md lacks the portfolio command entry point")
        }
    }
    if (-not (Test-Path -LiteralPath $claudePath -PathType Leaf)) {
        $violations.Add("$($repository.name): CLAUDE.md is missing")
    } elseif ((Get-Content -LiteralPath $claudePath -Raw) -notmatch 'AGENTS\.md') {
        $violations.Add("$($repository.name): CLAUDE.md does not point to AGENTS.md")
    }

    $paperAgents = $null -ne $repository.artifact_policy -and $repository.artifact_policy.paper_agents -eq $true
    $artifactExclusions = @('agents', '.git')
    if ($null -ne $repository.artifact_policy.roadmap_exclusions) {
        $artifactExclusions += @($repository.artifact_policy.roadmap_exclusions)
    }
    $repositoryItems = @(Get-ChildItem -LiteralPath $repositoryRoot -Recurse -Force -ErrorAction SilentlyContinue)
    $misplacedRoadmaps = @(
        $repositoryItems |
            Where-Object { -not $_.PSIsContainer -and $_.Name -match '(?i)ROADMAP.*\.md$' } |
            Where-Object {
                $relativePath = [IO.Path]::GetRelativePath($repositoryRoot, $_.FullName)
                -not (Test-RelativePathExcluded -RelativePath $relativePath -Prefixes $artifactExclusions -PaperAgents $paperAgents)
            }
    )
    foreach ($roadmap in $misplacedRoadmaps) {
        $relativePath = [IO.Path]::GetRelativePath($repositoryRoot, $roadmap.FullName).Replace('\', '/')
        $violations.Add("$($repository.name): roadmap outside repository-root agents/ '$relativePath'")
    }
    $misplacedOutputDirectories = @(
        $repositoryItems |
            Where-Object {
                $_.PSIsContainer -and (
                    $_.Name -match '(?i)^(Claude|Codex|Agent).*outputs?$' -or
                    [IO.Path]::GetRelativePath($repositoryRoot, $_.FullName) -match '(?i)^roadmaps?$'
                )
            } |
            Where-Object {
                $relativePath = [IO.Path]::GetRelativePath($repositoryRoot, $_.FullName)
                -not (Test-RelativePathExcluded -RelativePath $relativePath -Prefixes $artifactExclusions -PaperAgents $paperAgents)
            }
    )
    foreach ($directory in $misplacedOutputDirectories) {
        $relativePath = [IO.Path]::GetRelativePath($repositoryRoot, $directory.FullName).Replace('\', '/')
        $violations.Add("$($repository.name): agent-output directory outside repository-root agents/ '$relativePath'")
    }

    $safeDirectory = ([IO.Path]::GetFullPath($repositoryRoot)).Replace('\', '/')
    $ignoreSource = & git -c "safe.directory=$safeDirectory" --no-optional-locks -C $repositoryRoot `
        check-ignore -v -- 'agents/.agent-artifact-probe' 2>$null
    if ($LASTEXITCODE -ne 0 -or $ignoreSource -notmatch '(?i)(^|[/\\])\.gitignore:') {
        $violations.Add("$($repository.name): repository-root agents/ is not ignored by .gitignore")
    }

    if ($paperAgents) {
        $paperIgnore = & git -c "safe.directory=$safeDirectory" --no-optional-locks -C $repositoryRoot `
            check-ignore -v -- 'papers/policy_probe/agents/ROADMAP_probe.md' 2>$null
        if ($LASTEXITCODE -ne 0 -or $paperIgnore -notmatch '(?i)(^|[/\\])\.gitignore:') {
            $violations.Add("$($repository.name): per-paper agents/ is not protected by .gitignore")
        }
    }

    foreach ($localName in '.venv', 'venv', '.tox', '.nox') {
        if (Test-Path -LiteralPath (Join-Path $repositoryRoot $localName)) {
            $violations.Add("$($repository.name): forbidden local environment '$localName'")
        }
    }
    $environmentRoot = [IO.Path]::GetFullPath((Join-Path $registry.external_environment_root $repository.python_environment))
    if (-not (Test-Path -LiteralPath (Join-Path $environmentRoot 'Scripts\python.exe') -PathType Leaf)) {
        $violations.Add("$($repository.name): external interpreter is missing at $environmentRoot")
    }

    foreach ($phase in 'check', 'test', 'verify') {
        $definitionProperty = $repository.tasks.PSObject.Properties[$phase]
        if ($null -eq $definitionProperty) { continue }
        $definition = $definitionProperty.Value
        if ($definition.unsupported) { continue }
        foreach ($step in $definition.steps) {
            if ($step.kind -notin 'module', 'script', 'code', 'powershell_script') {
                $violations.Add("$($repository.name)/${phase}: unknown step kind '$($step.kind)'")
            }
            if ($step.kind -eq 'module' -and -not $step.module) { $violations.Add("$($repository.name)/${phase}: module step is incomplete") }
            if (($step.kind -in @('script', 'powershell_script')) -and -not (Test-Path -LiteralPath (Join-Path $repositoryRoot $step.path) -PathType Leaf)) {
                $violations.Add("$($repository.name)/${phase}: script '$($step.path)' is missing")
            }
            if ($step.kind -eq 'code' -and -not $step.code) { $violations.Add("$($repository.name)/${phase}: code step is incomplete") }
        }
    }
}

& (Join-Path $PSScriptRoot 'Update-AgentCoreManifest.ps1') -RepositoriesRoot $root
if ($LASTEXITCODE -ne 0) { $violations.Add('public agent-core manifest differs from repository contents') }

# Audit the whole external tree once, including directories outside the registry.
# Use only the control interpreter, with site hooks and bytecode writes disabled.
# The registry being audited may be a test fixture. Always bootstrap from the
# governance checkout's own registry, never an executable supplied by the fixture.
$hostRegistry = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'portfolio_registry.json') -Raw | ConvertFrom-Json
$control = $hostRegistry.repositories | Where-Object name -eq 'ArturSepp'
if ($null -eq $control) {
    $violations.Add('ArturSepp governance interpreter is not registered')
} else {
    $controlDir = Join-Path $hostRegistry.external_environment_root $control.python_environment
    $controlPython = Join-Path $controlDir 'Scripts\python.exe'
    $exceptions = Join-Path (Join-Path $root $control.directory) 'agents\python_layout_exceptions.json'
    if ([IO.Path]::GetFullPath($controlPython) -match '(?i)[\\/]OneDrive(?: - [^\\/]+)?[\\/]') {
        $violations.Add('refusing a governance interpreter under OneDrive')
    } elseif (Test-Path -LiteralPath $controlPython -PathType Leaf) {
        & $controlPython -I -B -S (Join-Path $PSScriptRoot 'check_python_layout.py') --registry $registryFile --exceptions $exceptions
        if ($LASTEXITCODE -ne 0) { $violations.Add('external Python inventory failed, review the paths reported above') }
    } else {
        $violations.Add("cannot inspect the external Python root without $controlPython")
    }
}

if ($violations.Count -gt 0) {
    Write-Error ("Portfolio policy violations:`n - " + ($violations -join "`n - "))
    exit 1
}
Write-Output "PASS: $($registry.repositories.Count) repositories conform to the shared local workflow and artifact policy."
