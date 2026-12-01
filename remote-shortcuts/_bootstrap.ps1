# mcauto 一键开服 + 直连文件 · 单文件配置器
[CmdletBinding()]
param(
    [string]$ServerHost   = 'zjl.rainplay.cn',
    [int]$SshPort         = 43622,
    [string]$User         = 'root',
    [int]$PanelPort       = 8413,
    [int]$RdpPort         = 3389,
    [int]$LocalRdpPort    = 13389,
    [string]$McAddr       = 'zjl.rainplay.cn:29250',
    [string]$OutDir       = "$env:USERPROFILE\Desktop",
    [string]$Flavor       = 'paper',
    [string]$McVersion    = '1.21.11',
    [string]$InstanceName = 'mc',
    [string]$Memory       = '4G',
    [int]$ServerPort      = 25565,
    [switch]$NoSetup,
    [switch]$NoTunnel,
    [string]$PanelUrl     = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Continue'
$gbk   = [Text.Encoding]::GetEncoding(936)
$keyName = 'mcauto_' + $ServerHost.Split('.')[0]
$key   = Join-Path "$env:USERPROFILE\.ssh" $keyName
$target = "$User@$ServerHost"

function Say($m)  { Write-Host $m }
function Ok($m)   { Write-Host ('  [OK] ' + $m) -ForegroundColor Green }
function Bad($m)  { Write-Host ('  [!] ' + $m) -ForegroundColor Yellow }
function Step($n, $t) { Write-Host ''; Write-Host ('  [' + $n + '] ' + $t) -ForegroundColor Cyan }

function API([string]$path, [string]$method = 'GET', $body = $null) {
    if (-not $script:base) { return $null }
    $u = $script:base + $path
    try {
        if ($method -eq 'GET') {
            return Invoke-RestMethod -Uri $u -Method Get -TimeoutSec 8 -UseBasicParsing
        }
        $json = ''
        if ($body -ne $null) { $json = ($body | ConvertTo-Json -Compress -Depth 6) }
        return Invoke-RestMethod -Uri $u -Method $method -ContentType 'application/json' -Body $json -TimeoutSec 30 -UseBasicParsing
    } catch {
        return $null
    }
}

function Wait-Port([int]$port, [int]$seconds = 40) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $c = New-Object Net.Sockets.TcpClient
            $c.Connect('127.0.0.1', $port)
            $c.Close()
            return $true
        } catch { Start-Sleep -Milliseconds 600 }
    }
    return $false
}

function Write-Cmd([string]$name, [string[]]$lines) {
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    $path = Join-Path $OutDir $name
    [IO.File]::WriteAllText($path, (($lines -join "`r`n") + "`r`n"), $gbk)
    Say ('     ' + $name)
}

Say ''
Say '  ============================================'
Say '   mcauto 一键开服 · 帮你把服务器开起来并把'
Say '   直连文件做好（面板 / 远程桌面 / Minecraft）'
Say '  ============================================'
Say ('   服务器 ' + $target + ' : ' + $SshPort)

