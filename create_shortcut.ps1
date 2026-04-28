# 바탕화면에 ProScraper 바로가기 생성
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcut = Join-Path $desktop "ProScraper.lnk"
$target   = "C:\scraper\launch.bat"
$icon     = "C:\Windows\System32\shell32.dll,22"   # 지구본 아이콘

$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($shortcut)
$lnk.TargetPath       = $target
$lnk.WorkingDirectory = "C:\scraper"
$lnk.Description      = "ProScraper - 전문 안티봇 우회 크롤러"
$lnk.IconLocation     = $icon
$lnk.WindowStyle      = 1
$lnk.Save()

Write-Host "바로가기 생성 완료: $shortcut" -ForegroundColor Green
