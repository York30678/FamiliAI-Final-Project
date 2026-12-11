/** 長者資料、相簿與經同意的 AI 角色設定。 */
App.registerPage('elders', async (container, state) => {
  await App.loadElders();
  const esc = App.escapeHtml;
  container.innerHTML = `
    <section class="page-section fade-in">
      <div class="section-header"><h2>長者與 AI 角色設定</h2><button class="btn btn-primary" id="btnAddElder">➕ 新增長者</button></div>
      ${state.elders.length ? `<div class="grid-2">${state.elders.map(e => `
        <div class="card elder-card">
          <h3>${esc(e.name)}</h3>
          <p class="mt-1">${esc(e.background || '可補充長者喜歡的話題。')}</p>
          <p class="mt-1">📷 ${(e.photos || []).length} 張照片</p>
          <p>AI 角色 · ${esc(e.assistant_config?.assistant_name || 'FamiliAI')}</p>
          <div class="elder-actions">
            <button class="btn btn-primary" data-chat="${esc(e.id)}">💬 開始聊天</button>
            <button class="btn btn-secondary" data-photos="${esc(e.id)}">📷 上傳照片</button>
            <button class="btn btn-secondary" data-assistant="${esc(e.id)}">👤 角色設定</button>
            <button class="btn btn-danger" data-delete="${esc(e.id)}">🗑️ 刪除長者</button>
          </div>
        </div>`).join('')}</div>` : '<div class="empty-state"><p>先新增一位長者，再上傳想聊的照片。</p></div>'}
    </section>`;
  document.getElementById('btnAddElder').onclick = showAddElderModal;
  container.querySelectorAll('[data-chat]').forEach(b => b.onclick = () => App.navigate('chat', { elderId: b.dataset.chat }));
  container.querySelectorAll('[data-photos]').forEach(b => b.onclick = () => showUploadPhotoModal(b.dataset.photos));
  container.querySelectorAll('[data-assistant]').forEach(b => b.onclick = () => showAssistantConfigModal(b.dataset.assistant));
  container.querySelectorAll('[data-delete]').forEach(b => b.onclick = () => deleteElder(b.dataset.delete));
});

async function deleteElder(elderId) {
  const elder = App.state.elders.find(e => e.id === elderId);
  if (!elder || !confirm(`確定刪除「${elder.name}」及其照片、對話和記憶？刪除後無法復原。`)) return;
  try {
    const response = await fetch(`/api/elders/${encodeURIComponent(elderId)}`, { method: 'DELETE' });
    if (!response.ok) throw new Error((await response.json()).error || '刪除失敗');
    App.toast('已刪除長者資料', 'success');
    App.navigate('elders');
  } catch (error) { App.toast(error.message, 'error'); }
}

function showAddElderModal() {
  App.openModal(`
    <div class="modal-header"><h3>新增長者</h3><button class="modal-close" aria-label="關閉" onclick="App.closeModal()">✕</button></div>
    <form id="addElderForm">
      <div class="form-group"><label class="form-label" for="elderName">姓名或稱呼 *</label><input class="form-input" id="elderName" required maxlength="100" placeholder="例：王奶奶"></div>
      <div class="form-group"><label class="form-label" for="elderBirthYear">出生年份（選填）</label><input class="form-input" id="elderBirthYear" type="number" min="1900" max="${new Date().getFullYear()}" placeholder="例：1940"></div>
      <div class="form-group"><label class="form-label" for="elderBackground">想讓 AI 知道的背景（選填）</label><textarea class="form-textarea" id="elderBackground" placeholder="例：台北出生，喜歡種花，想聊以前的旅行。"></textarea></div>
      <button class="btn btn-primary btn-lg" type="submit">建立長者資料</button>
    </form>`);
  document.getElementById('addElderForm').onsubmit = async event => {
    event.preventDefault();
    const button = event.target.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      await App.API.post('/api/elders', {
        name: document.getElementById('elderName').value.trim(),
        birth_year: Number(document.getElementById('elderBirthYear').value) || null,
        background: document.getElementById('elderBackground').value.trim(),
      });
      App.closeModal();
      App.navigate('elders');
    } catch (error) { App.toast(error.message, 'error'); button.disabled = false; }
  };
}

