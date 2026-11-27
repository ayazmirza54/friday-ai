'use strict';
// VoicePad: a digital 5-key AI voice pad. Runs in any browser with speech recognition,
// and inside the Android app, which provides window.Native (speech, clipboard, open URL).

const AGENT = {
  ChatGPT: 'https://chatgpt.com/?q={q}',
  Claude: 'https://claude.ai/new?q={q}',
  Gemini: 'https://gemini.google.com/app',
  Grok: 'https://grok.com/?q={q}',
};
const APP = {
  Salesforce: 'https://login.salesforce.com', Gmail: 'https://mail.google.com', Zoom: 'https://zoom.us',
  Figma: 'https://www.figma.com', Notion: 'https://www.notion.so', Slack: 'https://app.slack.com',
  YouTube: 'https://www.youtube.com', Instagram: 'https://www.instagram.com', Jira: 'https://jira.atlassian.com',
};
const ICON = { dictate: '🎙', notes: '📝', translate: '🌐', rewrite: '✨', agent: '🤖', app: '↗' };
const HELP = {
  dictate: '', notes: 'Language for the notes (optional, defaults to the spoken language).',
  translate: 'Language to translate into, e.g. Spanish.', rewrite: 'Style, e.g. friendly and short.',
  agent: 'URL to open. {q} is replaced by what you said; otherwise your words are copied to paste in.',
  app: 'URL to open, e.g. https://www.notion.so',
};

const key = (label, type, target = '') => ({ label, type, target });
const dictate = key('Dictate', 'dictate');
const notes = key('Meeting Notes', 'notes');
const app = name => key(name, 'app', APP[name]);
const agent = name => key(name, 'agent', AGENT[name]);
const PRESETS = {
  Everyday: [dictate, notes, key('Translate', 'translate', 'Spanish'), key('Rewrite', 'rewrite', 'clear and professional'), agent('Claude')],
  Sales: [app('Salesforce'), app('Gmail'), app('Zoom'), notes, dictate],
  Designers: [app('Figma'), agent('ChatGPT'), app('Notion'), app('Slack'), dictate],
  Creators: [app('YouTube'), app('Instagram'), agent('ChatGPT'), app('Notion'), dictate],
  Students: [app('Notion'), app('Zoom'), agent('ChatGPT'), app('Gmail'), dictate],
  'Project Managers': [app('Jira'), app('Slack'), app('Notion'), notes, dictate],
};

// ---------- state ----------
const $ = id => document.getElementById(id);
let state = { preset: 'Everyday', keys: PRESETS.Everyday, apiKey: '', lang: navigator.language || 'en-US', history: [] };
try { Object.assign(state, JSON.parse(localStorage.getItem('voicepad') || '{}')); } catch {}
const save = () => { try { localStorage.setItem('voicepad', JSON.stringify(state)); } catch {} };

// ---------- platform helpers ----------
const isUrl = u => /^https?:\/\//i.test(u || '');
function openUrl(u) {
  if (!isUrl(u)) return setStatus('Key has no valid http(s) URL', 'error');
  window.Native ? Native.open(u) : window.open(u, '_blank', 'noopener');
}
async function copy(text) {
  try { window.Native ? Native.copy(text) : await navigator.clipboard.writeText(text); return true; } catch { return false; }
}
function setStatus(text, light = '') { $('status').textContent = text; $('light').className = 'light ' + light; }

// ---------- speech ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec, finalText = '', listening = false, onUpdate = () => {}, resolveStop = null, speechFailed = '';

function begin() {
  if (window.Native) return Native.start(state.lang);
  rec = new SR();
  rec.lang = state.lang; rec.continuous = true; rec.interimResults = true;
  rec.onresult = e => {
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) finalText += r[0].transcript + ' '; else interim += r[0].transcript;
    }
    onUpdate(finalText + interim);
  };
  rec.onerror = e => window.__speechError(e.error);
  rec.onend = window.__speechEnd;
  rec.start();
}
// Recognizers stop on silence; restart until the key is released so long notes keep going.
window.__speechEnd = () => {
  if (listening) { try { begin(); } catch { listening = false; } }
  if (!listening && resolveStop) { resolveStop(finalText.trim()); resolveStop = null; }
};
window.__speech = (text, isFinal) => { if (isFinal) finalText += text + ' '; onUpdate(finalText + (isFinal ? '' : text)); };
window.__speechError = code => {
  if (code === 'no-speech' || code === 'aborted') return;
  listening = false; speechFailed = code;
};

