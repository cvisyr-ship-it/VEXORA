
const $ = id => document.getElementById(id);

let currentUrl = '';
let isBusy = false;

function message(text, error = false) {
    const status = $('status');
    status.textContent = text;
    status.className = 'status' + (error ? ' error' : '');
}

function humanSize(bytes) {
    if (!bytes || bytes <= 0) return 'الحجم غير معروف';

    const units = ['B', 'KB', 'MB', 'GB'];
    let size = bytes;
    let index = 0;

    while (size >= 1024 && index < units.length - 1) {
        size /= 1024;
        index++;
    }

    return size.toFixed(1) + ' ' + units[index];
}

function setBusy(value) {
    isBusy = value;
    $('check').disabled = value;
    $('download').disabled = value;
    $('audio').disabled = value;
}

function formatDuration(seconds) {
    if (!seconds) return '';

    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const remaining = seconds % 60;

    if (hours > 0) {
        return `المدة: ${hours}:${String(minutes).padStart(2, '0')}:${String(remaining).padStart(2, '0')}`;
    }

    return `المدة: ${minutes}:${String(remaining).padStart(2, '0')}`;
}

function showProgress() {
    let progress = document.getElementById('vexora-progress');

    if (!progress) {
        progress = document.createElement('div');
        progress.id = 'vexora-progress';

        progress.innerHTML = `
            <div style="display:flex;justify-content:space-between;gap:10px;margin:15px 0 8px;font-size:11px;color:#aabbd2">
                <span id="vexora-progress-label">جاري استلام الملف...</span>
                <span id="vexora-progress-percent">0%</span>
            </div>
            <div style="height:6px;background:rgba(255,255,255,.09);border-radius:20px;overflow:hidden">
                <div id="vexora-progress-bar" style="width:0%;height:100%;background:linear-gradient(90deg,#1765df,#70b5ff);border-radius:20px;transition:width .15s"></div>
            </div>
        `;

        $('result').appendChild(progress);
    }

    progress.hidden = false;
}

function updateProgress(loaded, total) {
    const bar = $('vexora-progress-bar');
    const percent = $('vexora-progress-percent');
    const label = $('vexora-progress-label');

    if (!bar || !percent || !label) return;

    if (total > 0) {
        const value = Math.min(100, Math.round((loaded / total) * 100));

        bar.style.width = value + '%';
        percent.textContent = value + '%';
        label.textContent = `تم استلام ${humanSize(loaded)} من ${humanSize(total)}`;
    } else {
        bar.style.width = '100%';
        percent.textContent = humanSize(loaded);
        label.textContent = 'جاري استلام الملف...';
    }
}

function hideProgress() {
    const progress = $('vexora-progress');
    if (progress) progress.hidden = true;
}

async function inspect() {
    if (isBusy) return;

    const url = $('url').value.trim();

    if (!url) {
        message('الصق رابط الفيديو أولاً.', true);
        return;
    }

    currentUrl = url;

    setBusy(true);
    $('result').hidden = true;
    hideProgress();

    message('جاري تحليل الرابط والتواصل مع المحرك...');

    try {
        const response = await fetch('/api/info', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ url })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || 'تعذر تحليل الرابط.');
        }

        $('title').textContent = data.title || 'فيديو بدون عنوان';

        $('duration').textContent = formatDuration(data.duration);

        const thumbnail = $('thumb');

        if (data.thumbnail) {
            thumbnail.src = data.thumbnail;
            thumbnail.hidden = false;
        } else {
            thumbnail.removeAttribute('src');
            thumbnail.hidden = true;
        }

        const quality = $('quality');
        quality.innerHTML = '';

        const best = document.createElement('option');
        best.value = 'best';
        best.textContent = 'أفضل جودة متاحة';
        quality.appendChild(best);

        const formats = Array.isArray(data.formats) ? data.formats : [];

        formats.forEach(format => {
            const option = document.createElement('option');

            option.value = format.id;
            option.textContent =
                (format.label || 'جودة غير محددة') +
                (format.filesize ? ' • ' + humanSize(format.filesize) : '');

            quality.appendChild(option);
        });

        $('result').hidden = false;

        message('تم تحليل الفيديو بنجاح. اختر الجودة المناسبة.');

    } catch (error) {
        message(error.message || 'حدث خطأ أثناء التحليل.', true);
    } finally {
        setBusy(false);
    }
}

async function getFile(audio = false) {
    if (isBusy || !currentUrl) return;

    setBusy(true);
    showProgress();

    message(
        audio
            ? 'جاري تجهيز الصوت، قد يستغرق ذلك بعض الوقت...'
            : 'جاري تجهيز الفيديو، قد يستغرق ذلك بعض الوقت...'
    );

    try {
        const response = await fetch('/api/download', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                url: currentUrl,
                format_id: audio ? 'best' : $('quality').value,
                audio_only: audio,
                audio_quality: $('audio-quality').value
            })
        });

        if (!response.ok) {
            let data = {};

            try {
                data = await response.json();
            } catch {}

            throw new Error(data.detail || 'فشل تجهيز الملف.');
        }

        if (!response.body) {
            throw new Error('المتصفح لا يدعم استقبال الملف بهذه الطريقة.');
        }

        const total = Number(response.headers.get('Content-Length')) || 0;
        const reader = response.body.getReader();

        const chunks = [];
        let loaded = 0;

        while (true) {
            const { done, value } = await reader.read();

            if (done) break;

            chunks.push(value);
            loaded += value.length;

            updateProgress(loaded, total);
        }

        const contentType =
            response.headers.get('Content-Type') ||
            (audio ? 'audio/mpeg' : 'video/mp4');

        const blob = new Blob(chunks, { type: contentType });

        if (!blob.size) {
            throw new Error('الملف المستلم فارغ.');
        }

        const disposition = response.headers.get('Content-Disposition') || '';

        let filename = audio ? 'VEXORA-audio.mp3' : 'VEXORA-video.mp4';

        const match = disposition.match(
            /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i
        );

        if (match) {
            try {
                filename = decodeURIComponent(match[1] || match[2]);
            } catch {}
        }

        const downloadUrl = URL.createObjectURL(blob);
        const anchor = document.createElement('a');

        anchor.href = downloadUrl;
        anchor.download = filename;

        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();

        setTimeout(() => URL.revokeObjectURL(downloadUrl), 30000);

        updateProgress(blob.size, total || blob.size);

        message('اكتمل التنزيل بنجاح.');

    } catch (error) {
        message(error.message || 'حدث خطأ أثناء التنزيل.', true);
    } finally {
        setBusy(false);
        setTimeout(hideProgress, 3500);
    }
}

$('check').addEventListener('click', inspect);

$('url').addEventListener('keydown', event => {
    if (event.key === 'Enter') inspect();
});

$('download').addEventListener('click', () => getFile(false));

$('audio').addEventListener('click', () => getFile(true));

$('url').addEventListener('input', () => {
    if ($('url').value.trim() !== currentUrl) {
        currentUrl = '';
        $('result').hidden = true;
        hideProgress();
        message('');
    }
});

$('paste').addEventListener('click', async () => {
    if (isBusy) return;

    try {
        const text = (await navigator.clipboard.readText()).trim();

        if (!text) {
            message('الحافظة فارغة. انسخ الرابط أولاً.', true);
            return;
        }

        $('url').value = text;
        $('url').dispatchEvent(new Event('input'));
        message('تم لصق الرابط.');
    } catch (error) {
        $('url').focus();
        message('تعذر اللصق التلقائي. اضغط مطولاً على الخانة واختر لصق.', true);
    }
});
