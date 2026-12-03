# Entrenamiento QLoRA del router y conversión a GGUF. Aparte de la imagen de la app: no va a producción.
FROM pytorch/pytorch:2.14.1-cuda13.0-cudnn9-runtime

# llama.cpp: convert_hf_to_gguf.py (con su gguf-py), llama-quantize y llama-imatrix, en CPU. Ollama 0.40 no cuantiza un GGUF al crear
ARG LLAMA_CPP_TAG=b12849
RUN python -c "import io,tarfile,urllib.request as u; tarfile.open(fileobj=io.BytesIO(u.urlopen('https://github.com/ggml-org/llama.cpp/archive/refs/tags/${LLAMA_CPP_TAG}.tar.gz').read())).extractall('/opt')" \
    && mv /opt/llama.cpp-${LLAMA_CPP_TAG} /opt/llama.cpp

COPY requirements.txt /tmp/requirements.txt
# La imagen base marca su Python como del sistema (PEP 668); el contenedor es descartable
RUN pip install --no-cache-dir --break-system-packages -r /tmp/requirements.txt /opt/llama.cpp/gguf-py

RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake && rm -rf /var/lib/apt/lists/*     && cmake -S /opt/llama.cpp -B /opt/llama.cpp/build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF     && cmake --build /opt/llama.cpp/build --target llama-quantize llama-imatrix -j     && ln -s /opt/llama.cpp/build/bin/llama-quantize /opt/llama.cpp/build/bin/llama-imatrix /usr/local/bin/

ENV HF_HOME=/hf PYTHONUNBUFFERED=1
WORKDIR /repo
