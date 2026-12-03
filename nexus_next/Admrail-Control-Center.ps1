#requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$script:AppRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$script:StateRoot = Join-Path $env:LOCALAPPDATA "Admrail\ControlCenter"
New-Item -ItemType Directory -Force -Path $script:StateRoot | Out-Null
$script:StateFile = Join-Path $script:StateRoot "service.json"
$script:StdoutLog = Join-Path $script:StateRoot "service.out.log"
$script:StderrLog = Join-Path $script:StateRoot "service.err.log"
$script:Runner = Join-Path $script:AppRoot "run-admrail-local.ps1"
$script:Toolkit = Join-Path $script:AppRoot "Admrail-Owner-Toolkit\Start-Owner-Toolkit.cmd"
$script:PowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

function Get-LanHost {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile)) { return $null }
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*ADMRAIL_LAN_HOST\s*=\s*(.*?)\s*$') {
            return $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return $null
}
function Test-OwnedAdmrailProcess($ProcessInfo) {
    if (-not $ProcessInfo) { return $false }
    $expectedRunner = [IO.Path]::GetFullPath($script:Runner)
    if ($ProcessInfo.Name -ieq "powershell.exe" -and $ProcessInfo.CommandLine -and
        $ProcessInfo.CommandLine.IndexOf($expectedRunner, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
        return $true
    }
    $expectedPython = [IO.Path]::GetFullPath((Join-Path $script:AppRoot "runtime\\python.exe"))
    if ($ProcessInfo.Name -ieq "python.exe" -and $ProcessInfo.ExecutablePath -and
        [IO.Path]::GetFullPath($ProcessInfo.ExecutablePath).Equals($expectedPython, [StringComparison]::OrdinalIgnoreCase) -and
        $ProcessInfo.CommandLine -match '(?i)(?:^|\\s)-m\\s+waitress(?:\\s|$)' -and
        $ProcessInfo.CommandLine -match '127\\.0\\.0\\.1:8000') {
        return $true
    }
    return $false
}
function Get-TrackedProcess {
    if (Test-Path -LiteralPath $script:StateFile) {
        try { $state = Get-Content -LiteralPath $script:StateFile -Raw | ConvertFrom-Json }
        catch { throw "ملف حالة التشغيل تالف. لن يتم إيقاف أي عملية تلقائيًا؛ راجع $script:StateFile" }
        $savedId = 0
        if (-not [int]::TryParse([string]$state.pid, [ref]$savedId) -or $savedId -le 0) {
            throw "ملف حالة التشغيل لا يحتوي رقم عملية صحيحًا. لن يتم إيقاف أي عملية تلقائيًا."
        }
        $savedProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $savedId" -ErrorAction SilentlyContinue
        if ($savedProcess) {
            if (-not (Test-OwnedAdmrailProcess $savedProcess)) {
                throw "رقم العملية المحفوظ لم يعد يطابق مشغل Admrail. لن يتم إيقاف عملية غير معروفة."
            }
            return $savedProcess
        }
        Remove-Item -LiteralPath $script:StateFile -Force -ErrorAction SilentlyContinue
    }
    # Recover safely if the Control Center was closed or its state file was lost.
    # Only the exact packaged runner or its embedded Waitress process can be adopted.
    $owned = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { Test-OwnedAdmrailProcess $_ })
    if ($owned.Count -gt 1) {
        throw "تم العثور على أكثر من عملية تشغيل مطابقة لـ Admrail. لن يتم اختيار عملية أو إيقافها تلقائيًا."
    }
    if ($owned.Count -eq 1) {
        $recovered = $owned[0]
        $state = [ordered]@{ pid = [int]$recovered.ProcessId; started = (Get-Date).ToString("o"); runner = [IO.Path]::GetFullPath($script:Runner) }
        $state | ConvertTo-Json | Set-Content -LiteralPath $script:StateFile -Encoding ASCII
        return $recovered
    }
    return $null
}
function Get-PortListenerDetails([int]$Port) {
    $connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    $details = @()
    foreach ($ownerId in @($connections | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerId" -ErrorAction SilentlyContinue
        if ($owner) {
            $details += [pscustomobject]@{ ProcessId = [int]$owner.ProcessId; Name = [string]$owner.Name; CommandLine = [string]$owner.CommandLine }
        } else {
            $details += [pscustomobject]@{ ProcessId = [int]$ownerId; Name = "غير معروف"; CommandLine = "" }
        }
    }
    return $details
}
function Test-ListeningPort([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1)
}
function Test-AppReady {
    # A listening TCP port alone does not mean Django/Waitress is ready.
    # Accept normal and redirect responses; reject connection failures and HTTP 5xx.
    $request = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:8000/")
    $request.Method = "GET"
    $request.Timeout = 5000
    $request.ReadWriteTimeout = 5000
    $request.AllowAutoRedirect = $false
    # Health checks must connect directly to loopback, never through a configured system proxy.
    $request.Proxy = $null
    $request.KeepAlive = $false
    try {
        $response = $request.GetResponse()
        try {
            $code = [int]$response.StatusCode
            $location = [string]$response.Headers["Location"]
            if ($location -match '^https://') { return $false }
            return ($code -ge 200 -and $code -lt 400)
        } finally {
            $response.Close()
        }
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) {
            try {
                $code = [int]$_.Exception.Response.StatusCode
                $location = [string]$_.Exception.Response.Headers["Location"]
                if ($location -match '^https://') { return $false }
                return ($code -ge 200 -and $code -lt 400)
            } finally {
                $_.Exception.Response.Close()
            }
        }
        return $false
    } catch {
        return $false
    }
}
function Get-PostgresStatus {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)
    if ($services.Count -eq 0) { return "غير مكتشف" }
    if (@($services | Where-Object Status -eq "Running").Count -gt 0) { return "يعمل" }
    return "متوقف"
}
function Get-LogText {
    $parts = @()
    foreach ($file in @($script:StdoutLog, $script:StderrLog)) {
        if (Test-Path -LiteralPath $file) {
            $tail = @(Get-Content -LiteralPath $file -Tail 12 -ErrorAction SilentlyContinue)
            if ($tail.Count -gt 0) { $parts += $tail }
        }
    }
    if ($parts.Count -eq 0) { return "لا توجد رسائل تشغيل حتى الآن." }
    return ($parts -join [Environment]::NewLine)
}
function Refresh-Status {
    try {
        $tracked = Get-TrackedProcess
        $running = [bool]$tracked
        $pg = Get-PostgresStatus
        $port8000 = Test-ListeningPort 8000
        $appReady = if ($port8000) { Test-AppReady } else { $false }
        if ($appReady) {
            if ($running) {
                $statusLabel.Text = "حالة Admrail: التطبيق يعمل ويستجيب (PID $($tracked.ProcessId))"
            } else {
                $statusLabel.Text = "حالة Admrail: التطبيق يعمل ويستجيب (تشغيل خارجي)"
            }
            $statusLabel.ForeColor = [System.Drawing.Color]::DarkGreen
        } elseif ($port8000) {
            if ($running) {
                $statusLabel.Text = "حالة Admrail: الخادم بدأ لكن التطبيق لا يستجيب حتى الآن"
            } else {
                $statusLabel.Text = "حالة Admrail: المنفذ 8000 مفتوح لكن التطبيق لا يستجيب"
            }
            $statusLabel.ForeColor = [System.Drawing.Color]::DarkOrange
        } else {
            $statusLabel.Text = "حالة Admrail: متوقف"
            $statusLabel.ForeColor = [System.Drawing.Color]::Firebrick
        }
        $backendState = if (-not $port8000) { "مغلق" } elseif ($appReady) { "التطبيق يستجيب" } else { "مفتوح لكن التطبيق لا يستجيب" }
        $listenerNote = ""
        if ($port8000 -and -not $appReady) {
            $listeners = @(Get-PortListenerDetails 8000)
            if ($listeners.Count -gt 0) {
                $listenerNote = "     |     مالك المنفذ: " + (($listeners | ForEach-Object { "PID $($_.ProcessId) ($($_.Name))" }) -join ", ")
            }
        }
        $detailsLabel.Text = "PostgreSQL: $pg     |     Backend 8000: $backendState     |     HTTPS 443: غير مطلوب في التشغيل المحلي$listenerNote"
        $urlLabel.Text = "عنوان التشغيل المحلي: http://127.0.0.1:8000"
        $logBox.Text = Get-LogText
        $stopButton.Enabled = $running
        $startButton.Enabled = (-not $running) -and (-not $port8000)
        $openButton.Enabled = $appReady
    } catch {
        $statusLabel.Text = "تعذر قراءة الحالة: $($_.Exception.Message)"
        $statusLabel.ForeColor = [System.Drawing.Color]::Firebrick
        $stopButton.Enabled = $false
        $startButton.Enabled = $false
    }
}
function Start-LanService {
    if (-not (Test-Path -LiteralPath $script:Runner -PathType Leaf)) { throw "ملف تشغيل الجهاز المحلي غير موجود: $script:Runner" }
    if (-not (Test-Path -LiteralPath (Join-Path $script:AppRoot "backend\.env") -PathType Leaf)) { throw "ملف backend\.env غير موجود. شغّل التهيئة أولًا." }
    if (Get-TrackedProcess) { throw "Admrail يعمل بالفعل من خلال هذه الأداة." }
    if (Test-ListeningPort 8000) { throw "المنفذ 8000 مستخدم بالفعل. لن يتم تشغيل نسخة ثانية أو إيقاف الخدمة الأخرى." }
    if ((Get-PostgresStatus) -ne "يعمل") { throw "خدمة PostgreSQL متوقفة. شغّل PostgreSQL ثم أعد المحاولة." }
    if (Test-Path -LiteralPath $script:StdoutLog) { Remove-Item -LiteralPath $script:StdoutLog -Force }
    if (Test-Path -LiteralPath $script:StderrLog) { Remove-Item -LiteralPath $script:StderrLog -Force }
    $arguments = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $script:Runner + '"'
    $proc = Start-Process -FilePath $script:PowerShell -ArgumentList $arguments -WorkingDirectory $script:AppRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput $script:StdoutLog -RedirectStandardError $script:StderrLog
    $state = [ordered]@{ pid = $proc.Id; started = (Get-Date).ToString("o"); runner = [IO.Path]::GetFullPath($script:Runner) }
    $state | ConvertTo-Json | Set-Content -LiteralPath $script:StateFile -Encoding ASCII
    Start-Sleep -Seconds 3
    $proc.Refresh()
    if ($proc.HasExited) {
        Remove-Item -LiteralPath $script:StateFile -Force -ErrorAction SilentlyContinue
        throw "لم يبدأ خادم AdmRail المحلي. راجع سجل التشغيل أسفل النافذة."
    }
    Refresh-Status
}
function Stop-LanService {
    $root = Get-TrackedProcess
    if (-not $root) { throw "لا يوجد تشغيل مسجل لإيقافه. لن يتم إيقاف أي خدمة خارجية." }
    $all = @(Get-CimInstance Win32_Process)
    $ids = New-Object 'System.Collections.Generic.HashSet[int]'
    [void]$ids.Add([int]$root.ProcessId)
    $ordered = New-Object 'System.Collections.Generic.List[int]'
    $ordered.Add([int]$root.ProcessId)
    $changed = $true
    while ($changed) {
        $changed = $false
        foreach ($item in $all) {
            $parent = [int]$item.ParentProcessId
            $child = [int]$item.ProcessId
            if ($ids.Contains($parent) -and -not $ids.Contains($child)) {
                [void]$ids.Add($child)
                $ordered.Add($child)
                $changed = $true
            }
        }
    }
    for ($i = $ordered.Count - 1; $i -ge 0; $i--) {
        Stop-Process -Id $ordered[$i] -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
    Remove-Item -LiteralPath $script:StateFile -Force -ErrorAction SilentlyContinue
    Refresh-Status
}
function Open-OwnerToolkit {
    if (-not (Test-Path -LiteralPath $script:Toolkit -PathType Leaf)) { throw "أداة المالك غير موجودة: $script:Toolkit" }
    $arguments = '/c "' + $script:Toolkit + '"'
    Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -WorkingDirectory $script:AppRoot
}

$form = New-Object System.Windows.Forms.Form
$form.Text = "Admrail ERP | مركز التحكم"
$form.StartPosition = "CenterScreen"
$form.Size = New-Object System.Drawing.Size(900, 650)
$form.MinimumSize = New-Object System.Drawing.Size(760, 560)
$form.Font = New-Object System.Drawing.Font("Segoe UI", 10)
$form.RightToLeft = [System.Windows.Forms.RightToLeft]::Yes
$form.RightToLeftLayout = $true
$form.BackColor = [System.Drawing.Color]::WhiteSmoke

$header = New-Object System.Windows.Forms.Label
$header.Text = "مركز التحكم في Admrail ERP"
$header.Font = New-Object System.Drawing.Font("Segoe UI", 19, [System.Drawing.FontStyle]::Bold)
$header.Location = New-Object System.Drawing.Point(25, 18)
$header.Size = New-Object System.Drawing.Size(820, 42)
$form.Controls.Add($header)

$statusLabel = New-Object System.Windows.Forms.Label
$statusLabel.Location = New-Object System.Drawing.Point(30, 78)
$statusLabel.Size = New-Object System.Drawing.Size(820, 32)
$statusLabel.Font = New-Object System.Drawing.Font("Segoe UI", 12, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($statusLabel)

$detailsLabel = New-Object System.Windows.Forms.Label
$detailsLabel.Location = New-Object System.Drawing.Point(30, 116)
$detailsLabel.Size = New-Object System.Drawing.Size(820, 28)
$form.Controls.Add($detailsLabel)

$urlLabel = New-Object System.Windows.Forms.Label
$urlLabel.Location = New-Object System.Drawing.Point(30, 148)
$urlLabel.Size = New-Object System.Drawing.Size(820, 28)
$urlLabel.ForeColor = [System.Drawing.Color]::MidnightBlue
$form.Controls.Add($urlLabel)

$startButton = New-Object System.Windows.Forms.Button
$startButton.Text = "تشغيل AdmRail محليًا"
$startButton.Location = New-Object System.Drawing.Point(30, 195)
$startButton.Size = New-Object System.Drawing.Size(190, 42)
$startButton.BackColor = [System.Drawing.Color]::Honeydew
$startButton.Add_Click({
    try { Start-LanService; [System.Windows.Forms.MessageBox]::Show("تم إرسال أمر التشغيل. تابع الحالة والسجل.", "Admrail", "OK", "Information") | Out-Null }
    catch { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "تعذر التشغيل", "OK", "Warning") | Out-Null; Refresh-Status }
})
$form.Controls.Add($startButton)

$stopButton = New-Object System.Windows.Forms.Button
$stopButton.Text = "إيقاف AdmRail"
$stopButton.Location = New-Object System.Drawing.Point(235, 195)
$stopButton.Size = New-Object System.Drawing.Size(190, 42)
$stopButton.BackColor = [System.Drawing.Color]::MistyRose
$stopButton.Add_Click({
    if ([System.Windows.Forms.MessageBox]::Show("سيتم إيقاف خدمة Admrail التي بدأها مركز التحكم فقط. هل تريد المتابعة؟", "تأكيد الإيقاف", "YesNo", "Warning") -eq "Yes") {
        try { Stop-LanService } catch { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "تعذر الإيقاف", "OK", "Warning") | Out-Null }
    }
})
$form.Controls.Add($stopButton)