function startListening(cb) {
  if (!SR && !window.Native) { setStatus('Speech needs Chrome, Edge or Safari', 'error'); return false; }
  finalText = ''; speechFailed = ''; onUpdate = cb; listening = true;
  try { begin(); } catch (e) { listening = false; setStatus('Mic error: ' + e.message, 'error'); return false; }
  return true;
}
function stopListening() {
  return new Promise(res => {
    resolveStop = res; listening = false;
    window.Native ? Native.stop() : rec && rec.stop();
    setTimeout(() => resolveStop && (resolveStop(finalText.trim()), resolveStop = null), 4000); // never hang the pad
  });
}

// ---------- Claude ----------
async function claude(system, text) {
  if (!state.apiKey) throw new Error('Add your Anthropic API key in Settings (⚙) to use this key.');
  // shortcut: key is used straight from the browser; for a shared deployment, proxy it through a server.
  const r = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'content-type': 'application/json', 'x-api-key': state.apiKey, 'anthropic-version': '2023-06-01',
      'anthropic-dangerous-direct-browser-access': 'true', 'anthropic-beta': 'server-side-fallback-2026-07-01',
    },
    body: JSON.stringify({
      model: 'claude-opus-5-5', max_tokens: 16000, output_config: { effort: 'low' }, fallbacks: 'default',
      system, messages: [{ role: 'user', content: text }],
    }),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error?.message || 'Claude request failed (' + r.status + ')');
  if (j.stop_reason === 'refusal') throw new Error('Claude declined this request.');
  return j.content.filter(b => b.type === 'text').map(b => b.text).join('').trim();
}

const PROMPT = {
  translate: k => `Translate the user's text into ${k.target || 'English'}. Reply with only the translation.`,
  rewrite: k => `Rewrite the user's dictated text so it reads ${k.target || 'clear and professional'}. Fix grammar, remove filler words, keep the meaning. Reply with only the rewritten text.`,
  notes: k => `Turn this raw meeting transcript into notes: a one-line title, a 2-3 sentence summary, key points as bullets, decisions, and action items (with owners when named). Write in ${k.target || 'the language of the transcript'}. Plain text, no markdown headers.`,
};

// ---------- actions ----------
let busy = null; // index of the key currently recording

async function finish(k, text) {
  $('live').textContent = '';
  if (!text) return setStatus(speechFailed ? 'Mic error: ' + speechFailed : "Didn't catch that", 'error');
  let out = text;
  try {
    if (PROMPT[k.type]) { setStatus('Thinking…', 'thinking'); out = await claude(PROMPT[k.type](k), text); }
    if (k.type === 'agent') {
      openUrl(k.target.includes('{q}') ? k.target.replace('{q}', encodeURIComponent(text)) : k.target);
    }
  } catch (e) { $('out').textContent = text; return setStatus(e.message, 'error'); }
  $('outLabel').textContent = k.label; $('out').textContent = out;
  setStatus((await copy(out)) ? 'Done — copied to clipboard' : 'Done', 'done');
  state.history.unshift({ label: k.label, text: out, at: Date.now() });
  state.history = state.history.slice(0, 50); save(); renderHistory();
}

function press(i) {
  const k = state.keys[i];
  if (k.type === 'app' || (busy !== null && busy !== i)) return;
  if (k.type === 'notes' && busy === i) return; // second tap stops on release
  if (busy === null && startListening(t => { $('live').textContent = t; })) {
    busy = i; keyEl(i).classList.add('active');
    setStatus(k.type === 'notes' ? 'Recording notes — tap again to stop' : 'Listening…', 'listening');
  }
}
async function release(i, wasActive) {
  const k = state.keys[i];
  if (k.type === 'app') return openUrl(k.target);
  if (busy !== i || (k.type === 'notes' && !wasActive)) return;
  busy = null; keyEl(i).classList.remove('active');
  setStatus('Processing…', 'thinking');
  finish(k, await stopListening());
}

