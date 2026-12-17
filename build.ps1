param(
    [string] $SdkCache = (Join-Path $env:TEMP 'blocklink-build'),
    [string] $OutputDirectory = (Join-Path $PSScriptRoot 'release')
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$stage = Join-Path $SdkCache 'package'
$release = [System.IO.Path]::GetFullPath($OutputDirectory)
$platform = Join-Path $SdkCache 'platform\android-35\android.jar'
$tools = Join-Path $SdkCache 'build-tools\android-15'
$zxing = Join-Path $SdkCache 'zxing.jar'

function Run-Tool {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program exited with code $LASTEXITCODE"
    }
}

if (-not (Test-Path $SdkCache)) {
    New-Item -ItemType Directory -Path $SdkCache | Out-Null
}
if (-not (Test-Path $platform)) {
    $download = Join-Path $SdkCache 'platform.zip'
    Run-Tool curl.exe @('--fail', '--location', '--retry', '2', 'https://dl.google.com/android/repository/platform-35_r02.zip', '-o', $download)
    Expand-Archive $download (Join-Path $SdkCache 'platform') -Force
}
if (-not (Test-Path (Join-Path $tools 'aapt2.exe'))) {
    $download = Join-Path $SdkCache 'build-tools.zip'
    Run-Tool curl.exe @('--fail', '--location', '--retry', '2', 'https://dl.google.com/android/repository/build-tools_r35_windows.zip', '-o', $download)
    Expand-Archive $download (Join-Path $SdkCache 'build-tools') -Force
}
if (-not (Test-Path $zxing)) {
    Run-Tool curl.exe @('--fail', '--location', '--retry', '2', 'https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.4/core-3.5.4.jar', '-o', $zxing)
}

New-Item -ItemType Directory -Path $stage,$release -Force | Out-Null
$classes = Join-Path $stage ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $classes | Out-Null
$android = Join-Path $stage ([guid]::NewGuid().ToString('N'))
Copy-Item -LiteralPath (Join-Path $root 'android') -Destination $android -Recurse
$resourceZip = Join-Path $stage 'resources.zip'
$baseApk = Join-Path $stage 'base.apk'
$alignedApk = Join-Path $stage 'aligned.apk'
$dex = Join-Path $stage 'dex.zip'
$unsigned = Join-Path $stage 'unsigned.apk'
$apk = Join-Path $stage 'BlockLink-Android.apk'
$javaFiles = Get-ChildItem -Path (Join-Path $android 'src') -Recurse -Filter '*.java' | ForEach-Object FullName
Run-Tool (Join-Path $tools 'aapt2.exe') @('compile', '--dir', (Join-Path $android 'res'), '-o', $resourceZip)
Run-Tool (Join-Path $tools 'aapt2.exe') @('link', '-I', $platform, '--manifest', (Join-Path $android 'AndroidManifest.xml'), '-o', $baseApk, $resourceZip)
Run-Tool javac.exe (@('--release', '8', '-encoding', 'UTF-8', '-classpath', "$platform;$zxing", '-d', $classes) + $javaFiles)
$classFiles = Get-ChildItem -Path $classes -Recurse -Filter '*.class' | ForEach-Object FullName
Run-Tool (Join-Path $tools 'd8.bat') (@('--release', '--min-api', '24', '--lib', $platform, '--output', $dex, $zxing) + $classFiles)
$zipScript = @'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[3], "w") as package:
    with zipfile.ZipFile(sys.argv[1]) as resources:
        for entry in resources.infolist():
            package.writestr(entry, resources.read(entry))
    with zipfile.ZipFile(sys.argv[2]) as classes:
        for entry in classes.infolist():
            if entry.filename.endswith(".dex"):
                package.writestr(entry, classes.read(entry))
    package.write(sys.argv[4], "assets/zxing-NOTICE.txt")
    package.write(sys.argv[5], "assets/APACHE-2.0.txt")
'@
$zipScript | & python.exe - $baseApk $dex $unsigned (Join-Path $android 'zxing-NOTICE.txt') (Join-Path $android 'APACHE-2.0.txt')
if ($LASTEXITCODE -ne 0) { throw 'APK assembly failed' }
Run-Tool (Join-Path $tools 'zipalign.exe') @('-f', '4', $unsigned, $alignedApk)

$signing = Join-Path $env:LOCALAPPDATA 'BlockLinkBuildSigning'
New-Item -ItemType Directory -Path $signing -Force | Out-Null
$key = Join-Path $signing 'release.jks'
$passwordFile = Join-Path $signing 'key-password.txt'
if (-not (Test-Path $key)) {
    [System.IO.File]::WriteAllText($passwordFile, [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))
}
$env:BLOCKLINK_KEY_PASS = Get-Content -LiteralPath $passwordFile -Raw
try {
    if (-not (Test-Path $key)) {
        $javaExecutable = (Get-Command java.exe).Source
        $javaHomeOutput = & java.exe -XshowSettings:properties -version 2>&1
        $javaHomeLine = $javaHomeOutput | Where-Object { "$_" -match '^\s*java.home\s*=\s*' } | Select-Object -First 1
        if (-not $javaHomeLine) { throw "Cannot locate JDK from $javaExecutable" }
        $jdk = "$javaHomeLine" -replace '^\s*java.home\s*=\s*', ''
        Run-Tool (Join-Path $jdk 'bin\keytool.exe') @('-genkeypair', '-keystore', $key, '-storepass:env', 'BLOCKLINK_KEY_PASS',
            '-keypass:env', 'BLOCKLINK_KEY_PASS', '-alias', 'blocklink', '-keyalg', 'RSA', '-keysize', '3072',
            '-validity', '10000', '-dname', 'CN=BlockLink')
    }
    Run-Tool (Join-Path $tools 'apksigner.bat') @('sign', '--ks', $key, '--ks-key-alias', 'blocklink', '--ks-pass',
        'env:BLOCKLINK_KEY_PASS', '--v4-signing-enabled', 'false', '--out', $apk, $alignedApk)
    Run-Tool (Join-Path $tools 'apksigner.bat') @('verify', '--verbose', $apk)
    Copy-Item -LiteralPath $apk -Destination $release -Force
} finally {
    Remove-Item Env:BLOCKLINK_KEY_PASS -ErrorAction SilentlyContinue
}

Push-Location $root
try {
    Run-Tool python.exe @('-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed', '--name', 'BlockLink',
        '--distpath', $release, '--icon', (Join-Path $root 'docs\favicon.ico'),
        '--add-data', "$apk;.", '--add-data', "$(Join-Path $root 'docs\favicon.ico');.",
        '--add-data', "$(Join-Path $root 'assets\desktop-mark.png');.", (Join-Path $root 'desktop.py'))
} finally {
    Pop-Location
}
