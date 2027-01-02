[CmdletBinding()]
param(
    [string]$RepoPath = (Get-Location).Path,
    [ValidateSet('preflight', 'docs', 'ci', 'doctor')]
    [string]$Task = 'preflight',
    [string]$Revision,
    [string]$Base = 'HEAD'
)
$ErrorActionPreference = 'Stop'
$context = & (Join-Path $PSScriptRoot 'Enter-AgentRepo.ps1') -RepoPath $RepoPath -PassThru
$root = (Resolve-Path -LiteralPath $RepoPath).Path
$checker = Join-Path $root '.github\oss_checks.py'
if (-not (Test-Path -LiteralPath $checker)) {
    throw "The checked-out branch predates OSS commit checks. Update it from main before using the hook: $root"
}
$toolPython = Join-Path (Split-Path -Parent $context.EnvironmentRoot) 'ArturSepp312\Scripts\python.exe'
if ($Task -eq 'preflight') {
    # Use the shared tools interpreter in isolation, leaving the managed hook path intact.
    $guard = @'
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import re, subprocess, sys, time

root = Path(sys.argv[1])
dirs = subprocess.check_output(
    ['git', '-C', str(root), 'rev-parse', '--path-format=absolute',
     '--git-common-dir', '--absolute-git-dir'], encoding='utf-8')
common, local = map(Path, dirs.splitlines())
copies = re.compile(r'(.+)-(?:artur_laptop|arturdesktop)(?:-\d+)?(\.[^./]+)?', re.I)
for base in {common, local}:
    for folder in (base, base / 'logs'):
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if copies.fullmatch(path.name) and path.is_file():
                sys.exit(f'{root.name} possible OneDrive conflict: {path}. Preserve and compare it before committing.')
        for kind in ('heads', 'remotes', 'tags'):
            for path in (folder / 'refs' / kind).rglob('*'):
                m = copies.fullmatch(path.name)
                if m and path.is_file() and (m[1].lower() in ('main', 'head') or
                                             path.with_name(m[1] + (m[2] or '')).is_file()):
                    sys.exit(f'{root.name} possible OneDrive ref conflict: {path}. Compare both versions first.')

# Git may already own index.lock. Probe the destination's rename access without writing to it.
index = local / 'index'
if sys.platform == 'win32' and index.is_file():
    api = c.WinDLL('kernel32', use_last_error=True)
    api.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    api.CreateFileW.restype = w.HANDLE
    api.CloseHandle.argtypes = [w.HANDLE]
    DELETE_ACCESS, SHARE_ALL, OPEN_EXISTING = 0x10000, 7, 3
    for wait in (0, 0.1, 0.3):
        time.sleep(wait)
        handle = api.CreateFileW(str(index), DELETE_ACCESS, SHARE_ALL, None, OPEN_EXISTING, 0, None)
        if handle != w.HANDLE(-1).value:
            api.CloseHandle(handle)
            break
        error = c.get_last_error()
        if error not in (5, 32, 33):
            raise c.WinError(error)
    else:
        sys.exit(f'{root.name} Git index replacement blocked (Windows {error}). Let sync and other Git operations finish.')
'@
    $guard | & $toolPython -I -B -S - $root
    if ($LASTEXITCODE -ne 0) { throw "OneDrive pre-commit check failed in $root" }
}
$env:OSS_ACTIONLINT = Join-Path $env:LOCALAPPDATA "AgentWork\$env:COMPUTERNAME\OSSCommitSafety\tools\actionlint-1.7.12\actionlint.exe"
$arguments = @($checker, $Task, '--repo', $root, '--python', $context.Python, '--base', $Base)
if ($Revision) { $arguments += @('--revision', $Revision) }
$logDirectory = Join-Path $context.AgentWorkRoot 'checks\logs'
New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
$logPath = Join-Path $logDirectory ((Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log')
$ErrorActionPreference = 'Continue'
& $toolPython @arguments 2>&1 | ForEach-Object { $_.ToString() } | Tee-Object -FilePath $logPath
$code = $LASTEXITCODE
Write-Output "Check log: $logPath"
exit $code
