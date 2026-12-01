# Servicio de memoria visual: CLIP ViT-B/32 + psycopg, expuesto por HTTP para JavaFX.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CLIP_CACHE=/modelos
WORKDIR /app

# PyTorch solo para CPU: pesa mucho menos que la versión con CUDA.
COPY requirements.txt python/requirements.txt
RUN pip install setuptools==80.9.0 wheel==0.45.1 \
 && pip install --index-url https://download.pytorch.org/whl/cpu torch==2.7.1 torchvision==0.22.1 \
 && pip install --no-build-isolation -r python/requirements.txt

# El modelo (unos 338 MiB) queda dentro de la imagen: no se descarga cada vez que arranca.
RUN python -c "import clip; clip.load('ViT-B/32', device='cpu', download_root='/modelos')"

COPY memoria_visual.py python/memoria_visual.py

EXPOSE 8000
CMD ["python", "python/memoria_visual.py", "http"]
