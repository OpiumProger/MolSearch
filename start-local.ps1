$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create Python environment' }
}
& $pythonPath -c "import reportlab, pypdf, bs4, json5"
if ($LASTEXITCODE -ne 0) {
    & $pythonPath -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install PDF dependencies' }
}
& $pythonPath restore-snapshot.py
if ($LASTEXITCODE -ne 0) { throw 'Could not restore included dataset' }
& $pythonPath -m molsearch.server --port 8765
