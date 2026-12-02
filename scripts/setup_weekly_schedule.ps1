param(
    [string]$TaskName = "WeeklyRealEstateInstagramPost",
    [string]$DayOfWeek = "Monday",
    [string]$Time = "08:00"
)

$ProjectDir = Split-Path -Parent $PSScriptRoot
$PythonExe = (Get-Command python).Source
$ScriptPath = Join-Path $ProjectDir "run_weekly.py"

if (-not (Test-Path $ScriptPath)) {
    Write-Error "Script tidak ditemukan: $ScriptPath"
    exit 1
}

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$ScriptPath`"" -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DayOfWeek -At $Time
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Otomatisasi pembuat postingan Instagram mingguan dari berita properti terbaru." -Force

Write-Host "Task Scheduler '$TaskName' berhasil didaftarkan untuk setiap $DayOfWeek pukul $Time."
Write-Host "Untuk menjalankan tes manual: Start-ScheduledTask -TaskName '$TaskName'"
