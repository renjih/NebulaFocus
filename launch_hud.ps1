$ErrorActionPreference = "SilentlyContinue"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$hudFile = Join-Path $dir "nebula_focus.html"

if (-not (Test-Path -LiteralPath $hudFile)) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show("未找到 nebula_focus.html：`n$hudFile", "NebulaFocus")
    exit 1
}

Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like "*nebula_hud_srv.ps1*" } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Milliseconds 200

$srvScript = Join-Path $env:TEMP "nebula_hud_srv.ps1"
$escapedHud = $hudFile.Replace("'", "''")
$srvCode = @'
$ErrorActionPreference = 'SilentlyContinue'
$hudPath = '__HUD_PATH__'
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class Win32HudCtl {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int n);
    [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int n, int v);
    [DllImport("user32.dll")] public static extern bool SetLayeredWindowAttributes(IntPtr h, uint k, byte a, uint f);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);

    public static IntPtr FindHudWindow() {
        IntPtr found = IntPtr.Zero;
        EnumWindows((hWnd, lParam) => {
            if (!IsWindowVisible(hWnd)) return true;
            var sb = new StringBuilder(256);
            GetWindowText(hWnd, sb, 256);
            var t = sb.ToString();
            // Exact match only: an Edge --app window's title is exactly the page title, while a
            // normal browser window appends " - ... Microsoft Edge", so ordinary tabs never match.
            if (t == "NEBULA · FOCUS — 3D 银河星域桌面注意力挂件" || t == "NEBULA-FOCUS Overlay") {
                found = hWnd;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@

$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add('http://127.0.0.1:8765/')
$listener.Start()
while ($listener.IsListening) {
    $ctx = $listener.GetContext()
    $req = $ctx.Request
    $res = $ctx.Response
    $path = $req.Url.AbsolutePath
    if ($path -eq '/healthz') {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes('{"status":"ok","mode":"powershell_fallback"}')
        $res.ContentType = 'application/json; charset=utf-8'
    } elseif ($path -eq '/api/resize') {
        $w = [int]($req.QueryString['w'])
        $h = [int]($req.QueryString['h'])
        if ($w -lt 360) { $w = 1100 }
        if ($h -lt 320) { $h = 680 }
        $hwnd = [Win32HudCtl]::FindHudWindow()
        if ($hwnd -ne [IntPtr]::Zero) {
            if ([Win32HudCtl]::IsZoomed($hwnd)) { [Win32HudCtl]::ShowWindow($hwnd, 9) | Out-Null }
            $rc = New-Object Win32HudCtl+RECT
            [Win32HudCtl]::GetWindowRect($hwnd, [ref]$rc) | Out-Null
            [Win32HudCtl]::SetWindowPos($hwnd, [IntPtr]::Zero, $rc.Left, $rc.Top, $w, $h, 0x0014) | Out-Null
        }
        $bytes = [System.Text.Encoding]::UTF8.GetBytes("{""ok"":true,""w"":$w,""h"":$h}")
        $res.ContentType = 'application/json'
    } elseif ($path -eq '/api/move') {
        $dx = [int]($req.QueryString['dx'])
        $dy = [int]($req.QueryString['dy'])
        $hwnd = [Win32HudCtl]::FindHudWindow()
        if ($hwnd -ne [IntPtr]::Zero) {
            if ([Win32HudCtl]::IsZoomed($hwnd)) { [Win32HudCtl]::ShowWindow($hwnd, 9) | Out-Null }
            $rc = New-Object Win32HudCtl+RECT
            [Win32HudCtl]::GetWindowRect($hwnd, [ref]$rc) | Out-Null
            $cw = $rc.Right - $rc.Left
            $ch = $rc.Bottom - $rc.Top
            [Win32HudCtl]::SetWindowPos($hwnd, [IntPtr]::Zero, ($rc.Left + $dx), ($rc.Top + $dy), $cw, $ch, 0x0014) | Out-Null
        }
        $bytes = [System.Text.Encoding]::UTF8.GetBytes('{"ok":true}')
        $res.ContentType = 'application/json'
    } else {
        $bytes = [System.IO.File]::ReadAllBytes($hudPath)
        $res.ContentType = 'text/html; charset=utf-8'
    }
    $res.ContentLength64 = $bytes.Length
    $res.OutputStream.Write($bytes, 0, $bytes.Length)
    $res.Close()
}
'@
$srvCode = $srvCode.Replace('__HUD_PATH__', $escapedHud)
[System.IO.File]::WriteAllText($srvScript, $srvCode, [System.Text.Encoding]::UTF8)
Start-Process powershell -WindowStyle Hidden -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $srvScript)
Start-Sleep -Milliseconds 900

$edge = @(
    (Join-Path $env:ProgramFiles "Microsoft\Edge\Application\msedge.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Microsoft\Edge\Application\msedge.exe")
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { $edge = "msedge.exe" }

# Open the window parked off-screen; it is moved into view only after the page has painted,
# so the user never sees Edge's blank/black start-up frame.
$parkX = -20000
Start-Process $edge -ArgumentList @("--app=http://127.0.0.1:8765/?mode=fallback", "--window-size=1100,680", "--window-position=$parkX,$parkX") | Out-Null

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class Win32HudInit {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int n);
    [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int n, int v);
    [DllImport("user32.dll")] public static extern bool SetLayeredWindowAttributes(IntPtr h, uint k, byte a, uint f);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

    public const string HudTitle = "NEBULA · FOCUS — 3D 银河星域桌面注意力挂件";

    public static string TitleOf(IntPtr hWnd) {
        var sb = new StringBuilder(256);
        GetWindowText(hWnd, sb, 256);
        return sb.ToString();
    }

    public static IntPtr FindHudWindow() {
        IntPtr found = IntPtr.Zero;
        EnumWindows((hWnd, lParam) => {
            if (!IsWindowVisible(hWnd)) return true;
            var t = TitleOf(hWnd);
            // Exact match only: an Edge --app window's title is exactly the page title, while a
            // normal browser window appends " - ... Microsoft Edge", so ordinary tabs never match.
            if (t == "NEBULA · FOCUS — 3D 银河星域桌面注意力挂件" || t == "NEBULA-FOCUS Overlay") {
                found = hWnd;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    // The window this launcher opened is the only Chromium window parked far off-screen.
    public static IntPtr FindParkedWindow(int beyond) {
        IntPtr found = IntPtr.Zero;
        EnumWindows((hWnd, lParam) => {
            if (!IsWindowVisible(hWnd)) return true;
            var cls = new StringBuilder(64);
            GetClassName(hWnd, cls, 64);
            if (!cls.ToString().StartsWith("Chrome_WidgetWin")) return true;
            RECT r;
            if (GetWindowRect(hWnd, out r) && r.Left <= beyond && r.Top <= beyond) {
                found = hWnd;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
# 1) Find our window: first the one parked off-screen; if Edge ignored the position, the exact-title app window.
$hwnd = [IntPtr]::Zero
$waitUntil = (Get-Date).AddSeconds(15)
while ($hwnd -eq [IntPtr]::Zero -and (Get-Date) -lt $waitUntil) {
    $hwnd = [Win32HudInit]::FindParkedWindow($parkX / 2)
    if ($hwnd -eq [IntPtr]::Zero) { $hwnd = [Win32HudInit]::FindHudWindow() }
    if ($hwnd -eq [IntPtr]::Zero) { Start-Sleep -Milliseconds 200 }
}
if ($hwnd -ne [IntPtr]::Zero) {
    # 2) Make it fully transparent, then move it to its final place. It is invisible but on-screen,
    #    so the browser keeps rendering it (fully off-screen windows may be throttled).
    if ([Win32HudInit]::IsZoomed($hwnd)) { [Win32HudInit]::ShowWindow($hwnd, 9) | Out-Null }
    $ex = [Win32HudInit]::GetWindowLong($hwnd, -20)
    [Win32HudInit]::SetWindowLong($hwnd, -20, ($ex -bor 0x80000)) | Out-Null
    [Win32HudInit]::SetLayeredWindowAttributes($hwnd, 0, 0, 2) | Out-Null
    [Win32HudInit]::SetWindowPos($hwnd, [IntPtr]::Zero, 120, 80, 1100, 680, 0x0014) | Out-Null
    # 3) Wait (max 10s) until the page has loaded (window title = page title) and painted, then fade it in.
    $readyBy = (Get-Date).AddSeconds(10)
    while ([Win32HudInit]::TitleOf($hwnd) -ne [Win32HudInit]::HudTitle -and (Get-Date) -lt $readyBy) {
        Start-Sleep -Milliseconds 150
    }
    Start-Sleep -Milliseconds 900
    [Win32HudInit]::SetLayeredWindowAttributes($hwnd, 0, 234, 2) | Out-Null
}

# Once the HUD window is closed, stop the fallback server so nothing keeps running in the background.
if ($hwnd -ne [IntPtr]::Zero) {
    while ([Win32HudInit]::IsWindow($hwnd)) { Start-Sleep -Seconds 2 }
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like "*nebula_hud_srv.ps1*" } | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
