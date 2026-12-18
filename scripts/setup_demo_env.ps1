$ErrorActionPreference = "Stop"

$envPath = Join-Path (Get-Location) ".env.demo"
if (Test-Path -LiteralPath $envPath) {
    throw ".env.demo already exists; leaving it unchanged. Remove it manually only if you want to generate new secrets."
}

function New-UrlSafeSecret {
    param([int]$ByteCount = 48)

    $bytes = [byte[]]::new($ByteCount)
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
}

$postgresPassword = New-UrlSafeSecret
$jwtSecret = New-UrlSafeSecret
$contents = @(
    "DEMO_POSTGRES_DB=game_demo",
    "DEMO_POSTGRES_USER=game_demo",
    "DEMO_POSTGRES_PASSWORD=$postgresPassword",
    "JWT_SECRET_KEY=$jwtSecret",
    "ACCESS_TOKEN_EXPIRE_MINUTES=30"
)
Set-Content -LiteralPath $envPath -Value $contents -Encoding ascii
Write-Output "Created .env.demo with random secrets. Keep this file private; it is ignored by Git."
