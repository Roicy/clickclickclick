$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
$build = Join-Path $root 'build\runner'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $build 'cache'
$env:PYTHONUTF8 = '1'
New-Item -ItemType Directory -Path $build -Force | Out-Null
Push-Location -LiteralPath $root
try {
    $options = @(
        '--name', 'ClickRunner', '--onedir', '--console', '--noupx', '--noconfirm',
        '--specpath', $build, '--workpath', "$build\work", '--distpath', "$build\dist",
        '--paths', $root, '--exclude-module', 'tkinter', '--exclude-module', 'pytest',
        '--log-level', 'WARN', "$root\main.py"
    )
    & $python -m PyInstaller @options
    if ($LASTEXITCODE -ne 0) { throw 'Runner build failed' }
    # Python venv installations backed by Conda can keep DLLs outside DLLs/.
    $base = & $python -c 'import sys; print(sys.base_prefix)'
    if (Test-Path -LiteralPath "$base\conda-meta") {
        foreach ($dll in @('libexpat.dll','libbz2.dll','ffi.dll','libssl-3-x64.dll',
                           'libcrypto-3-x64.dll','liblzma.dll','zlib.dll')) {
            if (Test-Path -LiteralPath "$base\Library\bin\$dll") {
                Copy-Item -LiteralPath "$base\Library\bin\$dll" -Destination "$build\dist\ClickRunner\_internal" -Force
            }
        }
    }
    Copy-Item -LiteralPath "$root\a.png","$root\b.png" -Destination "$build\dist\ClickRunner" -Force
}
finally {
    Pop-Location
}
