/** 照片先行的 FamiliAI 同屏聊天。 */
App.registerPage('chat', async (container, state, params) => {
  const elderId = params?.elderId || state.selectedElder || state.elders[0]?.id;
  const elder = state.elders.find(item => item.id === elderId);
  const esc = App.escapeHtml;
  if (!elder) {
    container.innerHTML = '<section class="empty-state"><h2>先建立長者資料</h2><p>家人可以協助設定熟悉的 AI 角色與想聊的照片。</p><button class="btn btn-primary mt-2" onclick="App.navigate(\'elders\')">👤 前往設定</button></section>';
    return;
  }
  state.selectedElder = elderId;
  const config = elder.assistant_config || {};
  const assistantName = config.assistant_name || 'FamiliAI';
  const avatar = config.consent_granted ? config.avatar_image : '';
  let selectedPhoto = null;
  let photos = [...(elder.photos || [])];
  let history = [];
  let sceneUrl = '';
  let sceneBusy = false;
  let sceneQueue = null;
  let sceneVersion = 0;
  let busy = false;
  let paused = false;
  let recording = false;
  let disposed = false;
  let playback = null;
  let speechOutput = null;
  let lastMedia = null;
  let capabilities = null;
  const requests = new AbortController();
  const mediaPolls = new Set();
  App.setPageCleanup(() => {
    disposed = true;
    requests.abort();
    stopPlayback();
    if (recording) Recorder.stop();
    recording = false;
  });
  container.innerHTML = `
    <section class="chat-page fade-in">
      <div class="voice-chat-topbar">
        <div><h2>與 ${esc(elder.name)} 照片聊天</h2><p>AI 角色 · ${esc(assistantName)}</p></div>
        <div class="voice-chat-topbar-right">
          <label class="sr-only" for="chatElderSelector">選擇長者</label><select class="form-select" id="chatElderSelector">${state.elders.map(e => `<option value="${esc(e.id)}" ${e.id === elderId ? 'selected' : ''}>${esc(e.name)}</option>`).join('')}</select>
          <button class="btn btn-secondary" id="btnOpenAlbumDrawer">📷 選照片</button>
          <button class="btn btn-secondary" id="btnPauseChat">⏸ 暫停</button>
          <button class="btn btn-secondary" id="btnClearChat">🗑️ 刪除對話</button>
        </div>
      </div>
      <div id="capabilityStatus" class="capability-status" role="status">正在檢查 AI 服務…</div>
      <div class="voice-chat-layout">
        <div class="companion-panel card">
          <div class="avatar-stage"><video id="avatarVideo" playsinline controls style="display:none"></video><div id="avatarMiniPlaceholder">${avatar ? `<img src="${esc(avatar)}" alt="AI 角色 ${esc(assistantName)} 的授權肖像">` : '<span class="companion-placeholder" aria-hidden="true">🌿</span>'}</div></div>
          <div class="playback-controls"><label for="playbackSpeed">說話速度</label><select id="playbackSpeed" class="form-select"><option value="0.75">慢速</option><option value="1" selected>一般</option><option value="1.15">稍快</option></select><button class="btn btn-secondary" id="btnReplay" disabled>🔊 再聽一次</button><label id="deviceSpeechLabel"><input type="checkbox" id="deviceSpeech"> 一般朗讀（裝置語音）</label></div>
          <div class="chat-transcript" id="chatTranscript" aria-label="聊天文字與字幕" aria-live="polite"><p class="transcript-placeholder">選一張照片，從您想說的地方開始。</p></div>
        </div>
        <div class="conversation-panel card">
          <div class="visual-controls"><button class="btn btn-secondary active" id="btnViewPhoto">🖼️ 原照片</button><button class="btn btn-secondary" id="btnViewScene" disabled>🎨 AI 場景</button><button class="btn btn-primary" id="btnGenScene" disabled>✨ 畫出場景</button></div>
          <div class="visual-stage"><div id="photoFocusDisplay" class="photo-focus-display"><div class="selection-guide" id="photoFocusPlaceholder"><p>您想聊哪一張照片？</p><button class="btn btn-primary btn-lg" data-action="open-album">📷 選擇照片</button></div><img id="photoFocusImg" class="photo-focus-image" alt="您選擇的照片" style="display:none"></div><div id="sceneDisplay" class="scene-display" style="display:none"></div></div>
          <p id="visualCaption" class="visual-caption">照片由您選擇，人物姓名與往事由您確認。</p><p id="sceneProgress" class="visual-caption" role="status"></p><p id="mediaProgress" class="visual-caption" role="status"></p><p id="sceneWarning" class="scene-warning" role="status"></p>
          <div class="voice-input-area"><p id="statusText" role="status">請先選擇照片</p><button class="voice-btn" id="voiceBtn" disabled><span aria-hidden="true">🎙️</span><span id="micLabel">開始說話</span></button></div>
          <details class="text-input-fallback"><summary>也可以打字</summary><form id="chatTextForm"><label class="sr-only" for="chatInput">聊天訊息或場景修改內容</label><textarea class="form-textarea" id="chatInput" rows="2" placeholder="例：這是我和阿雲，我那天穿的是花上衣。"></textarea><button class="btn btn-primary" id="chatSendBtn" type="submit" disabled>送出</button></form></details>
        </div>
      </div>
      <aside class="photos-panel" id="albumDrawer" aria-label="照片相簿"><div class="photos-card card"><div class="photos-header"><h3>想聊的照片</h3><button class="btn btn-secondary" id="btnCloseAlbumDrawer">關閉 ✕</button></div><label class="btn btn-primary" for="photoLibraryInput">➕ 上傳照片</label><input type="file" id="photoLibraryInput" accept="image/png,image/jpeg,image/webp" multiple class="sr-only"><div class="photos-gallery mt-2" id="photosGallery"></div></div></aside>
      <div class="album-drawer-overlay" id="albumDrawerOverlay"></div>
    </section>`;
  const byId = id => container.querySelector(`#${id}`);
  const video = byId('avatarVideo');
  const status = byId('statusText');
  const voiceButton = byId('voiceBtn');
  const transcript = byId('chatTranscript');
  const album = byId('albumDrawer');
  const overlay = byId('albumDrawerOverlay');
  async function request(url, body, method = 'POST', timeoutMs = 60000) {
    const controller = new AbortController();
    let timedOut = false;
    const abortForPageChange = () => controller.abort();
    if (requests.signal.aborted) controller.abort();
    else requests.signal.addEventListener('abort', abortForPageChange, { once: true });
    const timeout = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
    const options = { method, signal: controller.signal };
    if (body instanceof FormData) options.body = body;
    else if (body !== undefined) { options.headers = { 'Content-Type': 'application/json' }; options.body = JSON.stringify(body); }
    try {
      const response = await fetch(url, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '請求失敗');
      return data;
    } catch (error) {
      if (timedOut) throw new Error('AI 等待逾時；文字若稍後完成會保存在對話中，你可以先切換其他頁面。');
      throw error;
    } finally {
      clearTimeout(timeout);
      requests.signal.removeEventListener('abort', abortForPageChange);
    }
  }
  function notify(error) {
    if (!disposed && error.name !== 'AbortError') { status.textContent = error.message; App.toast(error.message, 'error'); }
  }
  function updateControls() {
    if (disposed) return;
    const ready = Boolean(selectedPhoto && !paused && !busy);
    voiceButton.disabled = !ready || !capabilities?.stt_available || !capabilities?.gemini_configured;
    byId('chatSendBtn').disabled = !ready || recording || !capabilities?.gemini_configured;
    byId('btnGenScene').disabled = !ready || recording || sceneBusy || !capabilities?.gemini_configured || capabilities?.image_available === false || !history.some(m => m.role === 'user');
    byId('btnGenScene').textContent = sceneBusy ? '🎨 場景更新中…' : sceneUrl ? '🎨 更新場景' : '✨ 畫出場景';
    byId('photoLibraryInput').disabled = busy || recording;
    byId('chatElderSelector').disabled = busy || recording;
    byId('btnClearChat').disabled = busy || recording;
    byId('btnPauseChat').textContent = paused ? '▶ 繼續聊天' : '⏸ 暫停';
    voiceButton.classList.toggle('recording', recording);
    byId('micLabel').textContent = recording ? '停止並送出' : '開始說話';
    const replayAvailable = lastMedia && (lastMedia.video_url || lastMedia.audio_url
      || (byId('deviceSpeech').checked && window.speechSynthesis && lastMedia.content));
    byId('btnReplay').disabled = !replayAvailable || paused;
  }
  function setBusy(value, message) { busy = value; if (message && !disposed) status.textContent = message; updateControls(); }
  function idleStatus() {
    if (disposed) return;
    status.textContent = paused ? '已暫停。按「繼續聊天」再開始。' : selectedPhoto ? '按「開始說話」，說完再按一次。也可以打字。' : '請先選擇照片';
  }
  function toggleAlbum(open) { album.classList.toggle('open', open); overlay.classList.toggle('open', open); }
  function renderTranscript() {
    if (disposed) return;
    transcript.innerHTML = history.length ? history.filter(m => m.content).map(m => `<div class="chat-message ${m.role === 'user' ? 'user' : 'ai'}"><div class="chat-message-bubble"><strong>${m.role === 'user' ? '您' : `AI · ${esc(assistantName)}`}</strong><p>${esc(m.content).replaceAll('\n', '<br>')}</p></div></div>`).join('') : '<p class="transcript-placeholder">您想先說照片裡的哪個細節？</p>';
    transcript.scrollTop = transcript.scrollHeight;
  }
  function stopPlayback() {
    if (playback) playback.pause();
    video.pause();
    playback = null;
    if (speechOutput) window.speechSynthesis.cancel();
    speechOutput = null;
  }
  function shouldGenerateServerVoice() {
    return !byId('deviceSpeech').checked || !window.speechSynthesis;
  }
  function playMessage(message, autoPlay = true) {
    if (disposed || !message) return;
    const media = message.video_url || message.audio_url;
    if (!media && !message.content) return;
    lastMedia = message;
    updateControls();
    if (!autoPlay || paused || recording) return;
    stopPlayback();
    if (!media) {
      if (!byId('deviceSpeech').checked || !window.speechSynthesis) return;
      video.style.display = 'none';
      byId('avatarMiniPlaceholder').style.display = 'flex';
      const utterance = new SpeechSynthesisUtterance(message.content);
      const voices = window.speechSynthesis.getVoices();
      utterance.voice = voices.find(voice => voice.lang === 'zh-TW')
        || voices.find(voice => voice.lang.startsWith('zh')) || null;
      utterance.lang = 'zh-TW';
      utterance.rate = Number(byId('playbackSpeed').value);
      utterance.onend = () => { if (speechOutput === utterance) speechOutput = null; };
      utterance.onerror = event => {
        if (!disposed && !['canceled', 'interrupted'].includes(event.error)) {
          status.textContent = '裝置朗讀暫時無法播放，回覆文字已顯示。';
        }
      };
      speechOutput = utterance;
      window.speechSynthesis.speak(utterance);
      return;
    }
    if (message.video_url) {
      video.src = message.video_url; video.style.display = 'block'; byId('avatarMiniPlaceholder').style.display = 'none'; playback = video;
    } else {
      video.style.display = 'none'; byId('avatarMiniPlaceholder').style.display = 'flex'; playback = new Audio(message.audio_url);
    }
    playback.playbackRate = Number(byId('playbackSpeed').value);
    playback.play().catch(() => { if (!disposed) status.textContent = '回覆已顯示。按「再聽一次」播放聲音。'; });
  }
  function showVisual(scene) {
    byId('photoFocusDisplay').style.display = scene ? 'none' : 'flex';
    byId('sceneDisplay').style.display = scene ? 'flex' : 'none';
    byId('btnViewScene').classList.toggle('active', scene);
    byId('btnViewPhoto').classList.toggle('active', !scene);
    byId('visualCaption').textContent = scene
      ? 'AI 場景為示意圖。想調整時，先在對話說明細節，再按「更新場景」。'
      : '照片由您選擇，人物姓名與往事由您確認。';
  }
  function displayScene(url, switchToScene = true) {
    sceneUrl = url;
    byId('sceneDisplay').innerHTML = `<img src="${esc(url)}" alt="依描述生成的 AI 回憶場景示意圖">`;
    byId('btnViewScene').disabled = false;
    if (switchToScene) showVisual(true);
  }
  function queueScene(snapshot) {
    if (!snapshot || !selectedPhoto) return;
    sceneQueue = { id: snapshot.id, photo: selectedPhoto.filename, version: ++sceneVersion };
    pumpScene();
  }
  async function pumpScene() {
    if (sceneBusy || !sceneQueue || paused || disposed) return;
    const job = sceneQueue;
    sceneQueue = null;
    sceneBusy = true;
    byId('sceneProgress').textContent = '正在更新場景，您可以繼續聊天。';
    updateControls();
    try {
      const result = await request('/api/chat/image', {
        elder_id: elderId, photo_filename: job.photo, snapshot_id: job.id,
      });
      if (disposed || selectedPhoto?.filename !== job.photo || job.version !== sceneVersion) return;
      if (result.image_url) {
        displayScene(result.image_url);
        history.push(result.image_message);
        renderTranscript();
      }
    } catch (error) {
      if (!disposed && job.version === sceneVersion && error.name !== 'AbortError') {
        byId('sceneWarning').textContent = error.message;
      }
    } finally {
      sceneBusy = false;
      if (!disposed) {
        byId('sceneProgress').textContent = '';
        updateControls();
        pumpScene();
      }
    }
  }
  function applyResponse(response) {
    const message = response.message || { role: 'assistant', content: response.reply || '' };
    history.push({ ...message, role: 'assistant', content: response.reply || message.content || '' });
    renderTranscript();
    if (message.media_pending) {
      playMessage(message, false);
      byId('mediaProgress').textContent = '文字已就緒，語音或肖像影片正在背景製作；你可以繼續使用系統。';
      watchReplyMedia(message.id, selectedPhoto?.filename);
    } else {
      playMessage(message);
      byId('mediaProgress').textContent = message.media_warning || '';
    }
    if (response.image_url || response.image_message?.image_url) displayScene(response.image_url || response.image_message.image_url);
    const warnings = response.warnings || (response.warning ? [response.warning] : []);
    byId('sceneWarning').textContent = warnings.join(' ');
    if (response.image_message) { history.push(response.image_message); renderTranscript(); }
    if ((sceneBusy || sceneQueue) && response.memory_snapshot) {
      queueScene(response.memory_snapshot);
    }
  }
  function watchReplyMedia(messageId, photoFilename) {
    if (!messageId || mediaPolls.has(messageId)) return;
    mediaPolls.add(messageId);
    const poll = async () => {
      if (disposed || selectedPhoto?.filename !== photoFilename) { mediaPolls.delete(messageId); return; }
      try {
        const messages = await request(
          `/api/chat/history/${encodeURIComponent(elderId)}?photo_filename=${encodeURIComponent(photoFilename)}`,
          undefined, 'GET', 10000,
        );
        if (disposed || selectedPhoto?.filename !== photoFilename) {
          mediaPolls.delete(messageId); return;
        }
        const updated = messages.find(item => item.id === messageId);
        if (!updated) { mediaPolls.delete(messageId); return; }
        const index = history.findIndex(item => item.id === messageId);
        const previous = index >= 0 ? history[index] : null;
        if (index >= 0) history[index] = updated;
        const latestReply = [...history].reverse().find(item => item.role === 'assistant'
          && !item.image_url?.startsWith('/uploads/generated/'));
        const isLatestReply = latestReply?.id === messageId;
        if (isLatestReply && updated.audio_url && !previous?.audio_url) playMessage(updated, !busy);
        else if (isLatestReply && updated.video_url && !previous?.video_url) playMessage(updated, false);
        if (!updated.media_pending) {
          if (isLatestReply) byId('mediaProgress').textContent = updated.media_warning || '';
          if (isLatestReply && !updated.audio_url && !updated.video_url && !updated.media_warning && byId('deviceSpeech').checked) {
            playMessage(updated, !busy);
          }
          mediaPolls.delete(messageId);
          return;
        }
        if (isLatestReply) byId('mediaProgress').textContent = updated.audio_url
          ? '語音已就緒，肖像影片仍在背景製作。'
          : '文字已就緒，語音或肖像影片正在背景製作；你可以繼續使用系統。';
      } catch (error) {
        if (error.name === 'AbortError') { mediaPolls.delete(messageId); return; }
      }
      setTimeout(poll, 1800);
    };
    setTimeout(poll, 600);
  }
  async function selectPhoto(photo) {
    if (busy || recording || paused) return;
    stopPlayback(); lastMedia = null;
    sceneQueue = null; sceneVersion++;
    selectedPhoto = photo; history = []; sceneUrl = '';
    byId('sceneWarning').textContent = '';
    byId('mediaProgress').textContent = '';
    byId('btnViewScene').disabled = true;
    byId('photoFocusImg').src = `/uploads/photos/${encodeURIComponent(photo.filename)}`;
    byId('photoFocusImg').style.display = 'block'; byId('photoFocusPlaceholder').style.display = 'none';
    showVisual(false); toggleAlbum(false); renderGallery(); renderTranscript();
    setBusy(true, '讀取這張照片的對話…');
    try {
      history = await request(`/api/chat/history/${encodeURIComponent(elderId)}?photo_filename=${encodeURIComponent(photo.filename)}`, undefined, 'GET');
      if (disposed) return;
      renderTranscript();
      const lastScene = [...history].reverse().find(m => m.image_url?.startsWith('/uploads/generated/'));
      if (lastScene) displayScene(lastScene.image_url, false);
      const lastReply = [...history].reverse().find(m => m.role === 'assistant'
        && (m.audio_url || m.video_url || (m.content && !m.image_url?.startsWith('/uploads/generated/'))));
      if (lastReply) {
        playMessage(lastReply, false);
        if (lastReply.media_pending) watchReplyMedia(lastReply.id, photo.filename);
        else byId('mediaProgress').textContent = lastReply.media_warning || '';
      }
      if (!history.length && capabilities?.gemini_configured) {
        status.textContent = 'AI 正在看照片…';
        const response = await request('/api/chat/photo-opening', {
          elder_id: elderId, photo_filename: photo.filename,
          tts_enabled: shouldGenerateServerVoice(),
        });
        if (!disposed) applyResponse(response);
      }
      idleStatus();
    } catch (error) { notify(error); }
    finally { setBusy(false); }
  }
  function renderGallery() {
    if (disposed) return;
    byId('photosGallery').innerHTML = photos.length ? photos.map(photo => `<div class="gallery-item ${selectedPhoto?.filename === photo.filename ? 'selected' : ''}"><button type="button" class="gallery-photo-select" data-photo="${esc(photo.filename)}" aria-label="選擇照片 ${esc(photo.original_name || photo.filename)}"><img src="/uploads/photos/${encodeURIComponent(photo.filename)}" alt="${esc(photo.original_name || '相簿照片')}" loading="lazy"></button><button class="gallery-item-delete" data-delete-photo="${esc(photo.filename)}" aria-label="刪除照片">✕</button></div>`).join('') : '<p class="gallery-placeholder">上傳一張想聊的照片。</p>';
    byId('photosGallery').querySelectorAll('[data-photo]').forEach(button => button.onclick = () => selectPhoto(photos.find(p => p.filename === button.dataset.photo)));
    byId('photosGallery').querySelectorAll('[data-delete-photo]').forEach(button => button.onclick = async () => {
      if (busy || recording || !confirm('確定刪除這張照片及相關對話與記憶？')) return;
      try {
        await request(`/api/upload/photo/${encodeURIComponent(button.dataset.deletePhoto)}?elder_id=${encodeURIComponent(elderId)}`, undefined, 'DELETE');
        photos = photos.filter(p => p.filename !== button.dataset.deletePhoto); elder.photos = photos;
        if (selectedPhoto?.filename === button.dataset.deletePhoto) {
          sceneQueue = null; sceneVersion++;
          selectedPhoto = null; history = []; sceneUrl = ''; lastMedia = null; stopPlayback();
          byId('photoFocusImg').style.display = 'none'; byId('photoFocusPlaceholder').style.display = 'flex';
          byId('btnViewScene').disabled = true; showVisual(false); renderTranscript(); idleStatus(); updateControls();
        }
        renderGallery();
      } catch (error) { notify(error); }
    });
  }
  async function sendText(text) {
    if (!text.trim() || !selectedPhoto || busy || paused) return;
    stopPlayback(); setBusy(true, 'AI 正在回應…');
    try {
      const response = await request('/api/chat', {
        elder_id: elderId, photo_filename: selectedPhoto.filename, message: text.trim(),
        defer_image: true, tts_enabled: shouldGenerateServerVoice(),
      });
      if (disposed) return;
      history.push({ role: 'user', content: text.trim() });
      byId('chatInput').value = '';
      applyResponse(response); idleStatus();
    } catch (error) { notify(error); }
    finally { setBusy(false); }
  }
  voiceButton.onclick = async () => {
    if (busy || paused) return;
    if (!recording) {
      try {
        stopPlayback();
        setBusy(true, '正在開啟麥克風…');
        await Recorder.start();
        if (disposed || paused) { await Recorder.stop(); return; }
        recording = true; status.textContent = '正在聆聽。說完請按「停止並送出」。';
      } catch (error) { notify(error); }
      finally { setBusy(false); }
      return;
    }
    recording = false; setBusy(true, '辨識語音中…');
    try {
      const blob = await Recorder.stop();
      if (!blob || blob.size < 500) throw new Error('錄音太短，請再說一次。');
      const data = new FormData(); data.append('file', blob, `voice.${blob.type.includes('mp4') ? 'mp4' : 'webm'}`);
      const response = await request('/api/upload/voice', data);
      if (!response.text?.trim()) throw new Error('尚未辨識到內容，請再試一次。');
      setBusy(false);
      if (!disposed && !paused) await sendText(response.text);
    } catch (error) { notify(error); }
    finally { setBusy(false); }
  };
  byId('chatTextForm').onsubmit = event => { event.preventDefault(); sendText(byId('chatInput').value); };
  byId('btnPauseChat').onclick = async () => {
    paused = !paused; stopPlayback();
    if (recording) { recording = false; await Recorder.stop(); }
    updateControls(); idleStatus();
    if (!paused) pumpScene();
  };
  byId('btnReplay').onclick = () => playMessage(lastMedia);
  byId('playbackSpeed').onchange = event => {
    if (playback) playback.playbackRate = Number(event.target.value);
    if (speechOutput && lastMedia) playMessage(lastMedia);
  };
  byId('deviceSpeech').onchange = () => { stopPlayback(); updateControls(); };
  byId('deviceSpeechLabel').hidden = !window.speechSynthesis;
  byId('btnViewPhoto').onclick = () => showVisual(false);
  byId('btnViewScene').onclick = () => { if (sceneUrl) showVisual(true); };
  byId('btnOpenAlbumDrawer').onclick = () => toggleAlbum(true);
  byId('btnCloseAlbumDrawer').onclick = () => toggleAlbum(false);
  overlay.onclick = () => toggleAlbum(false);
  container.onclick = event => { if (event.target.closest('[data-action="open-album"]')) toggleAlbum(true); };
  byId('chatElderSelector').onchange = event => App.navigate('chat', { elderId: event.target.value });
  byId('btnGenScene').onclick = async () => {
    if (!selectedPhoto || busy || sceneBusy || paused) return;
    setBusy(true, sceneUrl ? '依目前確認的細節更新場景…' : 'AI 正在畫出場景…');
    try {
      const response = await request('/api/chat/image', { elder_id: elderId, photo_filename: selectedPhoto.filename, defer_image: true });
      if (!disposed && response.image_pending) queueScene(response.memory_snapshot);
      if (!disposed && response.image_url) {
        displayScene(response.image_url);
        byId('sceneWarning').textContent = '';
        if (response.image_message || response.message) {
          history.push(response.image_message || response.message);
          renderTranscript();
        }
      }
      idleStatus();
    } catch (error) { notify(error); }
    finally { setBusy(false); }
  };
  byId('btnClearChat').onclick = () => {
    if (busy || recording) return;
    App.openModal(`<div class="modal-header"><h3>刪除對話與記憶</h3><button class="modal-close" aria-label="關閉" onclick="App.closeModal()">✕</button></div><p class="mb-2">刪除後，AI 將不再保留這些對話與確認的往事。</p><div class="flex gap-1 flex-wrap"><button class="btn btn-danger" id="clearPhotoRoom" ${!selectedPhoto ? 'disabled' : ''}>刪除這張照片的對話</button><button class="btn btn-danger" id="clearAllRooms">刪除此長者全部對話</button></div>`);
    const clear = async all => {
      if (!confirm(all ? '確定刪除此長者全部對話與記憶？' : '確定刪除這張照片的對話與記憶？')) return;
      App.closeModal(); stopPlayback(); setBusy(true, '正在刪除…');
      try {
        const query = all ? 'scope=all' : `scope=photo&photo_filename=${encodeURIComponent(selectedPhoto.filename)}`;
        await request(`/api/chat/history/${encodeURIComponent(elderId)}?${query}`, undefined, 'DELETE');
        sceneQueue = null; sceneVersion++;
        history = []; sceneUrl = ''; lastMedia = null; byId('btnViewScene').disabled = true;
        showVisual(false); renderTranscript(); idleStatus(); App.toast('對話與記憶已刪除', 'success');
      } catch (error) { notify(error); }
      finally { setBusy(false); }
    };
    document.getElementById('clearPhotoRoom').onclick = () => clear(false);
    document.getElementById('clearAllRooms').onclick = () => clear(true);
  };
  byId('photoLibraryInput').onchange = async event => {
    const files = [...event.target.files];
    if (!files.length) return;
    setBusy(true, '上傳照片中…');
    try {
      for (const file of files) {
        const data = new FormData(); data.append('file', file); data.append('elder_id', elderId);
        const response = await request('/api/upload/photo', data);
        photos.push({ filename: response.filename, original_name: file.name }); elder.photos = photos;
        renderGallery();
      }
      idleStatus();
    } catch (error) { notify(error); }
    finally { if (!disposed) event.target.value = ''; setBusy(false); }
  };
  renderGallery();
  try {
    capabilities = await request('/api/status', undefined, 'GET');
    if (disposed) return;
    const messages = capabilities.messages || [];
    byId('capabilityStatus').textContent = messages.length ? messages.join(' ') : 'AI 服務已就緒。';
    byId('capabilityStatus').classList.toggle('service-unavailable', !capabilities.gemini_configured);
    updateControls();
  } catch (error) {
    if (!disposed) byId('capabilityStatus').textContent = '無法確認 AI 服務狀態，請檢查伺服器。';
    notify(error);
  }
});