// ---------- rendering ----------
const keyEl = i => $('keys').children[i];
function renderKeys() {
  $('keys').replaceChildren(...state.keys.map((k, i) => {
    const b = document.createElement('div');
    b.className = 'key'; b.tabIndex = 0; b.setAttribute('role', 'button');
    b.setAttribute('aria-label', `${k.label} (${k.type}), key ${i + 1}`);
    b.innerHTML = `<button class="edit" aria-label="Edit ${k.label}">✎</button><span class="icon"></span><span class="label"></span>`;
    b.querySelector('.icon').textContent = ICON[k.type];
    b.querySelector('.label').textContent = k.label;
    b.querySelector('.edit').addEventListener('click', e => { e.stopPropagation(); edit(i); });
    let wasActive = false;
    b.addEventListener('pointerdown', e => {
      if (e.target.closest('.edit')) return;
      try { b.setPointerCapture(e.pointerId); } catch {} wasActive = busy === i; press(i);
    });
    b.addEventListener('pointerup', e => { if (!e.target.closest('.edit')) release(i, wasActive); });
    b.addEventListener('pointercancel', () => release(i, wasActive));
    b.addEventListener('contextmenu', e => e.preventDefault());
    return b;
  }));
}
function renderHistory() {
  $('history').replaceChildren(...state.history.map(h => {
    const li = document.createElement('li');
    li.innerHTML = '<b></b><span></span>';
    li.querySelector('b').textContent = h.label;
    li.querySelector('span').textContent = h.text.slice(0, 140);
    li.onclick = () => { $('outLabel').textContent = h.label; $('out').textContent = h.text; };
    return li;
  }));
}

// ---------- editor & settings ----------
function edit(i) {
  const k = state.keys[i], d = $('editor');
  $('eLabel').value = k.label; $('eType').value = k.type; $('eTarget').value = k.target;
  const sync = () => {
    const t = $('eType').value;
    $('eTargetWrap').hidden = t === 'dictate'; $('eTargetHelp').textContent = HELP[t];
    $('eTarget').type = t === 'app' || t === 'agent' ? 'url' : 'text';
    $('eTarget').required = t === 'app' || t === 'agent';
  };
  $('eType').onchange = sync; sync();
  d.onclose = () => {
    if (d.returnValue !== 'save') return;
    state.keys = state.keys.map((x, j) => j === i ? key($('eLabel').value.trim(), $('eType').value, $('eTarget').value.trim()) : x);
    state.preset = 'Custom'; save(); renderPreset(); renderKeys();
  };
  d.showModal();
}
function renderPreset() {
  const names = [...Object.keys(PRESETS), ...(state.preset === 'Custom' ? ['Custom'] : [])];
  $('preset').replaceChildren(...names.map(n => new Option(n, n, false, n === state.preset)));
}
$('preset').onchange = e => { if (PRESETS[e.target.value]) { state.preset = e.target.value; state.keys = PRESETS[state.preset]; save(); renderPreset(); renderKeys(); } };
$('openSettings').onclick = () => { $('apiKey').value = state.apiKey; $('lang').value = state.lang; $('settings').showModal(); };
$('settings').onclose = () => {
  if ($('settings').returnValue !== 'save') return;
  state.apiKey = $('apiKey').value.trim(); state.lang = $('lang').value.trim() || 'en-US'; save();
};
$('copyOut').onclick = async () => setStatus((await copy($('out').textContent)) ? 'Copied' : 'Copy failed', 'done');

// Keyboard: hold 1–5 like the physical keys.
const typing = () => document.querySelector('dialog[open]') || /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName);
const held = {};
addEventListener('keydown', e => {
  const i = +e.key - 1;
  if (e.repeat || typing() || !(i >= 0 && i < 5)) return;
  held[i] = busy === i; press(i);
});
addEventListener('keyup', e => {
  const i = +e.key - 1;
  if (typing() || !(i >= 0 && i < 5)) return;
  release(i, held[i]);
});

renderPreset(); renderKeys(); renderHistory();
