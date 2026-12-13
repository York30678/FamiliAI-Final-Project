# Apple Silicon Mac 完整影音驗收

適用於原生 arm64 終端機。M5 Pro／24GB 已用 MPS 實測本機生圖、IndexTTS2 與 SadTalker；合成語音及肖像測試的影音生成不是即時互動。另以取得同意的聲音與肖像完成音色相似度及嘴型同步品質檢查，結果正常。其他 Mac 的實際速度仍需在目標機器驗收；雲端 Linux 的結果不能代表 Mac 效能。

## 安裝與設定

先安裝 Git、uv 和 FFmpeg（使用 Homebrew 時可執行 `brew install git uv ffmpeg`）。在專案目錄執行：

```bash
git pull --ff-only
bash setup_macos.sh --full
```

主程式使用 Python 3.12；IndexTTS2 和 SadTalker 各自使用 Python 3.10。安裝腳本下載主模型與輔助模型。下載可能較久，請保持網路連線並預留足夠磁碟空間。

保留 `.env` 中原有金鑰，確認以下設定各只有一行：

```dotenv
TTS_DEVICE=mps
PYTORCH_ENABLE_MPS_FALLBACK=1
TTS_CUDA_KERNEL=0
TTS_PERSISTENT=1
SADTALKER_DEVICE=mps
SADTALKER_PERSISTENT=1
SADTALKER_BATCH_SIZE=1
```

IndexTTS2 使用 MPS float32，停用這個系統沒有用到的 Qwen 情緒文字模型，降低記憶體占用。SadTalker 使用 MPS、256px 肖像；M5 Pro 已產生可播放影片，單次 5.36 秒測試影片約需 50 秒，不能視為即時互動。常駐模式省去每輪重新載入模型的時間，但會持續占用記憶體。

如果出現 MPS 不支援算子或推論錯誤，先退出主程式及其影音子程序，再將 `TTS_DEVICE=cpu`、`SADTALKER_DEVICE=cpu` 重啟測試。CPU 通常較慢，不能視為即時互動保證。若記憶體壓力過高，可改 `SADTALKER_PERSISTENT=0`，代價是每輪需重新載入。不要停用 macOS 的記憶體保護限制。

## 先檢查環境，再測真正的輸出

```bash
uv run --extra speech --extra local-images python scripts/check_models.py
bash run.sh
```

瀏覽器開啟 http://127.0.0.1:5000，建立測試長者，於角色設定確認素材本人同意，並上傳清楚的單人正面照片與乾淨聲音樣本。診斷顯示 available 只代表依賴與檔案檢查通過，實際推論仍須完成下面這一步。

在另一個終端機進入同一專案目錄：

```bash
uv run --extra speech --extra local-images python scripts/check_models.py --list-profiles
uv run --extra speech --extra local-images python scripts/check_models.py --elder-id 請換成上一步的ID
```

工具使用該長者已同意的素材，真正執行 IndexTTS2 與 SadTalker，記錄各自耗時，用 ffprobe 確認音訊及影片軌，並將報告寫入 `runtime/model-check.json`。產出的 WAV／MP4 路徑會列在報告中。請實際聆聽音色與觀看嘴型；檔案檢查不能代替品質評估。這些輸出不加入聊天紀錄。

## 錄影前的操作順序

1. 選照片，等待 AI 開場；確認字幕與背景影音提示。
2. 用實體麥克風說明人物和往事，確認轉錄與回覆。Chrome 實體麥克風流程已測；Safari 實體錄音仍待驗收。
3. 等待熟悉聲音與影片製作完成，播放並確認對嘴。
4. 按「畫出場景」；生成期間繼續聊天，確認頁面仍能操作。
5. 說出修改內容，再按「更新場景」，確認其他細節保留。目前版本由按鈕啟動生圖與修圖，避免每輪聊天都排入長時間圖片工作。
6. 圖片或影音生成時測試暫停、切換照片、離開頁面及刪除對話。
7. 記錄首次與第二次影音生成時間、記憶體壓力。首次載入時間不可混同後續每輪時間。

若 Mac MPS 的 SadTalker 耗時不適合錄影節奏，可先以 CPU 實測比較，或將整個後端與模型搬到相容的 NVIDIA Windows／Linux 電腦，Mac 使用瀏覽器操作。跨機麥克風需要 HTTPS 或 localhost 通道，屆時需另行配置與驗收。
