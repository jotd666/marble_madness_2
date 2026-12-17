@echo off
cd /D %~pd0

..\assets\amiga\import_amiga_logs.py ..\data --delete
rem ..\assets\amiga\convert_graphics.py

wmake.py -m ..\makefile.am


