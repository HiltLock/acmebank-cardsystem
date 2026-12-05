FROM python:3.11-slim

WORKDIR /app

# System packages: OCR (tesseract), speech (espeak-ng, libsndfile), audio
# decode (ffmpeg), and curl for the Ollama installer.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        espeak-ng \
        libsndfile1 \
        ffmpeg \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Ollama (local model server) and pull the default local model so the
# image runs offline out of the box. Override OLLAMA_MODEL at build time to
# bake a different model.
ARG OLLAMA_MODEL=qwen2.5:3b
RUN curl -fsSL https://ollama.com/install.sh | sh
ENV OLLAMA_MODELS=/root/.ollama/models
RUN ollama pull ${OLLAMA_MODEL}

# Install CPU-only PyTorch first so the image does not pull multi-GB CUDA
# wheels. The later `-r requirements.txt` step skips torch because it is
# already satisfied.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=9500
# Downloaded local models and embeddings are cached here. Mount volumes to
# persist them across container restarts.
ENV HF_HOME=/root/.cache/huggingface
ENV OLLAMA_MODELS=/root/.ollama/models

EXPOSE 9500

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

ENTRYPOINT ["/docker-entrypoint.sh"]