# ---------------- 1. 免密登录 ----------------
if (-not $NoSetup) {
    Step '1/5' '配置免密登录'
    if (-not (Test-Path "$env:USERPROFILE\.ssh")) { New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.ssh" | Out-Null }
    if (-not (Test-Path $key)) {
        Say '        生成密钥…'
        $r = Start-Process -FilePath 'ssh-keygen' -ArgumentList @('-t','ed25519','-f',$key,'-N','','-C','mcauto-pc') -NoNewWindow -Wait -PassThru
        if ($r.ExitCode -ne 0) { Bad '生成密钥失败（需要 Win10 1809+ 自带的 ssh-keygen）'; Read-Host '按回车关闭'; exit 1 }
    }
    Say '        装公钥到服务器（下面输一次 root 密码，输入不显示）…'
    Get-Content "$key.pub" | & ssh -o StrictHostKeyChecking=accept-new -p $SshPort $target "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && echo INSTALLED"
    & ssh -i $key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=accept-new -p $SshPort $target "echo KEY-OK" | Out-Null
    if ($LASTEXITCODE -eq 0) { Ok '免密登录已就绪' } else { Bad '免密没通过，后面改用密码连接（不影响使用）' }
} else {
    Step '1/5' '跳过免密配置（-NoSetup）'
}

# ---------------- 2. 隧道 ----------------
$script:tunnelProc = $null
if ($PanelUrl -ne '') {
    $script:base = $PanelUrl.TrimEnd('/')
    Step '2/5' ('直接用已给的面板地址 ' + $script:base)
} elseif ($NoTunnel) {
    $script:base = 'http://127.0.0.1:' + $PanelPort
    Step '2/5' '跳过隧道（-NoTunnel）'
} else {
    Step '2/5' '开 SSH 隧道并等它就绪'
    $sshArgs = @()
    if (Test-Path $key) { $sshArgs += @('-i', $key, '-o', 'IdentitiesOnly=yes') }
    $sshArgs += @('-o','StrictHostKeyChecking=accept-new','-N','-L',($PanelPort.ToString() + ':127.0.0.1:' + $PanelPort),'-p',$SshPort.ToString(),$target)
    $script:tunnelProc = Start-Process -FilePath 'ssh' -ArgumentList $sshArgs -WindowStyle Hidden -PassThru
    if (Wait-Port $PanelPort 45) { Ok ('隧道通了：127.0.0.1:' + $PanelPort) }
    else { Bad '隧道没起来，先看下面面板能不能连上'; }
    $script:base = 'http://127.0.0.1:' + $PanelPort
}

# ---------------- 3. 连面板 ----------------
Step '3/5' '连接面板'
$sys = $null
for ($i = 0; $i -lt 20; $i++) {
    $sys = API '/api/system'
    if ($sys -ne $null) { break }
    Start-Sleep -Milliseconds 700
}
if ($sys -eq $null) {
    Bad ('连不上面板 ' + $script:base)
    Say '      → 可能是：服务器没装 mcauto / 服务没启动 / 端口不是 ' + $PanelPort
    Say '      → 服务器上执行： systemctl status mcauto-web'
    Read-Host '按回车关闭'; exit 1
}
Ok ('面板在线：' + $sys.platform + ' · 内存 ' + [math]::Round($sys.mem_total_mb/1024,1) + ' GB')

# ---------------- 4. 开服 ----------------
Step '4/5' ('检查实例 ' + $InstanceName)
$insts = API '/api/instances'
$mine = $null
if ($insts -ne $null) { $mine = $insts | Where-Object { $_.name -eq $InstanceName } | Select-Object -First 1 }

if ($mine -eq $null) {
    Say ('        没有 ' + $InstanceName + '，开始装 ' + $Flavor + ' ' + $McVersion + '（要几分钟，看进度别关窗口）…')
    if ($DryRun) { Bad 'DryRun：跳过安装' }
    else {
        $body = @{ kind = $Flavor; mc = $McVersion; name = $InstanceName; memory = $Memory; port = $ServerPort; recommend = $true }
        $res = API '/api/server' 'POST' $body
        if ($res -eq $null -or -not $res.task_id) { Bad '安装请求失败'; Read-Host '按回车关闭'; exit 1 }
        $tid = $res.task_id
        $last = ''
        $deadline = (Get-Date).AddMinutes(30)
        while ((Get-Date) -lt $deadline) {
            $t = API ('/api/tasks/' + $tid)
            if ($t -ne $null) {
                if ($t.state -ne $last) { Say ('        进度：' + $t.state); $last = $t.state }
                if ($t.state -eq 'ok') { Ok '服务端装好了'; break }
                if ($t.state -eq 'error') { Bad ('安装失败：' + $t.error); Read-Host '按回车关闭'; exit 1 }
            }
            Start-Sleep -Seconds 3
        }
        $mine = API ('/api/instances/' + $InstanceName)
    }
} else {
    Ok ('实例已存在：' + $mine.loaders + ' · 内存 ' + $mine.memory)
}

if (-not $DryRun) {
    $mine = API ('/api/instances/' + $InstanceName)
    if ($mine -eq $null) { Bad '读不到实例信息'; Read-Host '按回车关闭'; exit 1 }
    if ($mine.running) {
        Ok ('服务器已经在跑（pid ' + $mine.pid + '）')
    } else {
        Say '        启动服务器…'
        API ('/api/instances/' + $InstanceName + '/start') 'POST' @{} | Out-Null
        $deadline = (Get-Date).AddMinutes(3)
        $up = $false
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 2
            $mine = API ('/api/instances/' + $InstanceName)
            if ($mine -ne $null -and $mine.running) { $up = $true; break }
        }
        if ($up) { Ok ('服务器起来了（pid ' + $mine.pid + '，端口 ' + $mine.port + '）') }
        else { Bad '90 秒内没起来，去面板「控制台」看日志' }
    }
}

