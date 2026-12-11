/** 使用瀏覽器麥克風錄音，每次停止都釋放裝置。 */
const Recorder = (() => {
  let mediaRecorder = null;
  let stream = null;
  let chunks = [];
  let timerInterval = null;
  let startedAt = 0;
  let lastDurationSeconds = 0;

  function release() {
    clearInterval(timerInterval);
    timerInterval = null;
    if (stream) stream.getTracks().forEach(track => track.stop());
    stream = null;
  }
  async function start() {
    if (mediaRecorder?.state === 'recording') throw new Error('已有錄音進行中');
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      throw new Error('此瀏覽器無法錄音，請使用本機 localhost 或 HTTPS 連線，或改用打字。');
    }
    chunks = [];
    lastDurationSeconds = 0;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = getSupportedMime();
      mediaRecorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      mediaRecorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      mediaRecorder.start(250);
      startedAt = Date.now();
      timerInterval = setInterval(() => {
        const timer = document.getElementById('recorderTimer');
        if (timer) timer.textContent = formatTime(getElapsedSeconds());
      }, 1000);
    } catch (error) { release(); throw error; }
  }
  function stop() {
    return new Promise(resolve => {
      if (!mediaRecorder || mediaRecorder.state === 'inactive') { release(); resolve(null); return; }
      mediaRecorder.onstop = () => {
        lastDurationSeconds = (Date.now() - startedAt) / 1000;
        const blob = new Blob(chunks, { type: mediaRecorder.mimeType || 'audio/webm' });
        release();
        resolve(blob);
      };
      mediaRecorder.stop();
    });
  }
  function getElapsedSeconds() { return Math.floor((Date.now() - startedAt) / 1000); }
  function getSupportedMime() {
    return ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'].find(type => MediaRecorder.isTypeSupported(type)) || '';
  }
  function formatTime(seconds) {
    return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
  }
  return { start, stop, formatTime, getElapsedSeconds, getLastDurationSeconds: () => lastDurationSeconds, isRecording: () => mediaRecorder?.state === 'recording' };
})();
