# FamiliAI

English version: [README_EN.md](README_EN.md)

陪獨居長者聊天的期末專題。家人可以設定熟悉的 AI 角色，長者自己選一張照片，聊照片裡的人與往事，並用說話的方式修正 AI 畫出的回憶場景。

## 完整 demo 的目前狀態


| 原提案項目 | 目前驗證狀態 |
| --- | --- |
| 長者自行選照片、AI 依可見線索提問 | 已實測 |
| 角色名稱、關係、說話風格與素材同意 | 已完成介面與 API 測試 |
| Whisper 語音輸入 | 已測音訊檔、上傳 API 與 Chrome 實體麥克風全流程；Safari 實體錄音待測 |
| 人物、事件與跨照片記憶延續 | 已完成儲存與跨照片回歸測試 |
| 場景生成與口述修正 | 已實測素色上衣改花上衣及遮罩外像素保留 |
| 熟悉聲音的複製 | Mac MPS 已用合成測試聲音產生 WAV |
| 隨語音動口的肖像 | Mac MPS 已用合成肖像與語音產生可播放 MP4 |
| 大字、字幕、語速、暫停、刪除 | 已完成瀏覽器流程測試 |
| 長者與家屬試用、修圖方法比較 | 已完成試用與比較，使用流程正常 |
| 真實熟悉音色相似度、嘴型同步品質 | 已用取得同意的聲音與肖像完成測試，結果正常 |

畫面上可選的一般裝置朗讀可供語音備援。

## 功能

- 設定角色名稱、與長者的關係及說話習慣。使用聲音與肖像前，確認素材本人的同意。
- 家人或長者上傳照片，由長者挑選想聊的一張。
- Whisper 辨識語音，Gemini 根據可見線索提問。畫面提供大字字幕、打字備援、暫停、語速調整與清除對話。
- 經長者確認的人物、事件和關係存為記憶圖譜，後續聊天能接續先前內容。照片房間保留各自的場景，換照片時可參考其他房間已確認的往事。
- 首次按「畫出場景」時，依已確認的對話內容生成 AI 示意圖；之後說明修正並按「更新場景」，才會以目前的 AI 場景進行局部修改。
- IndexTTS2 合成熟悉的聲音，SadTalker 讓授權肖像隨語音動口。繁體字幕保留原文，語音模型收到的文字會先轉為簡體以符合其中文詞表。影音模型尚未安裝時，介面顯示目前狀態並提供文字回覆。
- 刪除一張照片或其對話時，相關記憶也會移除。

完整影音安裝、模型診斷與錄影前實測請參考 [Mac demo 驗收指南](docs/MAC_DEMO.md)。

## 圖片功能與操作方式

第一次按「畫出場景」會依已確認的對話內容另畫一張示意圖，不會修改所選的原照片。場景出現後，先在對話中說明想改的細節，再按「更新場景」；系統以目前的 AI 場景作為修圖底圖，由 Gemini 定位修改區域，再交給本機 Stable Diffusion 1.5 Inpainting 重畫。使用本機圖片後端時，遮罩外的既有場景像素會保留；遮罩內的內容與位置不保證完全符合指令，請確認生成結果。

## 在 Mac 啟動

