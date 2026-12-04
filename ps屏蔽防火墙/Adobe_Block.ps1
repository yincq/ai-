# 1. 检查管理员权限
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "========================================================" -ForegroundColor Red
    Write-Host "[错误] 需要管理员权限才能修改防火墙和 Hosts 文件。" -ForegroundColor Red
    Write-Host "请关闭此窗口，右键点击【点我运行.bat】，选择【以管理员身份运行】。" -ForegroundColor Yellow
    Write-Host "========================================================" -ForegroundColor Red
    exit
}

# 2. 基础配置（如 Adobe 安装在 D 盘等其他路径，请修改下方引号内的路径）
$RulePrefix  = "Adobe_Block_Rule"
$HostsFile   = "$env:SystemRoot\System32\drivers\etc\hosts"
$HostsBackup = "$env:SystemRoot\System32\drivers\etc\hosts.bak"
$TargetDirs  = @(
    "C:\Program Files\Adobe",
    "C:\Program Files (x86)\Adobe"
)

# Adobe 全系屏蔽域名列表（官网、正版验证、遥测、登录、更新）
$AdobeDomains = @(
    "adobe.com",
    "www.adobe.com",
    "activate.adobe.com",
    "practivate.adobe.com",
    "ereg.adobe.com",
    "activate-sea.adobe.com",
    "activate-sjc0.adobe.com",
    "wwis-dubc1-vip60.adobe.com",
    "lmlicenses.wip4.adobe.com",
    "lm.licenses.adobe.com",
    "na1r.services.adobe.com",
    "hlrcv.stage.adobe.com",
    "genuine.adobe.com",
    "prod.adobegenuine.com",
    "cc-api-data.adobe.io",
    "ic.adobe.io",
    "p13n.adobe.io",
    "lcs-cops.adobe.io",
    "guzg78logz.adobe.io",
    "2ftem87osk.adobe.io",
    "b5kbg2ggog.adobe.io",
    "adobelogin.com",
    "ims-na1.adobelogin.com",
    "adobeid-na1.services.adobe.com",
    "adobe-dns.adobe.com",
    "adobe-dns-2.adobe.com",
    "adobe-dns-3.adobe.com",
    "adobe-dns-4.adobe.com",
    "ccmdls.adobe.com",
    "swupmf.adobe.com",
    "swupdl.adobe.com",
    "armmf.adobe.com",
    "ardownload2.adobe.com",
    "get3.adobe.com"
)

function Clean-HostsBlock {
    if (Test-Path $HostsFile) {
        Set-ItemProperty -Path $HostsFile -Name IsReadOnly -Value $false -ErrorAction SilentlyContinue
        $content = Get-Content -Path $HostsFile -Raw -ErrorAction SilentlyContinue
        if ($null -eq $content) { $content = "" }
        $pattern = "(?s)\r?\n?# $RulePrefix START.*?# $RulePrefix END\r?\n?"
        $newContent = ($content -replace $pattern, "").TrimEnd()
        Set-Content -Path $HostsFile -Value $newContent -Encoding ASCII
    }
}

function Check-Status {
    Write-Host "`n---------------- [1/4] 防火墙规则检测 ----------------" -ForegroundColor Cyan
    $rules = Get-NetFirewallRule -DisplayName "$RulePrefix*" -ErrorAction SilentlyContinue
    if ($rules) {
        Write-Host "[已启用] 检测到 $($rules.Count) 条 Adobe 防火墙出站拦截规则。" -ForegroundColor Green
    } else {
        Write-Host "[未启用] 未检测到相关的防火墙拦截规则。" -ForegroundColor Yellow
    }

    Write-Host "`n---------------- [2/4] 防火墙服务检测 ----------------" -ForegroundColor Cyan
    $svc = Get-Service -Name "MpsSvc" -ErrorAction SilentlyContinue
    if ($svc -and $svc.Status -eq "Running") {
        Write-Host "[正常] Windows Defender 防火墙服务正在运行。" -ForegroundColor Green
    } else {
        Write-Host "[警告] Windows Defender 防火墙服务未运行，拦截规则可能不会生效！" -ForegroundColor Red
    }

    Write-Host "`n---------------- [3/4] Hosts 文件检测 ----------------" -ForegroundColor Cyan
    $hostsText = Get-Content -Path $HostsFile -Raw -ErrorAction SilentlyContinue
    if ($hostsText -match "# $RulePrefix START") {
        Write-Host "[已写入] Hosts 文件中已包含 Adobe 全系域名屏蔽区块。" -ForegroundColor Green
    } else {
        Write-Host "[未写入] Hosts 文件中未发现 Adobe 屏蔽区块。" -ForegroundColor Yellow
    }

    Write-Host "`n---------------- [4/4] Hosts 拦截实测 ----------------" -ForegroundColor Cyan
    try {
        $ips = [System.Net.Dns]::GetHostAddresses("genuine.adobe.com") | ForEach-Object { $_.IPAddressToString }
        if ($ips -contains "0.0.0.0" -or $ips -contains "127.0.0.1") {
            Write-Host "[已生效] 实测 genuine.adobe.com 已被成功拦截（解析为 0.0.0.0）。" -ForegroundColor Green
        } else {
            Write-Host "[未生效] genuine.adobe.com 仍解析到外部 IP ($($ips -join ', '))。" -ForegroundColor Red
        }
    } catch {
        Write-Host "[已生效] 实测 genuine.adobe.com 无法连接/已被拦截。" -ForegroundColor Green
    }
    Write-Host ""
    Read-Host "按回车键返回主菜单"
}