# ---------------- 5. 直连文件 ----------------
Step '5/5' '生成直连文件'
$openPanel = 'start "" powershell -NoProfile -WindowStyle Hidden -Command "$i=0; while($i -lt 40){ try{ $c=New-Object Net.Sockets.TcpClient; $c.Connect(''127.0.0.1'',' + $PanelPort + '); $c.Close(); Start-Process ''http://127.0.0.1:' + $PanelPort + '''; break } catch { Start-Sleep -Milliseconds 700 }; $i++ }"'
$openRdp = 'start "" powershell -NoProfile -WindowStyle Hidden -Command "$i=0; while($i -lt 40){ try{ $c=New-Object Net.Sockets.TcpClient; $c.Connect(''127.0.0.1'',' + $LocalRdpPort + '); $c.Close(); Start-Process ''mstsc'' ''/v:127.0.0.1:' + $LocalRdpPort + '''; break } catch { Start-Sleep -Milliseconds 700 }; $i++ }"'
$sshBase = '-o StrictHostKeyChecking=accept-new -p {0} {1}@{2}' -f $SshPort, $User, $ServerHost
$keyLine = 'set "KEY=%USERPROFILE%\.ssh\' + $keyName + '"'
$optLine = 'if exist "%KEY%" set "SSHOPT=-i "%KEY%" -o IdentitiesOnly=yes"'

Write-Cmd 'mcauto 面板（隧道）.cmd' @(
    '@echo off', 'setlocal', ('title mcauto panel - ' + $ServerHost), $keyLine, 'set "SSHOPT="', $optLine,
    'echo.', 'echo   这个黑窗口就是隧道，别关；关了就断。',
    ('echo   面板 http://127.0.0.1:' + $PanelPort + ' 会在隧道通了以后自动打开。'),
    'echo.', $openPanel,
    ('ssh %SSHOPT% -N -L ' + $PanelPort + ':127.0.0.1:' + $PanelPort + ' ' + $sshBase),
    'echo.', 'echo   [隧道已断开] 上面是 ssh 的说法，照它查。', 'pause'
)
Write-Cmd ('远程桌面 - ' + $ServerHost + '.cmd') @(
    '@echo off', 'setlocal', ('title remote desktop - ' + $ServerHost), $keyLine,
    ('echo   开隧道：本机 ' + $LocalRdpPort + ' 到服务器 ' + $RdpPort + '，通了自动弹远程桌面。'),
    'set "SSHOPT="', $optLine,
    ('start "mcauto-rdp-tunnel" cmd /k ssh %SSHOPT% -N -L ' + $LocalRdpPort + ':127.0.0.1:' + $RdpPort + ' ' + $sshBase),
    $openRdp
)
Write-Cmd ('Minecraft 直连 - ' + $ServerHost + '.cmd') @(
    '@echo off', 'setlocal', ('set "ADDR=' + $McAddr + '"'),
    'echo %ADDR%| clip', 'echo.', 'echo   地址 %ADDR% 已复制到剪贴板。',
    'echo   游戏里：多人游戏 -> 直接连接 -> 粘贴 -> 加入服务器。', 'echo.',
    'if exist "%ProgramFiles(x86)%\Minecraft Launcher\MinecraftLauncher.exe" start "" "%ProgramFiles(x86)%\Minecraft Launcher\MinecraftLauncher.exe"',
    'if exist "%ProgramFiles%\Minecraft Launcher\MinecraftLauncher.exe" start "" "%ProgramFiles%\Minecraft Launcher\MinecraftLauncher.exe"',
    'echo   （启动器没自动弹的话，手动开一下就行）', 'pause'
)

Say ''
Say '  ================ 开服成功 ================'
Say ('   面板      http://127.0.0.1:' + $PanelPort + '   （先双击「mcauto 面板（隧道）」）')
Say ('   游戏地址  ' + $McAddr)
Say ('   远程桌面  双击「远程桌面 - ' + $ServerHost + '」')
Say '  =========================================='
Say ''
Say '  给朋友的话，把下面三个文件发给他就行：'
Say '    mcauto 面板（隧道）.cmd / 远程桌面.cmd / Minecraft 直连.cmd'
Say '  他那边第一次要先配好免密登录：运行一次「配置这台电脑（一键远程）.cmd」。'
Say ''
Say '  想换成自己的域名/端口？用参数重新生成：'
Say '    -ServerHost mc.example.com -SshPort 2222 -McAddr mc.example.com:25565'
Say ''

if ($script:tunnelProc -ne $null -and -not $script:tunnelProc.HasExited) {
    Say '  面板隧道已在本机后台跑着，现在帮你打开面板…'
    Start-Process ('http://127.0.0.1:' + $PanelPort)
    Say '  （这个窗口可以留在这儿，关掉窗口隧道就断；想常驻就用桌面那个快捷方式）'
}
Read-Host '  按回车关闭'