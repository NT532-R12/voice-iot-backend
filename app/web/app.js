'use strict';
const $ = (id) => document.getElementById(id);

function setTheme(theme) {
  const dark = theme === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const toggle = $('theme-toggle');
  if (toggle) {
    toggle.setAttribute('aria-pressed', String(dark));
    toggle.setAttribute('aria-label', dark ? 'Chuyển sang giao diện sáng' : 'Chuyển sang giao diện tối');
  }
  if ($('theme-label')) $('theme-label').textContent = dark ? 'Giao diện sáng' : 'Giao diện tối';
  if ($('theme-icon')) $('theme-icon').textContent = dark ? '☀' : '☾';
  document.querySelectorAll('.theme-label-el').forEach((el) => { el.textContent = dark ? 'Giao diện sáng' : 'Giao diện tối'; });
  document.querySelectorAll('.theme-icon-el').forEach((el) => { el.textContent = dark ? '☀' : '☾'; });
  try { localStorage.setItem('voice_theme', dark ? 'dark' : 'light'); } catch (_) {}
}

[$('theme-toggle'), $('theme-toggle-auth')].forEach((btn) => {
  if (btn) btn.addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
});
setTheme(document.documentElement.dataset.theme);

let token = sessionStorage.getItem('voice_token') || '';
let deviceId = localStorage.getItem('voice_device') || 'room-01';
let signup = false, socket, retry, recorder, chunks = [], recordedBlob = null;
$('device-id').value = deviceId;

if ($('whisper-model')) {
  $('whisper-model').value = localStorage.getItem('voice_whisper_model') || '';
  $('whisper-model').onchange = () => localStorage.setItem('voice_whisper_model', $('whisper-model').value);
}

if ($('toggle-password')) {
  $('toggle-password').onclick = () => {
    const input = $('password');
    input.type = input.type === 'password' ? 'text' : 'password';
  };
}

document.querySelectorAll('.nav-item').forEach((item) => {
  item.addEventListener('click', () => {
    document.querySelectorAll('.nav-item').forEach((n) => n.classList.remove('active'));
    item.classList.add('active');
  });
});

function notice(message) {
  const el = $('toast');
  el.textContent = message;
  el.classList.remove('hidden');
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => el.classList.add('hidden'), 5000);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(path, { ...options, headers });
  let body;
  try { body = await response.json(); } catch (_) { throw new Error(`HTTP ${response.status}`); }
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`);
  return body;
}

function showDashboard(user) {
  $('auth').classList.add('hidden');
  $('dashboard').classList.remove('hidden');
  const uname = user.username || user.email || 'User';
  if ($('user-name')) $('user-name').textContent = uname;
  if ($('user-email')) $('user-email').textContent = user.email || 'Đã xác thực Server';
  if ($('user-avatar')) $('user-avatar').textContent = uname.trim().charAt(0).toUpperCase();
  connect();
  refresh();
}

function showAuth() {
  clearTimeout(retry);
  if (socket) { socket.onclose = null; socket.close(); }
  $('auth').classList.remove('hidden');
  $('dashboard').classList.add('hidden');
  $('connection').textContent = '● Chưa kết nối';
  $('connection').classList.remove('online');
}

$('auth-toggle').onclick = () => {
  signup = !signup;
  $('username-label').classList.toggle('hidden', !signup);
  $('username').required = signup;
  $('auth-title').textContent = signup ? 'Tạo tài khoản' : 'Đăng nhập';
  if ($('auth-subtitle')) {
    $('auth-subtitle').textContent = signup
      ? 'Đăng ký tài khoản mới được quản lý trực tiếp trên Backend Server.'
      : 'Chào mừng quay lại! Vui lòng đăng nhập để điều phối và theo dõi giọng nói.';
  }
  if ($('auth-submit')) $('auth-submit').innerHTML = signup ? 'Đăng ký <span>→</span>' : 'Đăng nhập <span>→</span>';
  $('auth-toggle').textContent = signup ? 'Đã có tài khoản? Đăng nhập' : 'Chưa có tài khoản? Đăng ký ngay';
  $('password').autocomplete = signup ? 'new-password' : 'current-password';
};

$('auth-form').onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const payload = { email: $('email').value.trim(), password: $('password').value };
    if (signup) payload.username = $('username').value.trim();
    const result = await api(signup ? '/api/auth/register' : '/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    token = result.access_token;
    sessionStorage.setItem('voice_token', token);
    $('password').value = '';
    showDashboard(result.user);
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
  }
};

$('logout').onclick = async () => {
  try { await api('/api/auth/logout', { method: 'POST' }); }
  catch (_) { notice('Không thể thu hồi phiên trên server; phiên cục bộ đã đóng.'); }
  token = '';
  sessionStorage.removeItem('voice_token');
  showAuth();
};

function connect() {
  clearTimeout(retry);
  if (socket) { socket.onclose = null; socket.close(); }
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  socket = new WebSocket(`${scheme}//${location.host}/ws/updates`);
  socket.onopen = () => {
    $('connection').textContent = '● Trực tuyến';
    $('connection').classList.add('online');
  };
  socket.onmessage = (event) => {
    try {
      const message = JSON.parse(event.data);
      if (message.event === 'voice' && message.data.device_id === deviceId) {
        showResult(message.data);
        refreshHistory();
      }
    } catch (_) {}
  };
  socket.onclose = () => {
    $('connection').textContent = '● Mất kết nối';
    $('connection').classList.remove('online');
    if (token) retry = setTimeout(connect, 5000);
  };
  socket.onerror = () => socket.close();
}