function showUploadPhotoModal(elderId) {
  App.openModal(`
    <div class="modal-header"><h3>上傳想聊的照片</h3><button class="modal-close" aria-label="關閉" onclick="App.closeModal()">✕</button></div>
    <div class="form-group"><label class="form-label" for="photoInput">選擇照片（可多選）</label><input type="file" class="form-input" id="photoInput" accept="image/png,image/jpeg,image/webp" multiple></div>
    <button class="btn btn-primary btn-lg" id="btnUploadPhotos">上傳照片</button>`);
  document.getElementById('btnUploadPhotos').onclick = async event => {
    const files = [...document.getElementById('photoInput').files];
    if (!files.length) return App.toast('請先選擇照片');
    event.target.disabled = true;
    try {
      for (const file of files) {
        const data = new FormData();
        data.append('file', file); data.append('elder_id', elderId);
        await App.API.postForm('/api/upload/photo', data);
      }
      App.closeModal();
      App.toast('照片已上傳', 'success');
      App.navigate('elders');
    } catch (error) { App.toast(error.message, 'error'); event.target.disabled = false; }
  };
}

async function showAssistantConfigModal(elderId) {
  const esc = App.escapeHtml;
  let config;
  try { config = await App.API.get(`/api/elders/${encodeURIComponent(elderId)}/assistant`); }
  catch (error) { App.toast(error.message, 'error'); return; }
  let avatarImage = config.avatar_image || '';
  let voiceSample = config.voice_sample_audio || '';
  let recording = false;
  let pending = false;
  let disposed = false;
  App.openModal(`
    <div class="modal-header"><h3>AI 角色設定</h3><button class="modal-close" id="closeAssistantConfig" aria-label="關閉">✕</button></div>
    <p class="text-muted mb-2">家人協助設定長者熟悉的角色。聊天畫面會標示為 AI。</p>
    <div class="form-group"><label class="form-label" for="assistantNameInput">角色稱呼</label><input class="form-input" id="assistantNameInput" value="${esc(config.assistant_name || 'FamiliAI')}" maxlength="100" placeholder="例：阿翔"></div>
    <div class="form-group"><label class="form-label" for="assistantRelationship">和長者的關係</label><input class="form-input" id="assistantRelationship" value="${esc(config.relationship || '')}" maxlength="100" placeholder="例：孫子"></div>
    <div class="form-group"><label class="form-label" for="assistantStyle">說話習慣</label><textarea class="form-textarea" id="assistantStyle" maxlength="1000" placeholder="例：叫她奶奶，語速慢一些，常問她種的花。">${esc(config.speaking_style || '')}</textarea></div>
    <div class="form-group"><label class="consent-label"><input type="checkbox" id="assistantConsent" ${config.consent_granted ? 'checked' : ''}> 我已取得聲音與肖像本人同意，授權用於這個 AI 陪伴角色。</label></div>
    <div class="form-group"><label class="form-label" for="assistantAvatarInput">一張肖像照片（選填）</label><div id="assistantAvatarPreview">${avatarImage ? `<img src="${esc(avatarImage)}" alt="已授權的角色肖像" class="config-avatar">` : '尚未設定肖像'}</div><input class="form-input mt-1" type="file" id="assistantAvatarInput" accept="image/png,image/jpeg,image/webp"><button class="btn btn-secondary mt-1" id="btnUploadAssistantAvatar">上傳肖像</button></div>
    <div class="form-group"><label class="form-label" for="assistantVoiceInput">一段聲音樣本（選填）</label><p id="assistantVoiceHint">${voiceSample ? '已設定聲音樣本' : '尚未設定聲音樣本'}</p><p class="text-muted">請自然說 2 到 3 句話，建議 8 至 20 秒。</p><input class="form-input" type="file" id="assistantVoiceInput" accept="audio/*"><div class="flex gap-1 mt-1"><button class="btn btn-secondary" id="btnUploadAssistantVoice">上傳樣本</button><button class="btn btn-secondary" id="btnRecordAssistantVoice">🎙️ 開始錄音</button></div><p id="assistantRecordStatus" role="status"></p></div>
    <button class="btn btn-primary btn-lg" id="btnSaveAssistantConfig">儲存角色設定</button>`, { onClose: () => { disposed = true; if (recording) Recorder.stop(); recording = false; } });
  const consent = () => document.getElementById('assistantConsent')?.checked;
  function requireConsent() {
    if (consent()) return true;
    App.toast('請先取得本人同意，並勾選授權欄位');
    return false;
  }
  function setPending(value) {
    pending = value;
    ['btnUploadAssistantAvatar', 'btnUploadAssistantVoice', 'btnSaveAssistantConfig'].forEach(id => {
      const button = document.getElementById(id);
      if (button) button.disabled = value || recording;
    });
  }
  async function upload(file, endpoint) {
    const data = new FormData();
    data.append('file', file); data.append('elder_id', elderId); data.append('consent_granted', 'true');
    return App.API.postForm(endpoint, data);
  }
  document.getElementById('closeAssistantConfig').onclick = async () => {
    disposed = true;
    if (recording) { recording = false; await Recorder.stop(); }
    App.closeModal();
  };
  document.getElementById('btnUploadAssistantAvatar').onclick = async () => {
    if (!requireConsent() || pending || recording) return;
    const file = document.getElementById('assistantAvatarInput').files[0];
    if (!file) return App.toast('請選擇肖像照片');
    setPending(true);
    try {
      const response = await upload(file, '/api/upload/assistant/avatar');
      avatarImage = response.path;
      if (!disposed) document.getElementById('assistantAvatarPreview').innerHTML = `<img src="${esc(avatarImage)}" alt="已授權的角色肖像" class="config-avatar">`;
      App.toast('肖像已上傳', 'success');
    } catch (error) { App.toast(error.message, 'error'); }
    finally { setPending(false); }
  };
  async function uploadVoice(file) {
    setPending(true);
    try {
      const response = await upload(file, '/api/upload/assistant/voice-sample');
      voiceSample = response.path;
      if (!disposed) document.getElementById('assistantVoiceHint').textContent = '已設定聲音樣本';
      App.toast('聲音樣本已上傳', 'success');
    } catch (error) { App.toast(error.message, 'error'); }
    finally { setPending(false); }
  }
  document.getElementById('btnUploadAssistantVoice').onclick = async () => {
    if (!requireConsent() || pending || recording) return;
    const file = document.getElementById('assistantVoiceInput').files[0];
    if (!file) return App.toast('請選擇聲音檔案');
    await uploadVoice(file);
  };
  document.getElementById('btnRecordAssistantVoice').onclick = async event => {
    if (!requireConsent() || pending) return;
    try {
      if (!recording) {
        await Recorder.start();
        recording = true;
        setPending(false);
        event.target.textContent = '⏹ 停止錄音並上傳';
        document.getElementById('assistantRecordStatus').textContent = '錄音中，再按一次停止。';
      } else {
        recording = false;
        const blob = await Recorder.stop();
        event.target.textContent = '🎙️ 開始錄音';
        document.getElementById('assistantRecordStatus').textContent = '';
        if (!blob || Recorder.getLastDurationSeconds() < 5) { setPending(false); return App.toast('請至少錄製 5 秒'); }
        await uploadVoice(new File([blob], `voice.${blob.type.includes('mp4') ? 'mp4' : 'webm'}`, { type: blob.type }));
      }
    } catch (error) { recording = false; setPending(false); App.toast(error.message, 'error'); }
  };
  document.getElementById('btnSaveAssistantConfig').onclick = async () => {
    setPending(true);
    try {
      await App.API.put(`/api/elders/${encodeURIComponent(elderId)}/assistant`, {
        assistant_name: document.getElementById('assistantNameInput').value.trim() || 'FamiliAI',
        relationship: document.getElementById('assistantRelationship').value.trim(),
        speaking_style: document.getElementById('assistantStyle').value.trim(),
        consent_granted: consent(),
        avatar_image: avatarImage || null,
        voice_sample_audio: voiceSample || null,
      });
      App.closeModal(); App.toast('角色設定已儲存', 'success'); App.navigate('elders');
    } catch (error) { App.toast(error.message, 'error'); setPending(false); }
  };
}
