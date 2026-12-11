/**
 * FamiliAI — Main App Framework
 * SPA routing, API helpers, global state, toasts, modals
 */

const App = (() => {
  // ─── State ───────────────────────────────────────────
  const state = {
    currentPage: 'home',
    elders: [],
    selectedElder: null,

  };

  // ─── API helpers ─────────────────────────────────────
  const API = {
    async get(url) {
      const res = await fetch(url);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || '請求失敗');
      }
      return res.json();
    },
    async post(url, body) {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || '請求失敗');
      }
      return res.json();
    },
    async postForm(url, formData) {
      const res = await fetch(url, { method: 'POST', body: formData });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || '上傳失敗');
      }
      return res.json();
    },
    async put(url, body) {
      const res = await fetch(url, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || '請求失敗');
      }
      return res.json();
    },
  };

  // ─── Routing ─────────────────────────────────────────
  const pages = {};   // registered by page modules
  let pageCleanup = null;
  let modalCleanup = null;
  let pendingParams = null;

  function normalizePage(page) {
    if (!page) return 'home';
    if (!pages[page]) return 'home';
    return page;
  }

  function registerPage(name, renderFn) {
    pages[name] = renderFn;
  }

  function navigate(page, params) {
    const target = normalizePage(page);
    state.currentPage = target;
    if (params?.elderId) state.selectedElder = params.elderId;
    if (window.location.hash !== `#${target}`) {
      pendingParams = params;
      window.location.hash = target;
    } else {
      render(params);
    }
  }

  function render(params) {
    closeModal();
    if (pageCleanup) pageCleanup();
    pageCleanup = null;
    const app = document.getElementById('app');
    const fn = pages[state.currentPage];
    if (fn) {
      app.innerHTML = '';
      fn(app, state, params);
    }
    updateNavActive();
  }

  function updateNavActive() {
    document.querySelectorAll('.nav-links a').forEach(a => {
      a.classList.toggle('active', a.dataset.page === state.currentPage);
    });
  }

  // ─── Text scale controls (elder-friendly) ───────────
  function setTextScale(scalePct) {
    const min = 100;
    const max = 130;
    const next = Math.max(min, Math.min(max, scalePct));
    document.documentElement.style.fontSize = `${next}%`;
    localStorage.setItem('ui_text_scale', String(next));
  }

  function setupTextScaleControls() {
    const saved = Number(localStorage.getItem('ui_text_scale') || 112);
    setTextScale(Number.isFinite(saved) ? saved : 112);

    const decreaseBtn = document.getElementById('decreaseTextBtn');
    const increaseBtn = document.getElementById('increaseTextBtn');

    if (decreaseBtn) {
      decreaseBtn.addEventListener('click', () => {
        const current = Number(localStorage.getItem('ui_text_scale') || 112);
        setTextScale(current - 6);
      });
    }

    if (increaseBtn) {
      increaseBtn.addEventListener('click', () => {
        const current = Number(localStorage.getItem('ui_text_scale') || 112);
        setTextScale(current + 6);
      });
    }
  }

  // ─── Toast notifications ─────────────────────────────
  function toast(message, type = 'info') {
    const icons = { success: '✅', error: '❌', info: 'ℹ️' };
    const container = document.getElementById('toastContainer');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = `${icons[type] || ''} ${message}`;
    container.appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  // ─── Modal ───────────────────────────────────────────
  function openModal(html, options = {}) {
    if (modalCleanup) modalCleanup();
    modalCleanup = options.onClose || null;
    const overlay = document.getElementById('modalOverlay');
    const content = document.getElementById('modalContent');
    content.className = 'modal';
    if (options.className) {
      content.classList.add(options.className);
    }
    content.innerHTML = html;
    overlay.classList.add('active');
  }

  function closeModal() {
    if (modalCleanup) modalCleanup();
    modalCleanup = null;
    document.getElementById('modalOverlay').classList.remove('active');
  }

  // ─── Loading ─────────────────────────────────────────
  function showLoading(text = '處理中…') {
    const el = document.getElementById('loadingOverlay');
    document.getElementById('loadingText').textContent = text;
    el.style.display = 'flex';
  }
  function hideLoading() {
    document.getElementById('loadingOverlay').style.display = 'none';
  }

  // ─── Data loaders ────────────────────────────────────
  async function loadElders() {
    try {
      state.elders = await API.get('/api/elders');
    } catch (e) {
      console.error('載入長者資料失敗', e);
    }
  }

  // ─── Init ────────────────────────────────────────────
  function init() {
    setupTextScaleControls();

    // Hash routing
    const hash = window.location.hash.replace('#', '') || 'home';
    state.currentPage = normalizePage(hash);
    if (state.currentPage !== hash) {
      window.location.hash = state.currentPage;
    }

    window.addEventListener('hashchange', () => {
      const page = window.location.hash.replace('#', '') || 'home';
      state.currentPage = normalizePage(page);
      if (state.currentPage !== page) {
        window.location.hash = state.currentPage;
      }
      const params = pendingParams;
      pendingParams = null;
      render(params);
    });

    // Navbar scroll effect
    window.addEventListener('scroll', () => {
      document.getElementById('navbar').classList.toggle('scrolled', window.scrollY > 10);
    });

    // Modal close on overlay click
    document.getElementById('modalOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'modalOverlay') closeModal();
    });

    // Mobile nav toggle
    document.getElementById('navToggle').addEventListener('click', () => {
      document.getElementById('navLinks').classList.toggle('open');
    });

    // Boot
    loadElders().then(() => render());
  }

  // ─── Public API ──────────────────────────────────────
  return {
    state, API, init, navigate, render, registerPage,
    toast, openModal, closeModal, showLoading, hideLoading,
    loadElders,
    setPageCleanup(fn) { pageCleanup = fn; },
    escapeHtml(value) {
      const el = document.createElement('span');
      el.textContent = String(value ?? '');
      return el.innerHTML.replaceAll('\"', '&quot;').replaceAll("'", '&#39;');
    },
  };
})();
