@echo off
chcp 65001 >NUL
rem Microproyecto 3 - Arma la tabla del modelo de calor por manzana (solo variables fisicas y publicas).
rem Solo lee la canonica. Escribe en C:\SITECALI\sitecali-res-cloud\datos\mp3, que Git no sube.
cd /d "%~dp0"
set PY=python
where python >NUL 2>NUL || set PY=py
%PY% -I "armar_tabla_modelo_calor.py" "C:\Users\X1 Carbon\Documents\Doc_Lenovo_T14_01-11-2023\JuanMa\SITECALI-Res\02_canonica" "C:\SITECALI\sitecali-res-cloud\datos\mp3"
if errorlevel 1 (echo Algo fallo; copie el mensaje de arriba.) else (echo Listo. El resumen quedo en datos\mp3\resumen_tabla_modelo_calor_v2.txt)
pause
