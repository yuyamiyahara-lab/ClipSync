Option Explicit

Dim shell, fso, folder, pathFile, pythonw, command
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
pathFile = folder & "\pythonw.path"

If Not fso.FileExists(pathFile) Then
  MsgBox "pythonw.path was not found. Copy pythonw.path.example and write the full path to pc\.venv\Scripts\pythonw.exe. See README.md.", vbCritical, "ClipBridge"
  WScript.Quit 1
End If

Dim stream
Set stream = fso.OpenTextFile(pathFile, 1)
If stream.AtEndOfStream Then
  stream.Close
  MsgBox "pythonw.path is empty. Write the full path to pc\.venv\Scripts\pythonw.exe on the first line. See README.md.", vbCritical, "ClipBridge"
  WScript.Quit 1
End If
pythonw = Trim(stream.ReadLine)
stream.Close
If pythonw = "" Or Not fso.FileExists(pythonw) Then
  MsgBox "pythonw.exe was not found. Write its full path on the first line of pythonw.path. See README.md.", vbCritical, "ClipBridge"
  WScript.Quit 1
End If

command = """" & pythonw & """ """ & folder & "\main.py"""
shell.Run command, 0, False