$openButton = New-Object System.Windows.Forms.Button
$openButton.Text = "فتح AdmRail في المتصفح"
$openButton.Location = New-Object System.Drawing.Point(440, 195)
$openButton.Size = New-Object System.Drawing.Size(205, 42)
$openButton.Add_Click({
    if (Test-AppReady) {
        Start-Process "http://127.0.0.1:8000"
    } else {
        [System.Windows.Forms.MessageBox]::Show("المنفذ قد يكون مفتوحًا، لكن تطبيق Admrail لا يستجيب بعد. انتظر قليلًا ثم حدّث الحالة.", "Admrail", "OK", "Warning") | Out-Null
        Refresh-Status
    }
})
$form.Controls.Add($openButton)

$ownerButton = New-Object System.Windows.Forms.Button
$ownerButton.Text = "أدوات المالك وقواعد البيانات"
$ownerButton.Location = New-Object System.Drawing.Point(660, 195)
$ownerButton.Size = New-Object System.Drawing.Size(190, 42)
$ownerButton.Add_Click({
    try { Open-OwnerToolkit } catch { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "تعذر فتح الأدوات", "OK", "Warning") | Out-Null }
})
$form.Controls.Add($ownerButton)

$refreshButton = New-Object System.Windows.Forms.Button
$refreshButton.Text = "تحديث الحالة"
$refreshButton.Location = New-Object System.Drawing.Point(30, 250)
$refreshButton.Size = New-Object System.Drawing.Size(150, 36)
$refreshButton.Add_Click({ Refresh-Status })
$form.Controls.Add($refreshButton)

