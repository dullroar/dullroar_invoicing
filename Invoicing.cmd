@echo off
rem Start the invoicing GUI on Windows. Double-click this file or a shortcut to it.
rem "%~dp0." is the folder of this file. The dot stops the last backslash from escaping the quote.
rem inv-gui is a GUI script, so Python opens no console window.
start "" /min uv run --project "%~dp0." inv-gui
