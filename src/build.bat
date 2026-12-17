@echo off
cd /D %~pd0
copy /Y K:\jff\AmigaHD\PROJETS\GameRelocs\MarbleMadness2\marble_madness_2.s
..\tools\generate_patches.py
rem ..\assets\amiga\import_amiga_logs.py ..\data --delete
rem ..\assets\amiga\convert_graphics.py

wmake.py -m ..\makefile.am


