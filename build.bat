@echo off
title Compilazione MidiScorePlayer x64

echo [1/4] Creazione ambiente virtuale isolato...
python -m venv venv
if errorlevel 1 (
    echo Errore: Python non trovato. Assicurati di averlo installato e aggiunto al PATH.
    pause
    exit /b 1
)
call venv\Scripts\activate

echo [2/4] Aggiornamento pip e installazione librerie...
python -m pip install --upgrade pip
pip install PyQt6 mido python-rtmidi pyinstaller

echo [3/4] Compilazione eseguibile Windows 64-bit...
pyinstaller --noconfirm --onefile --windowed ^
    --hidden-import=mido.backends.rtmidi ^
    --name="MidiScorePlayer_x64" ^
    midi_player.py

echo [4/4] Pulizia file temporanei di compilazione...
rmdir /s /q build
del /q MidiScorePlayer_x64.spec

echo.
echo ========================================================
echo COMPILAZIONE COMPLETATA!
echo L'eseguibile si trova in: %cd%\dist\MidiScorePlayer_x64.exe
echo ========================================================
pause
