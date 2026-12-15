@echo off
cd /d "%~dp0"
echo Instalando dependencias de TRQI-GEO...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
echo Listo. Ahora ejecuta INICIAR.bat
pause
