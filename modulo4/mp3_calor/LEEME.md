# Microproyecto 3 · Modelo del calor de superficie por manzana en Azure ML

Cliente: SITECALI-Res, centro de pensamiento sobre Cali. Pregunta: cuánto se asocia la cobertura de árboles con el calor de la superficie de cada manzana, una vez descontados el relieve, la construcción y la ubicación, y qué cambio predice el modelo si el dosel sube 10 puntos.

## Qué hay aquí

- `armar_tabla_modelo_calor.py` y `.bat`: arman, en el computador, la tabla del modelo a partir de la canónica de SITECALI-Res. Solo leen columnas físicas de tablas públicas y escriben en `datos/mp3`, que Git no sube.
- `src/entrenar.py`: entrena un modelo lineal y uno de árboles potenciados (con restricción monotónica: más dosel nunca sube el calor predicho), los valida al azar y por comunas enteras, mide la importancia de cada variable en comunas no vistas y calcula el escenario de +10 puntos de dosel.
- `azureml/`: el entorno (`entorno.yml`, `conda.yml`), el trabajo de entrenamiento (`trabajo_entrenar.yml`), el endpoint (`endpoint.yml`) y su despliegue (`despliegue.yml`).
- `despliegue/score.py`: el script del endpoint REST. Recibe las variables de una o varias manzanas y devuelve la anomalía predicha, la anomalía con más dosel y el cambio.

## Datos

La tabla tiene 14.661 manzanas de la cabecera de Cali (MGN 2025) y 25 columnas: la anomalía de temperatura de superficie de Landsat 8 y 9 (141 escenas de 2019 a 2026, frente a la mediana de la Cali urbana de cada día; no es temperatura del aire) y variables físicas: dosel de CHMv2, índice de construcción del catastro 2023, forma, altitud y pendiente, distancias al agua, espacio público, entorno de 300 m y distancias al centro y a la vía arteria. No contiene población, densidad, IPM ni indicadores por habitante. Los datos no están en este repositorio: se suben directamente al almacén del workspace de Azure ML.

## Región y máquinas

Spain Central: es la única de las cuatro regiones permitidas con Azure ML donde los tamaños de máquina están disponibles para la suscripción de estudiante (capturas `mp3_03` y `mp3_04`). Entrenamiento en un clúster de Standard_DS2_v2 que baja a cero; endpoint en una Standard_DS2_v2.
