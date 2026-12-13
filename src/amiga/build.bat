@echo off
cd /D %~pd0\..
echo %CD%
..\assets\amiga\import_amiga_logs.py ..\data --delete
..\assets\amiga\convert_graphics.py

wmake.py -m ..\makefile.am


