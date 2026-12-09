$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (Test-Path '.env') {
    Write-Host "Existing .env preserved."
    exit 0
}
function New-RandomHex {
    $data = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($data) } finally { $rng.Dispose() }
    return ([System.BitConverter]::ToString($data)).Replace('-', '').ToLowerInvariant()
}
$secret = New-RandomHex
$password = New-RandomHex
@("DJANGO_SECRET_KEY=$secret", "POSTGRES_PASSWORD=$password") | Set-Content -Encoding ascii '.env'
Write-Host "Local development secrets created in .env (do not share them)."
