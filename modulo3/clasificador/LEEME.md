# Clasificador de imágenes · Microproyecto 2, punto 2

El punto 2 de la guía pide desplegar en AKS una aplicación de clasificación de imágenes y comprobar que funciona. La guía sugiere la del artículo «How to deploy a deep learning model on Kubernetes» (opensource.com, 2020). Este clasificador cumple la misma función con el mismo contrato, `POST /predict` con el campo `img`, pero con herramientas vigentes.

El artículo usa Apache MXNet con GluonCV sobre `python:3.6`, sin versiones fijadas. MXNet pasó al Attic de Apache en 2023 y Python 3.6 ya no tiene soporte, así que reconstruir esa imagen hoy no es fiable. Además, su Deployment declara el puerto 8080, mientras que la aplicación escucha en el 5000. En su lugar, aquí se usa un modelo preentrenado de torchvision (MobileNetV3-Large, pesos `IMAGENET1K_V2`, 1.000 clases de ImageNet), exportado a ONNX y servido con ONNX Runtime y FastAPI. PyTorch solo se usa en la etapa de construcción. La imagen final no lo lleva, ocupa una fracción del espacio y el proceso usa unos 135 MB de memoria, lo que cabe con holgura en los nodos de 2 vCPU que permite la cuenta de estudiante. El modelo se cambia con los argumentos `MODELO` y `PESOS` del Dockerfile, por ejemplo `resnet50` con `IMAGENET1K_V2`.

## Versiones (fijadas el 24-nov-2026)

| Pieza | Versión |
|---|---|
| Imagen base | `python:3.14-slim-trixie`; la versión exacta se fija el día de la construcción |
| Etapa de exportación | torch 2.15.0 y torchvision 0.29.2 (índice de PyTorch para CPU), onnx 1.23.2, onnxscript 0.7.2 |
| Imagen final | fastapi 0.162.2, uvicorn 0.54.0, python-multipart 0.0.33, onnxruntime 1.31.1, numpy 2.5.4, pillow 13.0.0 |

Todas las versiones tenían al menos dos semanas de publicadas el día que se fijaron. Para dejar la imagen base con número exacto, se descarga una vez y se anota la versión que trae:

```bash
docker pull python:3.14-slim-trixie
docker run --rm python:3.14-slim-trixie python --version     # por ejemplo, Python 3.14.X
docker image inspect --format '{{index .RepoDigests 0}}' python:3.14-slim-trixie
```

Esa versión exacta se pasa en `--build-arg PYTHON_IMAGE=python:3.14.X-slim-trixie` y se anota en el informe.

## Qué responde

| Ruta | Para qué |
|---|---|
| `GET /` | Página para subir una imagen desde el navegador, útil en el video |
| `POST /predict` | Recibe la imagen en el campo `img`. Devuelve la clase más probable, las cinco primeras con su probabilidad, el modelo, el tiempo de inferencia y el pod que respondió |
| `GET /salud` | Prueba de vida para Kubernetes. Dice el pod y el modelo |
| `GET /docs` | Documentación automática de FastAPI |

Que la respuesta diga qué pod la atendió sirve para mostrar el balanceo entre réplicas, igual que la página «Servido por web1» del Microproyecto 1.

## Construir y probar sin Kubernetes

Dentro de la máquina `nube`, desde una copia de esta carpeta:

```bash
docker build --build-arg PYTHON_IMAGE=python:3.14.X-slim-trixie -t sitecali/clasificador:1.0.0 .
docker run --rm -p 5000:5000 sitecali/clasificador:1.0.0
curl -X POST -F img=@caballo.jpg http://localhost:5000/predict
```

Las imágenes de prueba se descargan aparte. El artículo usa un caballo y un perro. Sirven fotos de dominio público de Wikimedia Commons, guardadas en una carpeta `pruebas/` que no entra a la imagen.

## Minikube

```bash
minikube addons enable metrics-server
eval $(minikube docker-env)
docker build --build-arg PYTHON_IMAGE=python:3.14.X-slim-trixie -t sitecali/clasificador:1.0.0 .
kubectl apply -k k8s/minikube
kubectl -n sitecali get pods,svc,hpa
curl -X POST -F img=@caballo.jpg $(minikube service clasificador -n sitecali --url)/predict
```

El último comando es el equivalente del que trae la guía, `curl -X POST -F img=@horse.jpeg $(minikube service kubermatic-dl-deployment --url)/predict`. Cambian el nombre del servicio y el namespace.

## AKS

La imagen se sube a un Azure Container Registry conectado al clúster. Primero se crea el registro, se construye y se sube la imagen, y se conecta el registro al clúster:

```bash
az acr create -g <grupo> -n <registro> --sku Basic
az acr login -n <registro>
docker tag sitecali/clasificador:1.0.0 <registro>.azurecr.io/sitecali/clasificador:1.0.0
docker push <registro>.azurecr.io/sitecali/clasificador:1.0.0
az aks update -g <grupo> -n <cluster> --attach-acr <registro>
```

Después se pone el nombre del registro en `k8s/aks/kustomization.yaml`, se despliega y se prueba contra la IP pública:

```bash
sed -i 's/REGISTRO/<registro>.azurecr.io/' k8s/aks/kustomization.yaml
kubectl apply -k k8s/aks
kubectl -n sitecali get svc clasificador --watch          # esperar la EXTERNAL-IP
curl -X POST -F img=@caballo.jpg http://<EXTERNAL-IP>/predict
```

El HPA mantiene entre 2 y 4 réplicas y escala cuando la CPU promedio pasa del 60 %. Con carga de JMeter contra `/predict` sirve para el punto 4, el monitoreo. AKS trae metrics-server de serie.

## Seguridad del contenedor

El contenedor tiene estas protecciones:
- corre como usuario sin privilegios (UID 10001);
- tiene el sistema de archivos de solo lectura, salvo `/tmp`, que es un volumen temporal limitado a 64 MB;
- no tiene capacidades de Linux;
- no puede escalar privilegios;
- rechaza archivos de más de 8 MB y cualquier archivo que no sea una imagen legible.

## Prueba hecha antes de entregarlo

El 24 de noviembre se probaron tres cosas: la exportación a ONNX con torch 2.15.0 y torchvision 0.29.2, el servicio con las versiones de `requirements.txt`, y que el preprocesamiento en numpy da exactamente el mismo tensor que las transformaciones de torchvision (diferencia máxima 0,0). La prueba se hizo sin los pesos entrenados, porque el ambiente de prueba no podía descargarlos. Los pesos se descargan en la etapa de exportación de la imagen, en la máquina `nube`.
