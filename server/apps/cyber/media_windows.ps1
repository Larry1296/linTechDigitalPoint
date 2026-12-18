# Sets up the DukaFlow downloads program on a Windows computer: no administrator rights, nothing outside its own folder
# except a shortcut in the Startup folder. Running it again repairs or updates it. Plain ASCII, for Windows PowerShell 5.1.
# To remove it: delete the folder %LOCALAPPDATA%\DukaFlow and "DukaFlow downloads" in the Startup folder (shell:startup).
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what did not work." } }
    try {
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'This needs 64-bit Windows 10 or 11.' }
        $dir = Join-Path $env:LOCALAPPDATA 'DukaFlow'
        New-Item -ItemType Directory -Force $dir | Out-Null
        Get-Process | Where-Object { $_.Path -like "$dir\*" } | Stop-Process -Force
        Start-Sleep -Seconds 1

        # Python's own signed release, as a plain folder: Windows 11 (Smart App Control) blocks unsigned copies of it.
        Write-Host 'Step 1 of 4: getting Python (only for this program)...'
        $zip = Join-Path $dir 'python.zip'
        Invoke-WebRequest -UseBasicParsing 'https://www.nuget.org/api/v2/package/python/3.13.17' -OutFile $zip
        $place = Join-Path $dir 'python'
        if (Test-Path $place) { Remove-Item -Recurse -Force $place }
        Write-Host 'Step 2 of 4: unpacking it...'
        Expand-Archive -Force $zip $place
        Remove-Item $zip
        $python = Join-Path $place 'tools\python.exe'

        Write-Host 'Step 3 of 4: getting the download tools. This can take some minutes...'
        & $python -m pip install --quiet --disable-pip-version-check --no-warn-script-location --no-cache-dir --upgrade 'yt-dlp[default]' deno imageio-ffmpeg
        Check 'Getting the download tools'
        $program = Join-Path $dir 'dukaflow-downloads.py'
        Invoke-WebRequest -UseBasicParsing '{program}' -OutFile $program

        Write-Host 'Step 4 of 4: starting it, now and each time Windows starts...'
        $at = Join-Path ([Environment]::GetFolderPath('Startup')) 'DukaFlow downloads.lnk'
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($at)
        $link.TargetPath = Join-Path $place 'tools\pythonw.exe'
        $link.Arguments = '"' + $program + '"'
        $link.WorkingDirectory = $dir
        $link.Save()
        Start-Process $at
        $runs = $false
        for ($n = 0; $n -lt 40 -and -not $runs; $n++) {
            Start-Sleep -Seconds 1
            $line = New-Object Net.Sockets.TcpClient
            try { $line.Connect('127.0.0.1', 8717); $runs = $true } catch { } finally { $line.Close() }
        }
        if (-not $runs) { throw 'It was set up but did not start. An antivirus may have stopped it.' }
        Write-Host ''
        Write-Host 'DONE. Close this window and go back to the downloads page in DukaFlow.' -ForegroundColor Green
    } catch {
        Write-Host ''
        Write-Host "NOT DONE: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host 'Check the internet, then paste the same line again.'
    }
}
