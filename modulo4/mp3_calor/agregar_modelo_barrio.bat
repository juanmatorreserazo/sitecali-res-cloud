@echo off
chcp 65001 >NUL
rem Microproyecto 3 - Lleva los resultados del modelo de calor de la manzana al barrio (343 unidades del corte publico).
rem Solo lee tablas fisicas publicas y el corte publico; escribe en C:\SITECALI\sitecali-res-cloud\datos\mp3, que Git no sube.
cd /d "%~dp0"
set PY=python
where python >NUL 2>NUL || set PY=py
%PY% -I "agregar_modelo_barrio.py" "C:\Users\X1 Carbon\Documents\Doc_Lenovo_T14_01-11-2023\JuanMa\SITECALI-Res\02_canonica" "C:\SITECALI\sitecali-res-cloud\datos\mp3" "C:\SITECALI\sitecali-res-cloud\datos\sitecali_corte\publico\barrios.geojson"
if errorlevel 1 (echo Algo fallo; copie el mensaje de arriba.) else (echo Listo. Quedo datos\mp3\modelo_por_barrio.csv)
pause