function Enable-Block {
    Write-Host "`n[1/3] 正在清理旧的 Adobe 防火墙规则..." -ForegroundColor Cyan
    Get-NetFirewallRule -DisplayName "$RulePrefix*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue

    Write-Host "[2/3] 正在扫描目录并添加防火墙出站拦截（可能需要几秒钟）..." -ForegroundColor Cyan
    $count = 0
    foreach ($dir in $TargetDirs) {
        if (Test-Path $dir) {
            Write-Host "  正在扫描: $dir"
            $exes = Get-ChildItem -Path $dir -Filter "*.exe" -Recurse -ErrorAction SilentlyContinue
            foreach ($exe in $exes) {
                $count++
                New-NetFirewallRule -DisplayName "${RulePrefix}_${count}_$($exe.Name)" -Direction Outbound -Program $exe.FullName -Action Block -Enabled True | Out-Null
            }
        } else {
            Write-Host "  [跳过] 未找到目录: $dir" -ForegroundColor DarkGray
        }
    }
    Write-Host "[完成] 共添加了 $count 条程序出站拦截规则。" -ForegroundColor Green

    Write-Host "[3/3] 正在备份并写入 Adobe 全系域名到 Hosts..." -ForegroundColor Cyan
    if (-not (Test-Path $HostsBackup)) {
        Copy-Item -Path $HostsFile -Destination $HostsBackup -Force
    }
    Clean-HostsBlock
    Set-ItemProperty -Path $HostsFile -Name IsReadOnly -Value $false -ErrorAction SilentlyContinue

    $blockLines = @("", "# $RulePrefix START")
    foreach ($domain in $AdobeDomains) {
        $blockLines += "0.0.0.0 $domain"
    }
    $blockLines += "# $RulePrefix END"
    Add-Content -Path $HostsFile -Value $blockLines -Encoding ASCII

    ipconfig /flushdns | Out-Null
    Write-Host "[完成] Hosts 已写入 $($AdobeDomains.Count) 条 Adobe 域名拦截，并已刷新 DNS。" -ForegroundColor Green
    Write-Host ""
    Read-Host "全部完成！按回车键返回主菜单，建议选择 [1] 验证状态"
}

function Disable-Block {
    Write-Host "`n正在删除所有 Adobe 防火墙拦截规则..." -ForegroundColor Cyan
    Get-NetFirewallRule -DisplayName "$RulePrefix*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
    Write-Host "正在清理 Hosts 文件中的 Adobe 屏蔽区块..." -ForegroundColor Cyan
    Clean-HostsBlock
    ipconfig /flushdns | Out-Null
    Write-Host "[完成] 已解除所有拦截并还原系统设置。" -ForegroundColor Green
    Write-Host ""
    Read-Host "按回车键返回主菜单"
}

while ($true) {
    Clear-Host
    Write-Host "========================================================" -ForegroundColor Cyan
    Write-Host "         Adobe 全系联网拦截与状态检测工具 (中文版)" -ForegroundColor White
    Write-Host "========================================================" -ForegroundColor Cyan
    Write-Host "  [1] 自动检测当前屏蔽状态 (防火墙 + 服务 + Hosts + 实测)"
    Write-Host "  [2] 一键启用全面拦截 (防火墙出站 + 屏蔽所有 Adobe 域名)"
    Write-Host "  [3] 一键解除所有拦截 (删除防火墙规则 + 还原 Hosts)"
    Write-Host "  [0] 退出脚本"
    Write-Host "========================================================" -ForegroundColor Cyan
    $choice = Read-Host "请输入数字 0-3 并按回车"

    switch ($choice) {
        "1" { Check-Status }
        "2" { Enable-Block }
        "3" { Disable-Block }
        "0" { exit }
    }
}