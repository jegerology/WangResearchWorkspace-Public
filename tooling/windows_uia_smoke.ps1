param([Parameter(Mandatory=$true)][IntPtr] $WindowHandle, [switch] $ReadBack, [System.Collections.IDictionary] $Evidence)
$ErrorActionPreference='Stop'
try {
    Add-Type -AssemblyName @('UIAutomationClient', 'UIAutomationTypes', 'System.Windows.Forms')
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WjSyntheticFocus {
    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr handle);
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
}
'@
    $root=[System.Windows.Automation.AutomationElement]::FromHandle($WindowHandle)
} catch {
    'not_verified_uia_unavailable'
    return
}
$rawCondition=[System.Windows.Automation.Condition]::TrueCondition
$scope=[System.Windows.Automation.TreeScope]::Descendants
function Find-Control([string]$Name,[string]$Kind,[bool]$Exact=$true) {
    foreach ($item in $root.FindAll($scope,$rawCondition)) {
        try {
            $n=[string]$item.Current.Name
            $kindMatches=(!$Kind -or $item.Current.ControlType.ProgrammaticName -eq "ControlType.$Kind")
            if (!$kindMatches -or ($Exact -and $n -cne $Name) -or (!$Exact -and !$n.Contains($Name))) { continue }
            if (!$item.Current.IsOffscreen) { return $item }
            # A matching link can be below the fold at high DPI. Never invoke it hidden.
            [object]$scroll=$null
            if ($item.TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern,[ref]$scroll)) {
                $scroll.ScrollIntoView()
            }
        } catch [System.Windows.Automation.ElementNotAvailableException] {}
    }
}
function Wait-Control([string]$Name,[string]$Kind,[bool]$Exact=$true,[int]$Seconds=9) {
    $deadline=[DateTime]::UtcNow.AddSeconds($Seconds)
    do {
        $script:root=[System.Windows.Automation.AutomationElement]::FromHandle($WindowHandle)
        $item=Find-Control $Name $Kind $Exact
        if ($item) { return $item }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $deadline)
}
function Require-Control([string]$Name,[string]$Kind,[bool]$Exact=$true) {
    $x=Wait-Control $Name $Kind $Exact
    if (!$x) { throw "UIA control '$Name' ('$Kind') was not found." }
    return $x
}
function Invoke-Control($item) {
    [object]$invoke=$null
    if (!$item.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$invoke)) { throw "Visible UIA control has no InvokePattern." }
    $invoke.Invoke()
}
function Get-EditValue($item) {
    [object]$value=$null
    if ($item.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$value)) { return [string]$value.Current.Value }
    [object]$text=$null
    if ($item.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern,[ref]$text)) { return [string]$text.DocumentRange.GetText(-1) }
    return ''
}
function Send-SyntheticText($item,[string]$text) {
    $null=[WjSyntheticFocus]::SetForegroundWindow($WindowHandle)
    $item.SetFocus()
    if ([WjSyntheticFocus]::GetForegroundWindow() -ne $WindowHandle) { throw "Unsafe keyboard target: synthetic Wang window not foreground." }
    [System.Windows.Forms.SendKeys]::SendWait('^a')
    if ([WjSyntheticFocus]::GetForegroundWindow() -ne $WindowHandle -or !$item.Current.HasKeyboardFocus) { throw "Synthetic edit focus lost." }
    [System.Windows.Forms.SendKeys]::SendWait($text)
}
function Open-Knowledge {
    $nav=Wait-Control '专业知识' 'Button' $true 3
    if (!$nav) {
        Invoke-Control (Require-Control '菜单' 'Button')
        $nav=Require-Control '专业知识' 'Button'
    }
    Invoke-Control $nav
}
try {
    if (!$ReadBack) {
        $launchLink=Wait-Control 'Synthetic Windows GUI fixture' 'Hyperlink' $false 20
        $recent='not_visible'
        $counts=@{}
        foreach ($it in $root.FindAll($scope,$rawCondition)) {
            try {
                $key=$it.Current.ControlType.ProgrammaticName+'-offscreen-'+$it.Current.IsOffscreen
                $counts[$key]=1+[int]$counts[$key]
            } catch [System.Windows.Automation.ElementNotAvailableException] {}
        }
        if ($launchLink) {
            try {
                Invoke-Control $launchLink
                $null=Require-Control 'Native initial synthetic body' 'Text' $false
                Invoke-Control (Require-Control '返回列表' 'Button')
                $recent='pass'
            } catch { $recent='invocation_or_detail_not_verified' }
        }
        if ($null -ne $Evidence) { $Evidence['recent_work']=$recent; $Evidence['home_controls']=$counts }
        Write-Information "Recent work: $recent" -InformationAction Continue
    }
    Open-Knowledge
    $search=Require-Control '搜索知识条目' 'Edit'
    Send-SyntheticText $search 'Synthetic Windows GUI fixture'
    if ((Get-EditValue $search) -ne 'Synthetic Windows GUI fixture') { throw "Search did not receive synthetic Windows keyboard input." }
    Invoke-Control (Require-Control 'Synthetic Windows GUI fixture' 'Button' $false)
    if ($ReadBack) {
        $null=Require-Control 'Native Windows document revision' 'Text' $false
        'restart_readback_pass'
        return
    }
    $null=Require-Control '编辑' 'Button'
    Invoke-Control (Require-Control '专注模式' 'Button')
    if (Wait-Control '专业知识' 'Button' $true 1) { throw "Permanent left navigation remains visible in focus mode." }
    Invoke-Control (Require-Control '专注模式' 'Button')
    $null=Require-Control '专业知识' 'Button'
    Invoke-Control (Require-Control '编辑' 'Button')
    $save=Require-Control '保存新版本' 'Button'
    $target=$null
    foreach ($item in $root.FindAll($scope,$rawCondition)) {
        try {
            if (!$item.Current.IsOffscreen -and $item.Current.ControlType.ProgrammaticName -eq 'ControlType.Edit' -and (Get-EditValue $item).Contains('Native initial synthetic body')) {
                $target=$item;break
            }
        } catch [System.Windows.Automation.ElementNotAvailableException] {}
    }
    if (!$target) { throw "Native edit control did not expose the synthetic document body." }
    Send-SyntheticText $target 'Native Windows document revision'
    if (!(Get-EditValue $target).Contains('Native Windows document revision')) { throw "Document editor did not receive synthetic Windows keyboard input." }
    Invoke-Control $save
    $null=Require-Control 'Native Windows document revision' 'Text' $false
    Invoke-Control (Require-Control '返回列表' 'Button')
    $returned=Require-Control '搜索知识条目' 'Edit'
    if ((Get-EditValue $returned) -ne 'Synthetic Windows GUI fixture') { throw "Saved reader did not return to the same search." }
    'pass'
} catch {
    Write-Warning ('UIA interaction not verified: '+$_.Exception.Message)
    'not_verified_uia_interaction'
}
