param(
  [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"

if ($Version -notmatch '^\d+\.\d+\.\d+$') {
  throw "Version must use the X.Y.Z format."
}

if (-not [Environment]::Is64BitProcess) {
  throw "A 64-bit Python process is required."
}

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $repoRoot

$appSource = [IO.File]::ReadAllText((Join-Path $repoRoot "app.py"))
$appVersionMatch = [regex]::Match(
  $appSource,
  '(?m)^APP_VERSION = "(?<version>\d+\.\d+\.\d+)"$'
)
if (-not $appVersionMatch.Success -or $appVersionMatch.Groups["version"].Value -ne $Version) {
  throw "The requested version must match APP_VERSION in app.py."
}

$venvPython = Join-Path $repoRoot ".venv-build\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
  py -3 -m venv (Join-Path $repoRoot ".venv-build")
}

& $venvPython -m pip install --disable-pip-version-check -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

& $venvPython -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }

$artifactName = "BilibiliFavoritesExporter-v$Version-windows-x64"
& $venvPython -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --name $artifactName `
  --version-file version_info.txt `
  app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$distDir = Join-Path $repoRoot "dist"
$exePath = Join-Path $distDir "$artifactName.exe"
if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) {
  throw "Release executable was not created."
}

$selfTestProcess = Start-Process `
  -FilePath $exePath `
  -ArgumentList "--self-test" `
  -WindowStyle Hidden `
  -PassThru `
  -Wait
if ($selfTestProcess.ExitCode -ne 0) {
  throw "Packaged executable self-test failed."
}

$zipPath = Join-Path $distDir "$artifactName.zip"
$pythonBase = (& $venvPython -c "import sys; print(sys.base_prefix)").Trim()
$sitePackages = Join-Path $repoRoot ".venv-build\Lib\site-packages"
$thirdPartyLicensePath = Join-Path $distDir "THIRD_PARTY_LICENSES.txt"
$licenseSources = @(
  @{ Title = "Python"; Path = (Join-Path $pythonBase "LICENSE.txt") },
  @{ Title = "Tcl-Tk"; Path = (Join-Path $pythonBase "tcl\tk8.6\license.terms") },
  @{ Title = "openpyxl"; Path = (Join-Path $sitePackages "openpyxl-3.1.5.dist-info\LICENCE.rst") },
  @{ Title = "et_xmlfile"; Path = (Join-Path $sitePackages "et_xmlfile-2.0.0.dist-info\LICENCE.rst") },
  @{ Title = "et_xmlfile Python notice"; Path = (Join-Path $sitePackages "et_xmlfile-2.0.0.dist-info\LICENCE.python") },
  @{ Title = "PyInstaller"; Path = (Join-Path $sitePackages "pyinstaller-6.22.0.dist-info\licenses\COPYING.txt") }
)
$utf8NoBom = [Text.UTF8Encoding]::new($false)
$licenseWriter = [IO.StreamWriter]::new($thirdPartyLicensePath, $false, $utf8NoBom)
try {
  foreach ($source in $licenseSources) {
    if (-not (Test-Path -LiteralPath $source.Path -PathType Leaf)) {
      throw "Required license file was not found: $($source.Path)"
    }
    $licenseWriter.WriteLine("===== $($source.Title) =====")
    $licenseWriter.WriteLine()
    $licenseWriter.WriteLine([IO.File]::ReadAllText($source.Path))
    $licenseWriter.WriteLine()
  }
}
finally {
  $licenseWriter.Dispose()
}

$zipItems = @(
  $exePath,
  (Join-Path $repoRoot "README.md"),
  (Join-Path $repoRoot "LICENSE"),
  (Join-Path $repoRoot "THIRD_PARTY_NOTICES.md"),
  $thirdPartyLicensePath
)
$archiveCreated = $false
for ($attempt = 1; $attempt -le 10; $attempt++) {
  try {
    Compress-Archive -LiteralPath $zipItems -DestinationPath $zipPath -Force
    $archiveCreated = $true
    break
  }
  catch {
    if ($attempt -eq 10) { throw }
    Start-Sleep -Milliseconds 750
  }
}
if (-not $archiveCreated) { throw "Release archive was not created." }

$hashLines = @()
foreach ($path in @($exePath, $zipPath)) {
  $hash = Get-FileHash -LiteralPath $path -Algorithm SHA256
  $hashLines += "$($hash.Hash.ToLowerInvariant())  $([IO.Path]::GetFileName($path))"
}
$hashPath = Join-Path $distDir "SHA256SUMS.txt"
[IO.File]::WriteAllLines($hashPath, $hashLines, [Text.UTF8Encoding]::new($false))

Write-Output "Release assets created:"
Write-Output $exePath
Write-Output $zipPath
Write-Output $hashPath