function showResult(data) {
  $('translation').classList.add('hidden');
  $('empty').classList.add('hidden');
  $('result-body').classList.remove('hidden');
  const flags = { vi: '🇻🇳', en: '🇺🇸', ja: '🇯🇵' };
  $('language').textContent = `${flags[data.detected_language] || '🌐'} ${(data.detected_language || 'unknown').toUpperCase()}`;
  $('source').textContent = data.language_source || '—';
  $('confidence').textContent = `${((Number(data.language_confidence) || 0) * 100).toFixed(1)}%`;
  $('transcript').textContent = data.transcript || '—';
  $('intent').textContent = data.parsed_intent?.intent || 'unknown';
  $('reply').textContent = data.response_text || '—';
}

async function refreshHistory() {
  const selected = deviceId;
  try {
    const data = await api(`/api/voice/logs?device_id=${encodeURIComponent(selected)}`);
    if (selected !== deviceId) return;
    const list = $('history-list');
    list.replaceChildren();
    if (!data.items.length) { list.textContent = 'Chưa có lịch sử nhận diện.'; return; }
    if ($('result-body').classList.contains('hidden') && data.items[0].result) showResult(data.items[0].result);
    for (const item of data.items) {
      const row = document.createElement('div');
      row.className = 'history-row';
      const text = document.createElement('span');
      text.textContent = item.transcript || '—';
      const meta = document.createElement('small');
      meta.textContent = `${(item.language || '—').toUpperCase()} · ${item.intent || '—'} · ${item.timestamp || ''}`;
      row.append(text, meta);
      list.append(row);
    }
  } catch (error) {
    notice(error.message);
  }
}

function refresh() { refreshHistory(); }
$('refresh').onclick = refresh;

$('apply-device').onclick = () => {
  const id = $('device-id').value.trim();
  if (!id || id.includes('/')) return notice('Device ID không hợp lệ.');
  deviceId = id;
  localStorage.setItem('voice_device', id);
  $('result-body').classList.add('hidden');
  $('empty').classList.remove('hidden');
  refresh();
};

$('audio-file').onchange = () => {
  recordedBlob = null;
  $('playback').classList.add('hidden');
  $('file-label').textContent = $('audio-file').files[0]?.name || 'Chọn file âm thanh';
};

$('send-audio').onclick = async () => {
  const file = recordedBlob || $('audio-file').files[0];
  if (!file) return notice('Vui lòng chọn hoặc ghi âm.');
  const submittedDevice = deviceId;
  const form = new FormData();
  form.append('file', file, recordedBlob ? 'recording.webm' : file.name);
  form.append('device_id', submittedDevice);
  form.append('execute', 'false');
  form.append('source', 'web_voice');
  if ($('hint').value) form.append('language_hint', $('hint').value);
  if ($('whisper-model')?.value) form.append('whisper_model', $('whisper-model').value);
  $('send-audio').disabled = true;
  try {
    const result = await api('/api/voice/command', { method: 'POST', body: form });
    if (submittedDevice === deviceId) {
      showResult(result);
      refreshHistory();
    }
  } catch (error) {
    notice(error.message);
  } finally {
    $('send-audio').disabled = false;
  }
};

$('record').onclick = async () => {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      recordedBlob = new Blob(chunks, { type: recorder.mimeType });
      $('playback').src = URL.createObjectURL(recordedBlob);
      $('playback').classList.remove('hidden');
      $('file-label').textContent = 'Bản ghi mới';
      $('record').disabled = false;
      $('stop').disabled = true;
    };
    recorder.start();
    $('record').disabled = true;
    $('stop').disabled = false;
  } catch (_) {
    notice('Không thể truy cập micro. Hãy cấp quyền và dùng HTTPS hoặc localhost.');
  }
};

$('stop').onclick = () => { if (recorder && recorder.state !== 'inactive') recorder.stop(); };

$('translate').onclick = async () => {
  const text = $('transcript').textContent;
  const key = $('gemini-key').value.trim();
  if ($('result-body').classList.contains('hidden') || !text || text === '—') return notice('Chưa có transcript để dịch.');
  if (!key) return notice('Vui lòng nhập Gemini API key.');
  const language = $('translate-language').value;
  $('translate').disabled = true;
  try {
    const response = await fetch('https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'x-goog-api-key': key },
      body: JSON.stringify({ contents: [{ parts: [{ text: `Translate the following text into ${language}. Return only the translation.\n\n${text}` }] }] }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || `HTTP ${response.status}`);
    const result = data.candidates?.[0]?.content?.parts?.map((part) => part.text || '').join('');
    if (!result) throw new Error('Không nhận được bản dịch.');
    $('translation').textContent = result;
    $('translation').classList.remove('hidden');
  } catch (error) {
    notice(error.message);
  } finally {
    $('translate').disabled = false;
  }
};

if (token) {
  api('/api/auth/me').then(showDashboard).catch(() => {
    token = '';
    sessionStorage.removeItem('voice_token');
    showAuth();
  });
} else {
  showAuth();
}
