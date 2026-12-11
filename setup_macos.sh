#!/usr/bin/env bash
# FamiliAI setup for Apple Silicon. Optional --voice installs IndexTTS2.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
    echo "此腳本適用於使用原生 arm64 終端機的 Apple Silicon Mac。"
    exit 1
fi
command -v uv >/dev/null || { echo "請先安裝 uv：https://docs.astral.sh/uv/"; exit 1; }
uv sync --extra speech --extra local-images
if [[ ! -f .env ]]; then
    cp .env.example .env
    chmod 600 .env
    echo "已建立 .env，請填入 GEMINI_API_KEY。"
fi
if [[ "${1:-}" != "--voice" ]]; then
    echo "環境已建立。執行 bash run.sh 啟動。"
    exit 0
fi
command -v ffmpeg >/dev/null || { echo "聲音複製需要 FFmpeg，可使用 brew install ffmpeg 安裝。"; exit 1; }
if [[ ! -f external/index-tts/pyproject.toml ]]; then
    if [[ -d .git || -f .git ]]; then
        git submodule update --init external/index-tts
    else
        git clone https://github.com/index-tts/index-tts.git external/index-tts
        git -C external/index-tts checkout d9e41aac89fd00b3d71497fddb287b7f24613712
    fi
fi
uv sync --project external/index-tts --python 3.10
uv run --project external/index-tts --python 3.10 --with huggingface_hub hf download IndexTeam/IndexTTS-2 --local-dir external/index-tts/checkpoints
echo "IndexTTS2 安裝流程完成。請啟動後上傳本人同意的聲音樣本，驗證 MPS 推論。"
