# vLLM OpenAI-compatible server for the iPersona model, for any rented GPU (Vast.ai, RunPod pod,
# a future home server). The model is mounted at /models or pulled from a private HF repo.
#
#   docker build -t ipersona-vllm infer/vllm_container
#   docker run --gpus all -p 8000:8000 -v /path/to/merged:/models/ipersona \
#       -e INFER_API_KEY=change-me -e MODEL=/models/ipersona ipersona-vllm
#
# Pin the base image once a version has been tested on the real model (vLLM moves fast).
FROM vllm/vllm-openai:latest

COPY serve.sh /serve.sh
COPY autostop.sh /autostop.sh
RUN chmod +x /serve.sh /autostop.sh

ENV MODEL=/models/ipersona \
    SERVED_MODEL_NAME=ipersona \
    MAX_MODEL_LEN=4096 \
    GPU_MEMORY_UTILIZATION=0.90 \
    PORT=8000

EXPOSE 8000
ENTRYPOINT ["/serve.sh"]
