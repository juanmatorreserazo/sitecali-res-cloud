"""Exporta un clasificador de imágenes preentrenado de torchvision a ONNX.

Corre solo en la etapa de construcción de la imagen. La imagen final no lleva PyTorch:
sirve el modelo con ONNX Runtime, que pesa una fracción y arranca más rápido en nodos pequeños.
"""
import json
import os

import torch
import torchvision
from torchvision.models import get_model, get_model_weights

MODELO = os.environ.get("MODELO", "mobilenet_v3_large")
PESOS = os.environ.get("PESOS", "IMAGENET1K_V2")
SALIDA = os.environ.get("SALIDA", "/modelo")
# Solo para pruebas sin red: arquitectura sin pesos entrenados (predicciones sin sentido).
SIN_PESOS = os.environ.get("SIN_PESOS") == "1"

pesos = get_model_weights(MODELO)[PESOS]
modelo = get_model(MODELO, weights=None if SIN_PESOS else pesos).eval()
transformacion = pesos.transforms()

os.makedirs(SALIDA, exist_ok=True)
ejemplo = torch.randn(1, 3, transformacion.crop_size[0], transformacion.crop_size[0])
torch.onnx.export(
    modelo,
    (ejemplo,),
    os.path.join(SALIDA, "modelo.onnx"),
    input_names=["imagen"],
    output_names=["logits"],
    dynamic_shapes={"x": {0: torch.export.Dim("lote", min=1, max=32)}},
    dynamo=True,
    external_data=False,
)

meta = {
    "modelo": MODELO,
    "pesos": PESOS,
    "entrenado": not SIN_PESOS,
    "categorias": pesos.meta["categories"],
    "redimension": transformacion.resize_size[0],
    "recorte": transformacion.crop_size[0],
    "media": list(transformacion.mean),
    "desviacion": list(transformacion.std),
    "exactitud_imagenet_top1": pesos.meta.get("_metrics", {}).get("ImageNet-1K", {}).get("acc@1"),
    "versiones": {"torch": torch.__version__, "torchvision": torchvision.__version__},
}
with open(os.path.join(SALIDA, "meta.json"), "w", encoding="utf-8") as f:
    json.dump(meta, f, ensure_ascii=False, indent=1)
print(f"exportado {MODELO} ({PESOS}) a {SALIDA}")
