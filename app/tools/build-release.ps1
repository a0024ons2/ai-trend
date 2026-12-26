# Builds a locally signed APK, then checks the signer against the chosen keystore.
# No installation, publication, password file or repository write is performed.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$AppDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$KeyPath = Join-Path $HOME '.ai-trend-signing\ai-trend-release.p12'
$Apk = Join-Path $AppDir 'build\app\outputs\flutter-apk\app-release.apk'
$Cert = Join-Path ([System.IO.Path]::GetTempPath()) ('ai-trend-public-cert-' + [guid]::NewGuid().ToString('N') + '.der')
$OldGradleOpts = $env:GRADLE_OPTS
$OldPassword = $env:AI_TREND_RELEASE_PASSWORD
$OldKeystore = $env:AI_TREND_RELEASE_KEYSTORE
$LocationPushed = $false
$Cleaned = $false
$Success = $false
$Secure = $null

function Assert-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)" }
}

function Get-ApkSigner {
    $Candidates = @($env:ANDROID_SDK_ROOT, $env:ANDROID_HOME)
    $LocalProperties = Join-Path $AppDir 'android\local.properties'
    if (Test-Path -LiteralPath $LocalProperties -PathType Leaf) {
        $Line = Get-Content -LiteralPath $LocalProperties | Where-Object { $_ -match '^sdk\.dir=' } | Select-Object -First 1
        if ($Line) {
            $Candidates += (($Line.Substring(8)).Replace('\\','\').Replace('\:',':'))
        }
    }
    if ($env:LOCALAPPDATA) { $Candidates += (Join-Path $env:LOCALAPPDATA 'Android\Sdk') }
    foreach ($Sdk in $Candidates) {
        if (-not $Sdk) { continue }
        $BuildTools = Join-Path $Sdk 'build-tools'
        if (-not (Test-Path -LiteralPath $BuildTools -PathType Container)) { continue }
        $Versions = Get-ChildItem -LiteralPath $BuildTools -Directory |
            Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } |
            Sort-Object { [version]$_.Name } -Descending
        foreach ($Version in $Versions) {
            $Signer = Join-Path $Version.FullName 'apksigner.bat'
            if (Test-Path -LiteralPath $Signer -PathType Leaf) { return $Signer }
        }
    }
    throw 'Android SDK apksigner.bat not found. Install Android SDK Build-Tools.'
}

try {
    if (-not (Test-Path -LiteralPath $KeyPath -PathType Leaf)) {
        throw 'Release keystore not found. Complete Phase 5-3A first.'
    }
    $null = Get-Command flutter -ErrorAction Stop
    $null = Get-Command keytool -ErrorAction Stop
    $ApkSigner = Get-ApkSigner
    Push-Location $AppDir
    $LocationPushed = $true
    & flutter clean
    Assert-Exit 'Flutter clean'
    $Cleaned = $true
    & flutter pub get
    Assert-Exit 'Flutter pub get'
    & flutter analyze
    Assert-Exit 'Flutter analyze'
    & flutter test
    Assert-Exit 'Flutter test'
    $Secure = Read-Host 'Enter AI Trend release keystore password' -AsSecureString
    $Ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try {
        $env:AI_TREND_RELEASE_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Ptr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Ptr)
    }
    if ([string]::IsNullOrEmpty($env:AI_TREND_RELEASE_PASSWORD)) { throw 'Password is empty.' }
    $env:AI_TREND_RELEASE_KEYSTORE = $KeyPath
    # The password is inherited only by child processes; it is never a command argument.
    & keytool -exportcert -keystore $KeyPath -storetype PKCS12 -alias ai-trend -storepass:env AI_TREND_RELEASE_PASSWORD -file $Cert
    Assert-Exit 'Keystore validation'
    $Expected = (Get-FileHash -LiteralPath $Cert -Algorithm SHA256).Hash.ToLowerInvariant()

    # Avoid persistent Gradle daemon/configuration cache for this signing operation.
    $env:GRADLE_OPTS = ($OldGradleOpts + ' -Dorg.gradle.daemon=false -Dorg.gradle.configuration-cache=false').Trim()
    & flutter build apk --release
    Assert-Exit 'Flutter release build'
    if (-not (Test-Path -LiteralPath $Apk -PathType Leaf)) { throw 'Release APK missing.' }

    $Verify = @(& $ApkSigner verify --verbose --print-certs $Apk)
    Assert-Exit 'APK signature verification'
    $MatchesFound = @($Verify | Select-String -Pattern '^Signer #\d+ certificate SHA-256 digest:\s*([0-9a-fA-F]{64})\s*$')
    if ($MatchesFound.Count -ne 1) { throw 'Expected exactly one APK signing certificate.' }
    $Actual = $MatchesFound[0].Matches[0].Groups[1].Value.ToLowerInvariant()
    if ($Actual -ne $Expected) { throw 'APK signer does not match the local release certificate.' }

    Write-Host 'APK signature: PASS (matches release key)'
    Write-Host ('APK SHA-256: ' + (Get-FileHash -LiteralPath $Apk -Algorithm SHA256).Hash)
    Write-Host ('APK path: ' + $Apk)
    $Success = $true
    Write-Host 'RELEASE_APK_PASS'
} finally {
    # Also clear (or restore) values if the command fails.
    $env:AI_TREND_RELEASE_PASSWORD = $OldPassword
    $env:AI_TREND_RELEASE_KEYSTORE = $OldKeystore
    $env:GRADLE_OPTS = $OldGradleOpts
    if ($Secure) { $Secure.Dispose() }
    if (Test-Path -LiteralPath $Cert) { Remove-Item -LiteralPath $Cert -Force }
    if ($Cleaned -and -not $Success -and (Test-Path -LiteralPath $Apk)) {
        Remove-Item -LiteralPath $Apk -Force
    }
    if ($LocationPushed) { Pop-Location }
}
