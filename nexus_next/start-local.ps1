$ErrorActionPreference = "Stop"

foreach ($command in @("py", "node", "npm")) {
  if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
    throw "المتطلب غير مثبت أو غير موجود في PATH: $command"
  }
}

& py -3.12 --version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "يلزم تثبيت Python 3.12 وإتاحته من خلال py launcher." }
$NodeMajor = [int]((node --version).TrimStart("v").Split(".")[0])
if ($NodeMajor -lt 22) { throw "يلزم Node.js 22 أو أحدث لتشغيل نسخة التطوير." }
& npm --version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "تعذر تشغيل npm." }

$PostgresServices = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)
if ($PostgresServices.Count -eq 0) {
  throw "لم يتم العثور على خدمة PostgreSQL في Windows. ثبّت PostgreSQL 16 وشغّل خدمته أولًا."
}
$RunningPostgres = $PostgresServices | Where-Object { $_.Status -eq "Running" } | Select-Object -First 1
if (-not $RunningPostgres) {
  $ServiceNames = ($PostgresServices | ForEach-Object { $_.Name }) -join ", "
  throw "خدمة PostgreSQL متوقفة ($ServiceNames). شغّلها من Windows Services ثم أعد المحاولة."
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$EnvFile = Join-Path $Backend ".env"
$ExampleEnvFile = Join-Path $Backend ".env.example"
$CreatedEnvironmentFile = -not (Test-Path -LiteralPath $EnvFile)
if ($CreatedEnvironmentFile) {
  if (-not (Test-Path -LiteralPath $ExampleEnvFile)) {
    throw "ملف backend/.env.example غير موجود؛ تعذر إنشاء إعدادات التشغيل."
  }
  Copy-Item -LiteralPath $ExampleEnvFile -Destination $EnvFile
}

# Generate a fresh per-install Django secret locally; never print or commit it.
$EnvironmentText = Get-Content -LiteralPath $EnvFile -Raw
$EnvLines = @($EnvironmentText -split "\r?\n")
$SecretLineIndex = -1
for ($Index = 0; $Index -lt $EnvLines.Count; $Index++) {
  if ($EnvLines[$Index].StartsWith("DJANGO_SECRET_KEY=")) { $SecretLineIndex = $Index; break }
}
if ($SecretLineIndex -lt 0 -or $EnvLines[$SecretLineIndex] -eq "DJANGO_SECRET_KEY=replace-this-for-local-development") {
  $GeneratedSecret = (& py -3.12 -c "import secrets; print(secrets.token_urlsafe(64))" | Out-String).Trim()
  if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($GeneratedSecret)) {
    throw "تعذر إنشاء DJANGO_SECRET_KEY عشوائي."
  }
  if ($SecretLineIndex -lt 0) {
    $EnvLines += "DJANGO_SECRET_KEY=$GeneratedSecret"
  } else {
    $EnvLines[$SecretLineIndex] = "DJANGO_SECRET_KEY=$GeneratedSecret"
  }
  $EnvironmentText = $EnvLines -join "`r`n"
  [System.IO.File]::WriteAllText($EnvFile, $EnvironmentText, [System.Text.UTF8Encoding]::new($false))
}
$EnvironmentText = Get-Content -LiteralPath $EnvFile -Raw
$RequiredCryptoKeys = @("MFA_ENCRYPTION_KEY", "FIELD_ENCRYPTION_KEY", "FIELD_HASH_KEY")
if ($CreatedEnvironmentFile) {
  $GeneratedKeys = @(& py -3.12 -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(secrets.token_urlsafe(48))")
  if ($LASTEXITCODE -ne 0 -or $GeneratedKeys.Count -ne 3) { throw "تعذر إنشاء مفاتيح التشفير وHMAC." }
  foreach ($Index in 0..2) {
    $Key = $RequiredCryptoKeys[$Index]
    $EnvironmentText = [regex]::Replace($EnvironmentText, "(?m)^" + [regex]::Escape($Key) + "=.*$", "$Key=$($GeneratedKeys[$Index])")
  }
  [System.IO.File]::WriteAllText($EnvFile, $EnvironmentText, [System.Text.UTF8Encoding]::new($false))
} else {
  foreach ($Key in $RequiredCryptoKeys) {
    if ($EnvironmentText -notmatch ("(?m)^" + [regex]::Escape($Key) + "=[^\r\n]+$")) {
      throw "المفتاح $Key غير موجود في backend/.env. لا تُنشئ مفتاحًا جديدًا لقاعدة بيانات موجودة؛ استعد المفتاح الأصلي أو اتبع إجراء استعادة موثق."
    }
  }
}
$EnvironmentText = Get-Content -LiteralPath $EnvFile -Raw
$ProtectSecretFile = Join-Path $Root "scripts\Protect-Admrail-SecretFile.ps1"
if (-not (Test-Path -LiteralPath $ProtectSecretFile)) { throw "ملف حماية أسرار Admrail غير موجود." }
& $ProtectSecretFile -Path $EnvFile
if ($EnvironmentText.Contains("POSTGRES_PASSWORD=replace-with-a-strong-local-password")) {
  throw "غيّر POSTGRES_PASSWORD في backend/.env إلى كلمة مرور PostgreSQL الفعلية."
}

$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
  py -3.12 -m venv (Join-Path $Backend ".venv")
  if ($LASTEXITCODE -ne 0) { throw "تعذر إنشاء بيئة Python 3.12." }
}
if (-not (Test-Path -LiteralPath $Python)) { throw "ملف Python داخل البيئة الافتراضية غير موجود." }

