# Canal de SITECALI-Res en Kubernetes (Microproyecto 2, punto 3)

La aplicación propia del punto 3 es el canal de acceso de SITECALI-Res: un visor por barrio, su api y la base PostGIS que los alimenta, detrás de una puerta Gateway API. El mismo código corre en dos lugares, con dos alcances distintos:

| Lugar | Qué corre | Datos |
|---|---|---|
| Minikube, en la máquina `nube` del computador (nube privada en sitio) | Canal público y canal interno | Barrios con la regla del piso, y manzanas MGN 2025 para el análisis del centro |
| AKS en Chile Central (nube pública) | Solo el canal público | Barrios del decreto 2026 con la regla del piso de 300 personas |

La frontera no la pone la pantalla sino la arquitectura. El corte interno nunca entra a una imagen, a un registro ni a GitHub; se copia al nodo de Minikube y lo carga un Job. En la base, cada canal tiene su esquema y su rol: `lector_publico` no tiene permiso sobre el esquema `interno`, así que la api pública no puede leer manzanas aunque un error de programación lo intentara.

## Piezas

| Carpeta | Qué es |
|---|---|
| `corte/preparar_corte.py` | Corre en Windows. Lee la canónica y escribe `datos\sitecali_corte\publico` e `interno`. Revisa el catálogo columna por columna: al público solo pasa lo marcado «publico»; nada «reservado» entra a ningún corte; no abre carpetas `*_reservado`, víctimas ni eventos. Aplica el piso de 300 personas con sus tres reglas y marca los sectores. `--esquema` imprime solo nombres de columnas |
| `corte/unidad_desde_poligono.py` y `unidades_propias.csv` | Unidades territoriales propias de SITECALI-Res. Llano Verde (comuna 15) va como unidad propia, con su nombre, aunque el decreto de 2026 lo incluya en El Morichal: decisión de SITECALI-Res del 26-nov-2026. Su población e intervalo salen de las 200 réplicas de sus manzanas y se descuentan del barrio del decreto |
| `carga/` | Job que carga un corte en PostGIS, crea los esquemas y los roles y da los permisos. `carga-publico` trae el corte público dentro (va al ACR privado); `carga` no trae datos (canal interno) |
| `api/` | FastAPI. `MODO=publico` o `interno`; endpoints `/api/barrios`, `/api/barrio/{cod}`, `/api/ciudad`, `/api/definiciones`, `/api/salud` y, solo en interno, `/api/manzanas?barrio=` y `/api/manzana/{cod}`. Documentación en `/api/docs` |
| `visor/` | Página estática con Leaflet y la marca 1.0, servida por nginx sin privilegios. Lentes: densidad, calor, dosel, personas mayores, jóvenes, índice de envejecimiento, tamaño del hogar e IPM (este último solo en interno mientras no tenga catálogo). En el pie dice qué pod respondió |
| `k8s/base` | Namespace, PostGIS (StatefulSet con disco), Job de carga pública, api con HPA, visor y puerta (Gateway + HTTPRoute) |
| `k8s/minikube` | Base más canal interno y clase `eg` de Envoy Gateway |
| `k8s/aks` | Base con imágenes del ACR y clase `approuting-istio` |

## Secretos

Las claves de la base se crean a mano en cada clúster y nunca se escriben en el repositorio:

```bash
kubectl create namespace sitecali --dry-run=client -o yaml | kubectl apply -f -
kubectl -n sitecali create secret generic sitecali-db \
  --from-literal=admin-clave="$(openssl rand -base64 24)" \
  --from-literal=lector-publico-clave="$(openssl rand -base64 24)" \
  --from-literal=lector-interno-clave="$(openssl rand -base64 24)"
```

En AKS se omite `lector-interno-clave`: allá no existe el canal interno.

## Pendientes declarados

El IPM 2018 por manzana no tiene filas en ningún catálogo de la canónica; hasta que la sesión de la base las escriba, va solo en el canal interno. El tamaño del hogar es de 2018 (censo). Jóvenes se calcula con los grupos de edad disponibles (15 a 29 años) como aproximación a 14–28. Kindnet, la red de Minikube, no aplica NetworkPolicy; la separación entre canales descansa en la base y en que el canal interno no tiene ruta de entrada.
