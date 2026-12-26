#requires -Version 7.0
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = "$root\.venv\Scripts\python.exe"
$package = Get-Content -LiteralPath "$root\package.json" -Raw | ConvertFrom-Json
$electron = "$root\node_modules\electron\dist"
$runner = "$root\build\runner\dist\ClickRunner"
$nonce = [guid]::NewGuid().ToString('N').Substring(0,8)
$dir = "$root\release\windows-$nonce"
$app = "$dir\resources\app"
$zip = "$root\release\ClickClickClick-$($package.version)-windows-x64.zip"

if (!(Test-Path -LiteralPath "$electron\version")) {
    & node "$root\node_modules\electron\install.js"
    if ($LASTEXITCODE -ne 0) { throw 'Electron installation failed' }
}
if ((Get-Content -LiteralPath "$electron\version" -Raw).Trim() -ne $package.devDependencies.electron) {
    throw 'Install the pinned Electron version with npm ci'
}
if ((& $python -c "import platform; print(platform.machine())") -ne 'AMD64') {
    throw 'The portable release requires 64-bit x86 Python on Windows'
}

Push-Location -LiteralPath $root
try {
    & "$PSScriptRoot\package-runner.ps1"
    & "$runner\ClickRunner.exe" --self-test
    if ($LASTEXITCODE -ne 0) { throw 'Runner test failed' }
    New-Item -ItemType Directory -Path "$app\desktop" -Force | Out-Null
    # A fresh output directory prevents stale Vite chunks entering a release.
    & npm.cmd --prefix web run build -- --outDir "$app\web"
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath "$app\web\index.html")) { throw 'Editor build failed' }

    Get-ChildItem -LiteralPath $electron | Where-Object Name -ne 'resources' | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $dir -Recurse
    }
    Rename-Item -LiteralPath "$dir\electron.exe" -NewName 'ClickClickClick.exe'
    Copy-Item -LiteralPath "$root\package.json" -Destination $app
    foreach ($file in 'main.cjs','preload.cjs','runner.cjs','panel-preload.cjs','panel.html','panel.js') {
        Copy-Item -LiteralPath "$root\desktop\$file" -Destination "$app\desktop"
    }
    Copy-Item -LiteralPath $runner -Destination "$dir\resources\runner" -Recurse
    Copy-Item -LiteralPath "$root\README.md","$root\CONTRACT.md" -Destination $dir
    New-Item -ItemType Directory -Path "$dir\docs" -Force | Out-Null
    Copy-Item -LiteralPath "$root\docs\editor.png" -Destination "$dir\docs"
    & $python -I -B -X utf8 "$PSScriptRoot\notices.py" $dir
    if ($LASTEXITCODE -ne 0) { throw 'Third-party notices generation failed' }
    $unsafe = Get-ChildItem -LiteralPath $dir -Force -File -Recurse |
        Where-Object Name -Match '^\.env|\.sqlite.*$|\.db$|\.key$|\.pem$|\.ccc\.json$|^failure-.*\.png$'
    if ($unsafe) { throw 'Unexpected settings or personal data in bundle' }
    $archive = "$root\release\stage-$nonce.zip"
    [IO.Compression.ZipFile]::CreateFromDirectory($dir, $archive, [IO.Compression.CompressionLevel]::Optimal, $false)
    [IO.File]::Move($archive, $zip, $true)
    Write-Output "$dir\ClickClickClick.exe"
    Get-FileHash -Algorithm SHA256 -LiteralPath $zip | Format-List
}
finally {
    Pop-Location
}
