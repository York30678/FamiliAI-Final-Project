#!/usr/bin/env bash
# FamiliAI setup for Apple Silicon. --full installs voice and CPU portrait models.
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
case "${1:-}" in
    --full|--video)
        uv run --extra speech --extra local-images python scripts/setup_models.py --video --video-device cpu ;;
    --voice)
        uv run --extra speech --extra local-images python scripts/setup_models.py --voice ;;
    "")
        echo "環境已建立。執行 bash run.sh 啟動。" ;;
    *)
        echo "可使用 --voice 或 --full 安裝影音模型。"; exit 1 ;;
esac
