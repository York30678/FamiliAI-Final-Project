/** FamiliAI 入口與已建立的長者。 */
App.registerPage('home', (container) => {
  const esc = App.escapeHtml;
  container.innerHTML = `
    <section class="hero fade-in">
      <h1>熟悉的聲音，陪您聊一張照片</h1>
      <p class="subtitle">FamiliAI 陪獨居長者聊日常與往事。選一張想聊的照片，用自己的話說，也能修正 AI 畫出的回憶場景。</p>
      <div class="flex gap-1 items-center" style="justify-content:center;flex-wrap:wrap">
        <button class="btn btn-primary btn-lg" onclick="App.navigate('chat')">💬 開始照片聊天</button>
        <button class="btn btn-secondary btn-lg" onclick="App.navigate('elders')">👤 設定長者與 AI 角色</button>
      </div>
    </section>
    <section class="hero-features fade-in">
      <div class="hero-feature"><h3>熟悉的陪伴者</h3><p>經本人同意設定熟悉的肖像、聲音與說話習慣，畫面會清楚標示 AI。</p></div>
      <div class="hero-feature"><h3>照片由您選</h3><p>從照片看得到的細節聊起，人物與往事由您確認，讓下次聊天接得上。</p></div>
      <div class="hero-feature"><h3>畫面跟著故事走</h3><p>AI 畫出您描述的場景。說出哪裡不同，就能調整圖片裡的細節。</p></div>
    </section>
    ${App.state.elders.length ? `<section class="page-section"><h2 class="mb-2">選擇聊天的長者</h2><div class="grid-3">
      ${App.state.elders.map(e => `<button class="card elder-card" type="button" data-elder="${esc(e.id)}"><h3>${esc(e.name)}</h3><p class="mt-1">📷 ${(e.photos || []).length} 張照片</p></button>`).join('')}
    </div></section>` : ''}`;
  container.querySelectorAll('[data-elder]').forEach(button => {
    button.addEventListener('click', () => App.navigate('chat', { elderId: button.dataset.elder }));
  });
});
