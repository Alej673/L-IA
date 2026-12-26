Set WshShell = CreateObject("WScript.Shell")

' 1. Arrancar el backend usando python.exe normal, pero el "0" lo hace 100% invisible
WshShell.CurrentDirectory = "C:\Users\ACER\Desktop\L-IA proyecto\L-IA"
WshShell.Run Chr(34) & "C:\Users\ACER\Desktop\L-IA proyecto\L-IA\venv\Scripts\python.exe" & Chr(34) & " -m uvicorn api:app --port 10500", 0

' 2. Arrancar la interfaz gráfica de Tauri (también oculta con "0")
WshShell.CurrentDirectory = "C:\Users\ACER\Desktop\L-IA proyecto\L-IA\lia-interfaz\src-tauri\target\release"
WshShell.Run Chr(34) & "C:\Users\ACER\Desktop\L-IA proyecto\L-IA\lia-interfaz\src-tauri\target\release\app.exe" & Chr(34), 0

Set WshShell = Nothing