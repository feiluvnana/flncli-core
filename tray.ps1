# The flncli tray icon for Windows. It only reads .menu-state: no network, no model. Uses parts that come with Windows.
param([Parameter(Mandatory)][string]$State)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$one = New-Object System.Threading.Mutex($false, 'flncli-tray')
# Wait for one that is just closing. Only one icon at a time
try { if (-not $one.WaitOne(15000)) { exit } } catch [System.Threading.AbandonedMutexException] { }
$file = Join-Path $State '.menu-state'; $quit = Join-Path $State '.menu-quit'
$script:known = $null; $script:last = ''; $script:url = ''; $script:key = ''; $script:words = $null
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Text = 'flncli'; $icon.Visible = $true

function W([string]$english) { $t = $script:words.$english; if ($t) { $t } else { $english } }
function Show-Page([string]$key) {
    if ($script:url -like 'http://127.0.0.1:*') {
        $to = $script:url; if ($key) { $to += '#' + [uri]::EscapeDataString($key) }
        Start-Process $to
    }
}
function Add-Row($menu, [string]$text, [string]$key) {
    $row = $menu.Items.Add($text.Replace('&', '&&')); $row.Tag = $key
    $row.add_Click({ param($s, $e) Show-Page ([string]$s.Tag) })
}
function Add-Head($menu, [string]$text) { $menu.Items.Add($text).Enabled = $false }

function Update-Icon {
    if (Test-Path $quit) { $icon.Visible = $false; [System.Windows.Forms.Application]::Exit(); return }
    if (-not (Test-Path $file)) { return }
    try { $text = [IO.File]::ReadAllText($file); if ($text -eq $script:last) { return }; $m = $text | ConvertFrom-Json } catch { return }
    $script:last = $text; $script:url = $m.url; $script:words = $m.words; $you = @($m.you)
    $icon.Text = "flncli: $($you.Count) $(W 'waiting for you')"
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    if ($m.trouble) { Add-Head $menu "! $($m.trouble)" }
    Add-Head $menu "$(W 'Your turn') ($($you.Count))"
    foreach ($i in ($you | Select-Object -First 7)) { Add-Row $menu "$(if ($i.urgent) { '! ' })$($i.title)   $($i.sub)" $i.key }
    if ($you.Count -gt 7) { Add-Row $menu "$($you.Count - 7) $(W 'more')..." '' }
    if (@($m.working).Count) { Add-Head $menu "$(W 'Assistant is working') ($(@($m.working).Count))" }
    [void]$menu.Items.Add('-')
    Add-Row $menu (W 'Open the page') ''
    Add-Row $menu (W 'Practice') 'practice'
    if (-not $m.listening) { Add-Head $menu (W 'Assistant is off: open it on the page') }
    $hide = $menu.Items.Add((W 'Hide this icon')); $hide.add_Click({ $icon.Visible = $false; [System.Windows.Forms.Application]::Exit() })
    $icon.ContextMenuStrip = $menu
    if ($m.quiet) { return }  # what comes at night is told once in the morning
    $now = @{}; foreach ($i in $you) { $now[$i.key] = $i.title }
    if ($null -ne $script:known -and $m.notify) {
        $new = @($you | Where-Object { -not $script:known.ContainsKey($_.key) })
        if ($new.Count -eq 1) { $script:key = $new[0].key; $icon.ShowBalloonTip(5000, $new[0].title, "$($new[0].sub) ", 'Info') }
        elseif ($new.Count) { $script:key = ''; $icon.ShowBalloonTip(5000, "$($new.Count) $(W 'new things need you')", (($new | ForEach-Object title) -join ', '), 'Info') }
    }
    $script:known = $now
}
$icon.add_BalloonTipClicked({ Show-Page $script:key })
$icon.add_DoubleClick({ Show-Page '' })
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000; $timer.add_Tick({ Update-Icon }); $timer.Start()
Update-Icon
[System.Windows.Forms.Application]::Run()
$icon.Dispose()