$logTitle = New-Object System.Windows.Forms.Label
$logTitle.Text = "آخر رسائل التشغيل والأخطاء"
$logTitle.Location = New-Object System.Drawing.Point(30, 305)
$logTitle.Size = New-Object System.Drawing.Size(820, 28)
$logTitle.Font = New-Object System.Drawing.Font("Segoe UI", 10, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($logTitle)

$logBox = New-Object System.Windows.Forms.TextBox
$logBox.Location = New-Object System.Drawing.Point(30, 338)
$logBox.Size = New-Object System.Drawing.Size(820, 245)
$logBox.Multiline = $true
$logBox.ReadOnly = $true
$logBox.ScrollBars = "Vertical"
$logBox.WordWrap = $false
$logBox.Font = New-Object System.Drawing.Font("Consolas", 9)
$logBox.RightToLeft = [System.Windows.Forms.RightToLeft]::No
$form.Controls.Add($logBox)

$footer = New-Object System.Windows.Forms.Label
$footer.Text = "إدارة قواعد البيانات والحذف والاستعادة متاحة من أدوات المالك بعد التحقق من PIN."
$footer.Location = New-Object System.Drawing.Point(30, 590)
$footer.Size = New-Object System.Drawing.Size(820, 24)
$footer.ForeColor = [System.Drawing.Color]::DimGray
$form.Controls.Add($footer)

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 4000
$timer.Add_Tick({ Refresh-Status })
$form.Add_Shown({ Refresh-Status; $timer.Start() })
$form.Add_FormClosed({ $timer.Stop() })
[void]$form.ShowDialog()
