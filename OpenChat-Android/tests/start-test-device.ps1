# Optional developer utility. Only needed to repeat Android instrumentation.
param([switch]$Live)
$ErrorActionPreference="Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:TMP=$env:TEMP=(Get-Location).Path
if(!(Test-Path .tools/sdk/platform-tools/adb.exe)){throw "Prepare platform tools first."}
function Install-TestImage([string]$source,[string]$target,[string]$expected,[string]$algorithm){
    $file=Join-Path .tools (Split-Path -Leaf $source)
    if(!(Test-Path -LiteralPath $file)){
        curl.exe --fail --show-error --location --retry 2 --output $file "https://dl.google.com/android/repository/$source"
        if($LASTEXITCODE -ne 0){throw 'Download failed'}
    }
    if((Get-FileHash -LiteralPath $file -Algorithm $algorithm).Hash -ne $expected){throw 'Android SDK checksum failed'}
    python -B -m zipfile -e $file $target
    if($LASTEXITCODE -ne 0){throw 'Extraction failed'}
}
if(!(Test-Path .tools/sdk/emulator/emulator.exe)){
    Install-TestImage emulator-windows_x64-16970787.zip .tools/sdk d069eab462ea1da4a18e21b0887c4f95ea240ffba26a1760db056a6f1b0c0338 SHA256
}
if(!(Test-Path .tools/sdk/system-images/android-35/default/x86_64/system.img)){
    Install-TestImage sys-img/android/x86_64-35_r02.zip .tools/sdk/system-images/android-35/default 2d857d170c0d1b827149565da34b3383e5306f7f SHA1
}
New-Item -ItemType Directory -Force .tools/sdk/platforms/android-36|Out-Null
Copy-Item .tools/platform/android-36/android.jar .tools/sdk/platforms/android-36/android.jar -Force
$here=(Get-Location).Path
$env:ANDROID_SDK_ROOT=$env:ANDROID_HOME=(Resolve-Path .tools/sdk).Path
$env:ANDROID_EMULATOR_HOME=$env:ANDROID_USER_HOME="$here\.tools\user\.android"
$env:ANDROID_AVD_HOME="$here\.tools\avd"
$env:HOME=$env:USERPROFILE=$env:ANDROID_SDK_HOME="$here\.tools\user"
$env:LOCALAPPDATA="$here\.tools\local"
$env:APPDATA="$here\.tools\roaming"
$env:TMP=$env:TEMP="$here\.tools\temp"
$env:ANDROID_ADB_SERVER_PORT="5049"
$env:ADB_SERVER_SOCKET="tcp:127.0.0.1:5049"
$env:ANDROID_EMULATOR_USE_SYSTEM_LIBS="1"
$adb="$env:ANDROID_SDK_ROOT\platform-tools\adb.exe"
$emu="$env:ANDROID_SDK_ROOT\emulator\emulator.exe"
$avdDir="$env:ANDROID_AVD_HOME\OpenChatQA.avd"
function Invoke-PhoneTest { & $adb -P 5049 -s emulator-5580 @args }
foreach($p in @($env:ANDROID_USER_HOME,$env:LOCALAPPDATA,$env:APPDATA,$avdDir,$env:TMP)){New-Item -Force -ItemType Directory -Path $p|Out-Null}
"avd.ini.encoding=UTF-8`npath=$avdDir`ntarget=android-35"|Set-Content -Encoding ascii "$env:ANDROID_AVD_HOME\OpenChatQA.ini"
@'
AvdId=OpenChatQA
avd.ini.displayname=OpenChat QA
abi.type=x86_64
hw.cpu.arch=x86_64
hw.cpu.ncore=2
hw.ramSize=2048
hw.lcd.width=720
hw.lcd.height=1504
hw.lcd.density=300
hw.keyboard=yes
hw.gpu.enabled=yes
hw.gpu.mode=swiftshader_indirect
hw.audioInput=no
hw.audioOutput=no
hw.camera.back=none
hw.camera.front=none
hw.sensors.proximity=no
hw.sensors.orientation=no
hw.sdCard=no
disk.dataPartition.size=2147483648
vm.heapSize=256
image.sysdir.1=system-images\android-35\default\x86_64\
tag.id=default
tag.display=Default
PlayStore.enabled=false
'@|Set-Content -Encoding ascii "$avdDir\config.ini"
& $adb -P 5049 start-server
if(Invoke-PhoneTest get-state 2>$null){throw 'already running'}
$launchArgs=@('-avd','OpenChatQA','-port','5580','-accel','on','-gpu','swiftshader_indirect','-feature','-Vulkan','-verbose','-no-snapshot','-no-boot-anim','-no-window','-no-snapshot-load','-no-audio','-no-metrics','-no-location-ui','-camera-back','none','-camera-front','none')
if($Live){$launchArgs+=@('-dns-server','1.1.1.1,8.8.8.8')}else{$launchArgs+=@('-dns-server','127.0.0.1')}
$proc=Start-Process -WindowStyle Hidden -PassThru -FilePath $emu -ArgumentList $launchArgs -RedirectStandardOutput "$here\.tools\emu6.log" -RedirectStandardError "$here\.tools\emu6.err"
Start-Sleep -Seconds 6
Write-Output "Android test process $($proc.Id) exited=$($proc.HasExited) code=$($proc.ExitCode)"
Get-Content .tools/emu6.log -Tail 10;Get-Content .tools/emu6.err -Tail 6