& $Python -m pip install -r (Join-Path $Backend "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "فشل تثبيت متطلبات Backend." }

Push-Location $Backend
try {
  & $Python manage.py check
  if ($LASTEXITCODE -ne 0) { throw "فشل فحص إعدادات Django." }
  & $Python manage.py migrate --noinput
  if ($LASTEXITCODE -ne 0) { throw "فشل تطبيق migrations على PostgreSQL المحلي." }
  & $Python manage.py seed_reference_data
  if ($LASTEXITCODE -ne 0) { throw "فشل تجهيز العملات المرجعية." }
  $SuperuserCount = & $Python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
  if ($LASTEXITCODE -ne 0) { throw "تعذر التحقق من مستخدم الإدارة." }

  if ([int]($SuperuserCount | Select-Object -Last 1) -eq 0) {
    Write-Host "إنشاء مستخدم الإدارة الأول..." -ForegroundColor Cyan
    & $Python manage.py createsuperuser
    if ($LASTEXITCODE -ne 0) { throw "لم يكتمل إنشاء مستخدم الإدارة." }
  }

  $OwnerCount = & $Python manage.py shell -c "from companies.models import PlatformOwner; print(PlatformOwner.objects.filter(is_active=True).count())"
  if ($LASTEXITCODE -ne 0) { throw "تعذر التحقق من مالك المنصة." }
  if ([int]($OwnerCount | Select-Object -Last 1) -eq 0) {
    $OwnerUsername = Read-Host "أدخل اسم مستخدم مالك المنصة (يجب أن يكون مستخدم إدارة نشطًا)"
    if ([string]::IsNullOrWhiteSpace($OwnerUsername)) { throw "اسم مستخدم مالك المنصة مطلوب." }
    & $Python manage.py bootstrap_platform_owner --username $OwnerUsername
    if ($LASTEXITCODE -ne 0) { throw "تعذر تسجيل مالك المنصة؛ راجع بيانات المستخدم وحالة المالك الحالي." }
  }
} finally { Pop-Location }

Push-Location $Frontend
try {
  if (-not (Test-Path -LiteralPath (Join-Path $Frontend "package-lock.json"))) {
    throw "ملف package-lock.json غير موجود؛ لن يتم تثبيت تبعيات غير مثبتة."
  }
  & npm.cmd ci
  if ($LASTEXITCODE -ne 0) { throw "فشل تثبيت متطلبات Frontend المثبتة." }
} finally { Pop-Location }

Start-Process -FilePath $Python -WorkingDirectory $Backend -ArgumentList @("manage.py", "runserver", "127.0.0.1:8000")
Start-Process -FilePath "cmd.exe" -WorkingDirectory $Frontend -ArgumentList @("/c", "npm.cmd run dev -- --host 127.0.0.1")

Write-Host "Admrail ERP v2 بدأ على Windows باستخدام PostgreSQL المحلي: http://127.0.0.1:5173" -ForegroundColor Green
