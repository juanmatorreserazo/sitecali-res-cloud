@echo off
chcp 65001 >NUL
rem Microproyecto 3 - Prueba de escala: vegetacion y calor en celdas de 100 m (valle plano). Solo lee tablas publicas.
rem Escribe solo agregados en C:\SITECALI\sitecali-res-cloud\datos\mp3\resumen_prueba_celdas_100m.txt
cd /d "%~dp0"
set PY=python
where python >/dev/null 2>/dev/null || set PY=py
%PY% -I "prueba_celdas_100m.py" "C:\Users\X1 Carbon\Documents\Doc_Lenovo_T14_01-11-2023\JuanMa\SITECALI-Res\02_canonica" "C:\SITECALI\sitecali-res-cloud\datos\mp3\tabla_modelo_calor_manzana.parquet" "C:\SITECALI\sitecali-res-cloud\datos\mp3"
if errorlevel 1 (echo Algo fallo; copie el mensaje de arriba.) else (echo Listo. El resumen quedo en datos\mp3\resumen_prueba_celdas_100m.txt)
pause
