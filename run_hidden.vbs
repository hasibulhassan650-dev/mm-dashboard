' run_hidden.vbs — run a PowerShell script with NO console window at all.
'
' Why this exists: a scheduled task that launches powershell.exe directly creates its console window the
' moment the process starts. -WindowStyle Hidden only hides it a fraction of a second later, which is the
' flash that shows up every time a job runs. wscript.exe is a GUI-subsystem program, so launching the
' script from it (with window style 0) means the console is created hidden from the very first frame.
'
' Usage:   wscript.exe //nologo //B run_hidden.vbs "C:\path\to\job.ps1"
' Exit :   the exit code of the PowerShell script, so Task Scheduler still records failures.

Option Explicit

Dim shell, cmd, code

If WScript.Arguments.Count < 1 Then
    WScript.Quit 2
End If

cmd = "powershell.exe -NoProfile -NoLogo -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & WScript.Arguments(0) & """"

Set shell = CreateObject("WScript.Shell")
code = shell.Run(cmd, 0, True)
WScript.Quit code
