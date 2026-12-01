Write-Host "Parola de ROOT a placii (nu se vede cand scrii), apoi Enter:" -ForegroundColor Yellow
$remote = 'mkdir -p ~/.ssh; chmod 700 ~/.ssh; cat >> ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys; echo CHEIE_OK'
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh root@192.168.0.130 $remote
Write-Host "Gata - poti inchide fereastra." -ForegroundColor Green
