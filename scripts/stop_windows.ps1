# Stop and remove the FinAlly container. The data volume is kept.
$null = & docker rm -f finally 2>&1
if ($LASTEXITCODE -eq 0) { Write-Host 'FinAlly stopped (volume finally-data preserved).' }
else { Write-Host 'FinAlly is not running.' }
exit 0