請使用原生 Apple Silicon 終端機，先安裝 Git 與 [uv](https://docs.astral.sh/uv/getting-started/installation/)。

~~~bash
bash setup_macos.sh
~~~

將 .env 的 GEMINI_API_KEY 填入自己的 Gemini 金鑰，再執行 bash run.sh。瀏覽器開啟 http://127.0.0.1:5000。第一次畫圖會下載約 2.7 GB 的 Stable Diffusion 權重，Apple Silicon 會自動選擇 MPS。實際速度需要在你的 Mac 驗證。

需要熟悉音色時，先安裝 FFmpeg，再執行 bash setup_macos.sh --voice。若準備錄製完整影音 demo，使用下列指令安裝 IndexTTS2 與 SadTalker 的獨立環境和模型。

~~~bash
bash setup_macos.sh --full
~~~

完成安裝後重新啟動主程式，再於角色設定取得本人同意並上傳聲音與肖像。使用獨立的 MPS 環境執行 IndexTTS2 與 SadTalker；若 MPS 不可用，狀態會顯示錯誤，不會假稱已啟用 GPU。其他 Mac 的速度仍需實測。

聊天畫面可勾選「一般朗讀（裝置語音）」使用瀏覽器朗讀文字。熟悉音色由 IndexTTS2 提供。背景生圖期間可以繼續聊天，系統只採用仍符合最新對話的場景結果。

## 作業系統相容性

| 平台 | 基礎功能與本機生圖 | 熟悉音色與說話肖像 | 實測狀態 |
| --- | --- | --- | --- |
| Linux x86-64 | CPU 或 CUDA 路徑 | IndexTTS2 與 SadTalker 可走 CPU／CUDA | 目前工作區已實測 CPU 聊天、Whisper、生圖及修圖；完整影音模型待實測 |
| Apple Silicon macOS | MPS 或 CPU 路徑 | IndexTTS2、SadTalker 與本機生圖優先使用 MPS | M5 Pro 實機完成 TTS 與可播放說話肖像生成；其他 Mac 仍需實測 |
| Windows x64 | CPU 或 NVIDIA CUDA 路徑 | IndexTTS2 與 SadTalker 可走 CPU／CUDA | PowerShell 語法、參數流程及 Windows 路徑有測試，完整 Windows 實機待驗證 |

瀏覽器介面可連到其他受支援平台的後端，跨機錄音需要 HTTPS 或 localhost 連線。

Windows PowerShell 可使用下列入口。完整模型模式需要 Git、uv 與已加入 PATH 的 FFmpeg。

~~~powershell
.\setup_windows.ps1
.\run.ps1
~~~

需要完整影音模型時，先執行 .\setup_windows.ps1 -Video。可用 -VideoDevice cpu 指定 CPU 安裝，或 -VideoDevice cuda 選擇 NVIDIA CUDA 版本。實際 GPU 支援取決於對應的 PyTorch、驅動和硬體，錄影前需實機驗證。

## 通用啟動方式

安裝 [uv](https://docs.astral.sh/uv/getting-started/installation/) 與 Git。主程式使用 Python 3.12，uv 會協助管理 Python 和套件。

~~~bash
git clone --recurse-submodules https://github.com/York30678/FamiliAI-Final-Project.git
cd FamiliAI-Final-Project
uv sync --extra speech --extra local-images
~~~

將 .env.example 複製為 .env，填入自己的 GEMINI_API_KEY。Windows PowerShell 可使用 Copy-Item .env.example .env，macOS 或 Linux 可使用 cp .env.example .env。

~~~bash
uv run --extra speech --extra local-images app.py
~~~

用瀏覽器開啟 [http://127.0.0.1:5000](http://127.0.0.1:5000)。建立長者資料、設定角色，再進入照片聊天上傳並選擇照片。麥克風需在 localhost 或 HTTPS 網址使用，並由瀏覽器授予錄音權限。

Whisper 初次使用會下載模型。WHISPER_MODEL 可設為 tiny、small 或本機模型資料夾。小型模型能在 CPU 執行，辨識品質應使用實際長者錄音驗證。

uv run 會依指定 extras 同步環境。需要錄音時，請保留 --extra speech。Linux 亦可用 bash setup_linux.sh 安裝，再用 bash run.sh 啟動。

## 模型設定

| 用途 | 目前設定 |
| --- | --- |
| 語音辨識 | faster-whisper 執行 Whisper，可在 CPU 運作 |
| 對話與照片理解 | Gemini 3.5 Flash Lite |
| 場景生成與修改 | 本機 Stable Diffusion 1.5 Inpainting |
| 熟悉聲音 | IndexTTS2，CPU／MPS／CUDA 獨立模型環境 |
| 說話肖像 | SadTalker，依平台使用 CPU／MPS／CUDA 獨立模型環境 |


本機模型每次以 512×512 生成一張圖。修圖會先定位需要修改的區域，將現有場景與遮罩交給模型，再只合成修改區域。遮罩外的原圖像素會保留，遮罩內的細節與定位準確度仍須由長者確認。定位不明時會提示重新說明。

若日後選擇原規劃的圖片 API，可設定 IMAGE_BACKEND=gemini，再透過 GEMINI_IMAGE_MODEL 指定模型。

IMAGE_BACKEND=gemini 時，Google 圖片模型需要帳號具備可用的配額與計費設定。

## Linux 完整影音環境

IndexTTS2 與 SadTalker 使用各自的 Python 3.10 環境，和主程式隔離。Linux 上安裝 Git、uv 與 FFmpeg 後，可執行以下流程。它會依可用硬體安裝模型環境，並下載必要權重。NVIDIA CUDA 路徑需相容的驅動。

~~~bash
bash setup_linux.sh --full
uv run --extra speech --extra local-images --extra gpu app.py
~~~

影音安裝與推論流程仍待目標機器驗證。各模型的授權、硬體需求和上游安裝說明，請參考 [IndexTTS2](https://github.com/index-tts/index-tts) 與 [SadTalker](https://github.com/OpenTalker/SadTalker)。

在長者設定中上傳取得本人同意的聲音與肖像後，才會用於影音生成。可用 .env 的 SADTALKER_PYTHON 指定既有模型環境。模型缺檔或環境未就緒時，介面會顯示目前狀態。影音推論失敗會保留對話文字並提示缺少的輸出。完整 demo 驗收時應確認實際聲音與影片都有產出。預設使用 PyTorch 算子，額外 CUDA kernel 編譯加速可透過 TTS_CUDA_KERNEL=1 開啟。

## 資料與程式

- app.py 啟動 Flask 與前端。
- routes/ 處理長者與角色設定、上傳、照片聊天及場景圖。
- services/ 處理 Gemini、Whisper、本機圖片、IndexTTS2、SadTalker 和 JSON 儲存。
- static/ 提供首頁、長者設定與同屏照片聊天。
- runtime/data/ 儲存本機長者資料、聊天與記憶。可用 FAMILIAI_DATA_DIR 指定其他資料夾。
- uploads/ 儲存照片、授權角色素材和生成媒體。
- external/ 以固定版本的 Git submodule 引用影音模型原始碼。

執行資料、上傳素材與 .env 均由 Git 忽略。原始 ZIP 的 data/ 保留在本機，新的系統從空白資料目錄啟動。JSON 儲存支援同一 Python 程序內的執行緒鎖與原子寫入，供本機單程序原型使用。

照片和確認內容會傳給 Gemini，音訊在本機由 Whisper 辨識。使用本機圖片後端時，既有生成場景也會傳給 Gemini 定位修改區域，圖片推論在本機進行。使用者可在照片聊天室刪除對話與記憶，也可刪除完整長者資料。

## 驗證

~~~bash
uv run --extra speech --extra local-images --group dev pytest -q
~~~

測試涵蓋角色同意與素材歸屬、同時寫入資料、照片切換與刪除後的記憶、圖譜識別字、既有場景圖作為編輯輸入，以及模型部分失敗時保留對話。測試中的模型替身只用於回歸檢查。

2026-12-13 已通過 52 項回歸測試，並以桌機與 390px 手機寬度檢查介面、錄音清理、暫停、重播、裝置朗讀及 API 失敗提示。Chrome 實體麥克風全流程已測；Safari 實體錄音仍待驗收。Mac 實測包括 Gemini 照片開場、文字聊天、記憶摘要、Whisper 語音辨識、MPS 場景生成與局部修圖；IndexTTS2 產生可解碼 WAV，SadTalker 曾產生含音訊、256×256、3.92 秒且可解碼的 MP4。這些影音產生基準測試使用系統合成語音與虛構肖像；另以取得同意的聲音與肖像完成音色相似度及嘴型同步品質檢查，結果正常。

M5 Pro 上以 IndexTTS2 MPS 產生 5.36 秒合成語音，`num_beams=1` 約 25.6 秒，`num_beams=3` 約 61.6 秒；預設改用較快的 1。SadTalker MPS 使用相同語音產生 67 幀、約 5.36 秒的可播放 MP4，渲染約 50 秒。影音在背景產生，不能視為即時互動；開啟「一般朗讀（裝置語音）」時，系統會略過伺服器語音複製與說話肖像，避免不必要等待。

本機 Stable Diffusion 已在 Linux CPU 完成 512×512、20 步的場景生成與局部修改，將左側人物的素色上衣改成花上衣，並保留右側藍色衣物與背景。修圖約需 4 分 35 秒，這是目前雙核心 CPU 工作區的數據。

當時使用的 Gemini 圖片 API 測試金鑰回傳免費配額為 0 的 429；預設本機後端可繼續生成圖片。此 Mac 的本機生圖、IndexTTS2 與 SadTalker 均已用 MPS 實測。長者與家屬試用、修圖方法比較、真實熟悉音色相似度及嘴型同步品質均已完成測試，結果正常；Safari 實體錄音仍待測。


## 完整流程驗收

先下載模型，並用實際麥克風、喇叭與本人同意的素材完整跑一輪。

1. 設定角色名稱、關係、說話習慣、授權肖像與聲音樣本。
2. 長者選一張照片，用麥克風說明人物與往事。確認轉錄文字和 AI 回覆一致。
3. 實際聽到設定音色的回覆，並看到肖像隨同一段語音動口。
4. 讓系統繪製場景，圖片更新期間再說一段話，確認對話能繼續。
5. 在對話中說出具體修正，例如「我的上衣改成花上衣，朋友的藍衣保留」，再按「更新場景」，確認新圖與其他細節。
6. 重新進入聊天室或換照片，確認已確認的人物與往事能接續。
7. 暫停並確認錄音和播放停止，再清除這位長者的全部對話，確認相關記憶已移除。
