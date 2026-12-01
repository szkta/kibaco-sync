# パスワード付きの配布ファイルを作り、GitHub Releases に公開する
#   使い方: powershell -ExecutionPolicy Bypass -File .\release.ps1 -Version v1.0.0
# パスワードは 7-Zip が画面で尋ねる（ファイルや履歴には残らない）
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [switch]$SkipBuild,     # 既存の dist\kibaco-sync.exe をそのまま使う
    [switch]$NoUpload       # 暗号化までで止める（GitHub には上げない）
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$sevenZip = "C:\Program Files\7-Zip\7z.exe"
$sfx = "C:\Program Files\7-Zip\7z.sfx"
$env:Path += ";C:\Program Files\GitHub CLI"

if (-not $SkipBuild) { & "$PSScriptRoot\build.ps1" }
if (-not (Test-Path dist\kibaco-sync.exe)) { throw "dist\kibaco-sync.exe がありません" }

# 同梱するファイルを用意する
$stage = Join-Path $env:TEMP "kibaco-sync-release"
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $stage | Out-Null
Copy-Item dist\kibaco-sync.exe $stage
@"
kibaco 同期 $Version

1. kibaco-sync.exe を、消したり動かしたりしない場所に置いてください
   （おすすめ: %LOCALAPPDATA%\Programs\kibaco-sync）
2. kibaco-sync.exe をダブルクリックして起動
   「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」
3. 「kibaco にログイン」→「Google と連携」→ 保存先などを選んで「設定を保存」→「今すぐ同期」

詳しくは https://github.com/szkta/kibaco-sync
"@ | Set-Content (Join-Path $stage "使い方.txt") -Encoding UTF8

# AES-256 で暗号化した自己解凍ファイルを作る（-mhe=on でファイル名も隠す）
$out = Join-Path $PSScriptRoot "dist\kibaco-sync-setup-$Version.exe"
Remove-Item $out -ErrorAction SilentlyContinue
Write-Host "配布用のパスワードを 2 回入力してください（入力中は表示されません）" -ForegroundColor Cyan
& $sevenZip a -t7z -mx=9 -mhe=on -p "-sfx$sfx" $out "$stage\*" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "暗号化に失敗しました" }
Remove-Item $stage -Recurse -Force
Write-Host "作成しました: $out"

if ($NoUpload) { return }
$notes = @"
### ダウンロードと導入

1. 下の **kibaco-sync-setup-$Version.exe** をダウンロード
2. ダブルクリックし、**配布者から聞いたパスワード**を入力して展開先を選ぶ
3. 展開された「使い方.txt」の手順で起動

配布ファイルはパスワードで暗号化されています（AES-256）。パスワードは配布者に直接問い合わせてください。
"@
gh release create $Version $out --title "kibaco 同期 $Version" --notes $notes
