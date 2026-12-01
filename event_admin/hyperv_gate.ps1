param(
    [Parameter(Mandatory)][ValidateSet("freeze","thaw")][string]$Action,
    [Parameter(Mandatory)][Guid]$VmId,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_-]+\$$')][string]$Share,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_.-]+\\[A-Za-z0-9_.-]+$')][string]$Account,
    [Parameter(Mandatory)][string]$Workspace
)
$ErrorActionPreference = 'Stop'

$vm = Get-VM -Id $VmId
$seatShare = Get-SmbShare -Name $Share
$localWorkspace = [IO.Path]::GetFullPath($Workspace).TrimEnd('\')
if ($seatShare.Path.TrimEnd('\') -ine $localWorkspace -or $seatShare.Special -or $seatShare.CachingMode -ne 'None') {
    throw 'Expected a dedicated non-special seat share pointing at the exact workspace, with offline caching disabled.'
}
if (-not (Get-SmbShareAccess -Name $Share | Where-Object {
    $_.AccountName -ieq $Account -and $_.AccessControlType -eq 'Allow' -and $_.AccessRight -in 'Change','Full'
})) {
    throw 'Seat account requires its explicit change ACE on the dedicated share.'
}
$deny = Get-SmbShareAccess -Name $Share | Where-Object {
    $_.AccountName -ieq $Account -and $_.AccessControlType -eq 'Deny'
}
if ($Action -eq 'freeze') {
    if (-not $deny) {
        Block-SmbShareAccess -Name $Share -AccountName $Account -Force | Out-Null
    }
    if ($vm.State -eq 'Running') {
        Suspend-VM -VM $vm | Out-Null
    }
    if ((Get-VM -Id $VmId).State -notin 'Paused','Off','Saved') {
        throw 'VM has not stopped executing.'
    }
    Get-SmbSession | Where-Object { $_.ClientUserName -ieq $Account } |
        Close-SmbSession -Force
    $prefix = $localWorkspace + '\'
    $open = Get-SmbOpenFile | Where-Object {
        $_.Path -and ($_.Path -ieq $localWorkspace -or $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase))
    }
    if ($open) {
        throw 'A client still holds a seat workspace handle.'
    }
}
else {
    if ($vm.State -ne 'Paused') {
        throw 'Prepare and pause the VM before opening a development window.'
    }
    try {
        if ($deny) {
            Unblock-SmbShareAccess -Name $Share -AccountName $Account -Force | Out-Null
        }
        Resume-VM -VM $vm | Out-Null
        if ((Get-VM -Id $VmId).State -ne 'Running') { throw 'VM has not resumed.' }
    }
    catch {
        Block-SmbShareAccess -Name $Share -AccountName $Account -Force | Out-Null
        throw
    }
}
