# SSH tunnel helper — forwards a remote Redis through a bastion host.
# After running this script, connect to Redis via localhost:<LocalPort>.
#
# Usage:
#   .\scripts\ssh_tunnel.ps1 -BastionUser qa -BastionHost bastion.client.com -RedisHost redis-internal
#   .\scripts\ssh_tunnel.ps1 -BastionUser qa -BastionHost bastion.client.com -RedisHost 10.0.1.5 -LocalPort 6380 -IdentityFile ~/.ssh/client_key

param(
    [Parameter(Mandatory=$true)]  [string] $BastionUser,
    [Parameter(Mandatory=$true)]  [string] $BastionHost,
    [Parameter(Mandatory=$true)]  [string] $RedisHost,
    [int]    $RedisPort    = 6379,
    [int]    $LocalPort    = 6379,
    [string] $IdentityFile = ""
)

$sshArgs = @(
    "-N",
    "-L", "${LocalPort}:${RedisHost}:${RedisPort}",
    "${BastionUser}@${BastionHost}"
)

if ($IdentityFile -ne "") {
    $sshArgs = @("-i", $IdentityFile) + $sshArgs
}

Write-Host ""
Write-Host "Opening tunnel: localhost:$LocalPort  ->  ${RedisHost}:$RedisPort  via  ${BastionUser}@${BastionHost}"
Write-Host ""
Write-Host "Once connected, update .env:"
Write-Host "  REDIS_HOST=127.0.0.1"
Write-Host "  REDIS_PORT=$LocalPort"
Write-Host ""
Write-Host "Quick check after tunnel is up:"
Write-Host "  docker exec redis-perf redis-cli -h 127.0.0.1 -p $LocalPort PING"
Write-Host ""
Write-Host "Keep this window open. Ctrl+C closes the tunnel."
Write-Host ""

& ssh @sshArgs
