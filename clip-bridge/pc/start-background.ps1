# ログオン時に、コンソールを出さず main.py を起動する。
# スタートアップにはこのファイルを直接置かず、powershell.exe から -File で呼ぶ。
$ErrorActionPreference = "Stop"

$folder = Split-Path -Parent $PSCommandPath
Set-Location -LiteralPath $folder
$pathFile = Join-Path $folder "pythonw.path"

function Show-StartupError {
    param([string]$Message)
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show(
        $Message,
        "ClipBridge",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    ) | Out-Null
}

if (-not (Test-Path -LiteralPath $pathFile)) {
    Show-StartupError "pythonw.path がありません。pythonw.path.example をコピーし、1行目に仮想環境の pythonw.exe のフルパスを書いてください。手順は README にあります。"
    exit 1
}

$pythonw = (Get-Content -LiteralPath $pathFile -TotalCount 1).Trim().TrimStart([char]0xFEFF)
$main = Join-Path $folder "main.py"
if ([string]::IsNullOrWhiteSpace($pythonw) -or -not (Test-Path -LiteralPath $pythonw)) {
    Show-StartupError "pythonw.exe が見つかりません。pythonw.path の1行目を、pc\.venv\Scripts\pythonw.exe のフルパスにしてください。"
    exit 1
}
if (-not (Test-Path -LiteralPath $main)) {
    Show-StartupError "main.py が見つかりません。start-background.ps1 は pc フォルダに置いたままにしてください。"
    exit 1
}

Start-Process -FilePath $pythonw -ArgumentList @($main) -WorkingDirectory $folder -WindowStyle Hidden
