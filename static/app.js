
const $ = id => document.getElementById(id);
let currentUrl = '';

function message(text, error = false) {
  $('status').textContent = text;
  $('status').className = 'status' + (error ? ' error' : '');
}

function humanSize(n) {
  if (!n) return 'الحجم غير معروف';
  const units = ['B', 'KB', 'MB', 'GB'];
  let i = 0;

  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }

  return n.toFixed(1) + ' ' + units[i];
}

function showProgress(loaded, total) {
  const status = $('status');
  status.className = 'status';

  let percent = total ? Math.min(100, Math.round(loaded / total * 100)) : null;

  status.innerHTML = '';

  const title = document.createElement('div');
  title.textContent = percent === null
    ? `جاري استلام الملف... ${humanSize(loaded)}`
    : `جاري التنزيل... ${percent}%`;

  const track = document.createElement('div');
  track.style.cssText = `
    width:100%;
    height:10px;
    background:#26364e;
    border-radius:20px;
    overflow:hidden;
    margin-top:12px;
  `;

  const bar = document.createElement('div');
  bar.style.cssText = `
    height:100%;
    width:${percent === null ? 35 : percent}%;
    background:linear-gradient(90deg,#1685ff,#43a2ff);
    border-radius:20px;
    transition:width .2s ease;
  `;

  track.appendChild(bar);

  const details = document.createElement('small');
  details.style.cssText = `
    display:block;
    color:#91a1b8;
    margin-top:8px;
  `;

  details.textContent = total
    ? `${humanSize(loaded)} من ${humanSize(total)}`
    : `تم استلام ${humanSize(loaded)}`;

  status.append(title, track, details);
}

async function inspect() {
  const url = $('url').value.trim();

  if (!url) {
    message('الصق رابط الفيديو أولاً.', true);
    return;
  }

  currentUrl = url;
  $('check').disabled = true;
  $('result').hidden = true;

  message('جاري فحص الرابط...');

  try {
    const r = await fetch('/api/info', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });

    const d = await r.json();

    if (!r.ok) {
      throw new Error(d.detail || 'تعذر فحص الرابط');
    }

    $('title').textContent = d.title;

    $('duration').textContent = d.duration
      ? `المدة: ${Math.floor(d.duration / 60)}:${String(d.duration % 60).padStart(2, '0')}`
      : '';

    const im = $('thumb');

    if (d.thumbnail) {
      im.src = d.thumbnail;
      im.hidden = false;
    } else {
      im.hidden = true;
    }

    const sel = $('quality');
    sel.innerHTML = '';

    const best = document.createElement('option');
    best.value = 'best';
    best.textContent = 'أفضل جودة متاحة';
    sel.append(best);

    for (const f of d.formats || []) {
      const o = document.createElement('option');
      o.value = f.id;
      o.textContent = f.label +
        (f.filesize ? ' • ' + humanSize(f.filesize) : '');
      sel.append(o);
    }

    $('result').hidden = false;
    message('تم العثور على الفيديو. اختر الجودة المناسبة.');

  } catch (e) {
    message(e.message, true);
  } finally {
    $('check').disabled = false;
  }
}

async function getFile(audio) {
  const btn = audio ? $('audio') : $('download');

  btn.disabled = true;
  $('check').disabled = true;
  $('download').disabled = true;
  $('audio').disabled = true;

  message('جاري تجهيز الملف على الخادم، انتظر قليلاً...');

  try {
    const r = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: currentUrl,
        format_id: audio ? 'best' : $('quality').value,
        audio_only: audio
      })
    });

    if (!r.ok) {
      let d = {};
      try {
        d = await r.json();
      } catch {}

      throw new Error(d.detail || 'فشل التنزيل');
    }

    const total = Number(r.headers.get('Content-Length')) || 0;
    let loaded = 0;
    const chunks = [];

    if (r.body && r.body.getReader) {
      const reader = r.body.getReader();

      while (true) {
        const { done, value } = await reader.read();

        if (done) break;

        chunks.push(value);
        loaded += value.length;

        showProgress(loaded, total);
      }
    } else {
      const blob = await r.blob();
      chunks.push(blob);
      loaded = blob.size;
      showProgress(loaded, total || loaded);
    }

    const blob = new Blob(chunks, {
      type: audio ? 'audio/mpeg' : 'video/mp4'
    });

    const disp = r.headers.get('Content-Disposition') || '';
    let name = audio ? 'video.mp3' : 'video.mp4';

    const m = disp.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);

    if (m) {
      try {
        name = decodeURIComponent(m[1] || m[2]);
      } catch {}
    }

    const a = document.createElement('a');
    const u = URL.createObjectURL(blob);

    a.href = u;
    a.download = name;

    document.body.append(a);
    a.click();
    a.remove();

    setTimeout(() => URL.revokeObjectURL(u), 30000);

    message('اكتمل التنزيل بنجاح!');

  } catch (e) {
    message(e.message, true);
  } finally {
    btn.disabled = false;
    $('check').disabled = false;
    $('download').disabled = false;
    $('audio').disabled = false;
  }
}

$('check').addEventListener('click', inspect);

$('url').addEventListener('keydown', e => {
  if (e.key === 'Enter') inspect();
});

$('download').addEventListener('click', () => getFile(false));
$('audio').addEventListener('click', () => getFile(true));
