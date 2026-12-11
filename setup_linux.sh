#!/usr/bin/env bash
# FamiliAI setup. Pass --gpu to install optional model runtimes.
set -euo pipefail
cd -- "$(dirname -- "$0")"
command -v uv >/dev/null || { echo "請先安裝 uv：https://docs.astral.sh/uv/"; exit 1; }
uv sync --extra speech --extra local-images
if [[ "${1:-}" != "--gpu" ]]; then
    echo "環境已建立。將 .env.example 複製為 .env 並填入金鑰，然後執行 bash run.sh。"
    exit 0
fi
command -v nvidia-smi >/dev/null || { echo "GPU 模式需要 NVIDIA 驅動與 CUDA GPU。"; exit 1; }
command -v ffmpeg >/dev/null || { echo "請先安裝 ffmpeg。"; exit 1; }
command -v wget >/dev/null || { echo "模型下載需要 wget。"; exit 1; }
nvidia-smi
if [[ -d .git || -f .git ]]; then
    git submodule update --init --recursive
else
    if [[ ! -f external/index-tts/pyproject.toml ]]; then
        git clone https://github.com/index-tts/index-tts.git external/index-tts
        git -C external/index-tts checkout d9e41aac89fd00b3d71497fddb287b7f24613712
    fi
    if [[ ! -f external/SadTalker/inference.py ]]; then
        git clone https://github.com/OpenTalker/SadTalker.git external/SadTalker
        git -C external/SadTalker checkout cd4c0465ae0b54a6f85af57f5c65fec9fe23e7f8
    fi
fi
uv sync --extra speech --extra local-images --extra gpu

# Keep the model runtimes isolated from the Python 3.12 application.
uv sync --project external/index-tts --python 3.10
uv pip install --python external/index-tts/.venv/bin/python ninja
uv run --project external/index-tts --python 3.10 --with huggingface_hub hf download IndexTeam/IndexTTS-2 --local-dir external/index-tts/checkpoints

uv venv --python 3.10 external/SadTalker/.venv
sad_python="$PWD/external/SadTalker/.venv/bin/python"
uv pip install --python "$sad_python" torch==2.0.1 torchvision==0.15.2 torchaudio==2.0.2 --index-url https://download.pytorch.org/whl/cu118
uv pip install --python "$sad_python" -r external/SadTalker/requirements.txt "numba==0.57.1" "opencv-python==4.8.1.78" "gradio==3.50.2" "setuptools<81" "numpy==1.23.4"
(
    cd external/SadTalker
    bash scripts/download_models.sh
)
echo "模型安裝流程完成。請以實際授權素材測試聲音與對嘴品質。"
