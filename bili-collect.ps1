param(
 [Parameter(Mandatory)][ValidatePattern('^[1-9][0-9]{0,18}$')][string]$Uid,
 [ValidateRange(1,500)][int]$Limit=50,
 [Parameter(Mandatory)][string]$SessionDir,
 [string]$PlaywrightCore=(Join-Path $PSScriptRoot 'node_modules/playwright-core'),
 [string]$Python=(Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
 [switch]$LoginOnly,[switch]$Refresh
)
$ErrorActionPreference='Stop'
$core=(Resolve-Path -LiteralPath $PlaywrightCore).Path
$session=[IO.Path]::GetFullPath($SessionDir,$PWD.Path)
if ($session.StartsWith($PSScriptRoot + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase) -or $session -eq $PSScriptRoot) {throw "请使用仓库外的专用会话目录"}
$parent = Split-Path -Parent $session
if (-not (Test-Path -LiteralPath $parent)) {New-Item -ItemType Directory -Path $parent | Out-Null}
if ((Get-Item -LiteralPath $parent).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw '专用目录的上级不能是链接'}
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
if (-not (Test-Path -LiteralPath $session)) {
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetAccessRuleProtection($true,$false)
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        $sid,'FullControl','ContainerInherit, ObjectInherit','None','Allow'))
    [IO.FileSystemAclExtensions]::Create([IO.DirectoryInfo]::new($session),$acl)
}
if ((Get-Item -LiteralPath $session).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw '专用目录不能是链接'}
$actual = Get-Acl -LiteralPath $session
$others = @($actual.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) |
    Where-Object { $_.AccessControlType -eq 'Allow' -and $_.IdentityReference -ne $sid })
if (-not $actual.AreAccessRulesProtected -or $others.Count) {throw '专用目录存在其他访问权限，已停止，未修改权限。'}
$scripts=Join-Path $PSScriptRoot 'scripts'
$out=Join-Path $PWD "bili-$Uid-web-$Limit"
$manifest=Join-Path $out 'manifest.json'
$previous=if(Test-Path -LiteralPath $manifest){(Get-Item -LiteralPath $manifest).LastWriteTimeUtc.Ticks}else{0}
& node "$scripts/bili_web.cjs" $core $session $Uid $Limit $out $LoginOnly.IsPresent $Refresh.IsPresent
$code=$LASTEXITCODE
if (!$LoginOnly -and (Test-Path -LiteralPath $manifest) -and (Get-Item -LiteralPath $manifest).LastWriteTimeUtc.Ticks -ne $previous) {
 & $Python -B "$scripts/bili_web_export.py" $out $Uid $Limit
 if ($LASTEXITCODE) {$code=$LASTEXITCODE}
 & $Python -B "$scripts/bilibili_report.py" --root $out
 if ($LASTEXITCODE) {exit $LASTEXITCODE}
}
exit $code
