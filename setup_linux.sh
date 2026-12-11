#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
command -v uv >/dev/null || { echo "請先安裝 uv：https://docs.astral.sh/uv/"; exit 1; }
uv sync --extra speech --extra local-images
if [[ ! -f .env ]]; then
    cp .env.example .env
    chmod 600 .env
    echo "已建立 .env，請填入 GEMINI_API_KEY。"
fi
case "${1:-}" in
    --gpu|--full)
        uv run --extra speech --extra local-images python scripts/setup_models.py --video ;;
    --voice)
        uv run --extra speech --extra local-images python scripts/setup_models.py --voice ;;
    "")
        echo "環境已建立。執行 bash run.sh 啟動。" ;;
    *)
        echo "可使用 --voice 或 --full 安裝影音模型。"; exit 1 ;;
esac
