@echo off
cd /d "%~dp0"
echo Iniciando TRQI-GEO en http://localhost:8501 ...
python -m streamlit run app.py --server.headless false
pause
