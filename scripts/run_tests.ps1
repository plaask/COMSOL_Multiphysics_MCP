# Run pytest with the DSH-safe interpreter.
#
# Why not `.venv\Scripts\python.exe`: files created inside the DSH session carry
# the Low mandatory integrity label, and a Low-integrity process cannot write to
# Medium-integrity directories (src/, tests/, comsol_models/, pdf/). The uv base
# interpreter under %APPDATA% has no such label, so we run it directly and point
# PYTHONPATH at the venv's site-packages instead of using the venv launcher.

param(
    [string[]] $PytestArgs = @("tests", "-q")
)

$ErrorActionPreference = "Stop"

$root    = Split-Path -Parent $PSScriptRoot
$venv    = Join-Path $root ".venv"
$sp      = Join-Path $venv "Lib\site-packages"
$baseExe = Get-Content (Join-Path $venv "pyvenv.cfg") |
    Where-Object { $_ -match '^home\s*=' } |
    ForEach-Object { (($_ -split '=', 2)[1]).Trim() } |
    ForEach-Object { Join-Path $_ "python.exe" } |
    Select-Object -First 1

if (-not (Test-Path $baseExe)) {
    throw "base interpreter not found: $baseExe (run 'uv sync --extra dev' first)"
}

$env:PYTHONPATH = @($sp, (Join-Path $sp "win32"), (Join-Path $sp "win32\lib"), (Join-Path $sp "pythonwin")) -join ';'
$env:PATH = (Join-Path $sp "pywin32_system32") + ';' + $env:PATH

& $baseExe -m pytest @PytestArgs
exit $LASTEXITCODE
