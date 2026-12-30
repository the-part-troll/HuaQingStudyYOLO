import {drawBrand, landscape, surface} from './art.js';

drawBrand();
const grass = document.querySelector('#grass');
function drawGrass() {
    const scale = Math.max(2, Math.round(Math.min(innerWidth / 455, innerHeight / 262)));
    const w = Math.ceil(innerWidth / scale), h = Math.ceil(innerHeight / scale);
    surface(w, h, grass).drawImage(landscape(w, h), 0, 0);
}
drawGrass();
window.addEventListener('resize', drawGrass);

const form = document.querySelector('#detect');
if (form && !form.elements.media.disabled) {
    const input = form.elements.media;
    const drop = document.querySelector('#drop');
    const picture = document.querySelector('#preview');
    const video = document.querySelector('#video-preview');
    const prompt = drop.querySelector('.prompt');
    const replace = drop.querySelector('.replace');
    const info = document.querySelector('#file-info');
    const hint = [...info.childNodes];
    const feedback = document.querySelector('#feedback');
    const start = document.querySelector('#start');
    start.disabled = true;
    let currentURL;

    function reset(message = '') {
        start.disabled = true;
        if (currentURL) URL.revokeObjectURL(currentURL);
        picture.onload = picture.onerror = video.onloadedmetadata = video.onerror = null;
        picture.removeAttribute('src');
        video.removeAttribute('src');
        video.load();
        prompt.hidden = false;
        replace.hidden = video.hidden = picture.hidden = true;
        info.replaceChildren(...hint);
        feedback.className = 'error';
        feedback.textContent = message;
        if (message) input.value = '';
    }

    function select(files) {
        reset();
        if (files.length !== 1) return reset('每次请选择一个文件。');
        const file = files[0];
        const isVideo = /\.mp4$/i.test(file.name);
        if (!isVideo && !/\.(jpe?g|png)$/i.test(file.name)) return reset('请选择 JPG、PNG 或 MP4 文件。');
        const limit = isVideo ? 50 : 10;
        if (file.size > limit * 1024 * 1024) return reset('文件不能超过 ' + limit + ' MB。');
        input.files = files;
        currentURL = URL.createObjectURL(file);

        function ready(media, detail) {
            prompt.hidden = true;
            replace.hidden = media.hidden = false;
            info.textContent = file.name + ' · ' + detail;
            start.disabled = false;
        }
        if (isVideo) {
            video.onloadedmetadata = () => {
                const w = video.videoWidth, h = video.videoHeight;
                if (video.duration > 60) return reset('视频时长不能超过 60 秒。');
                if (Math.max(w, h) > 1920 || Math.min(w, h) > 1080) return reset('视频分辨率不能超过 1080p。');
                ready(video, video.duration.toFixed(1) + ' 秒 · ' + w + ' × ' + h);
            };
            // 浏览器不一定支持原视频编码，最终由服务器核对真实格式。
            video.onerror = () => {
                info.textContent = file.name + ' · 浏览器无法预览，可提交给服务器检查';
                start.disabled = false;
            };
            video.src = currentURL;
        } else {
            picture.onload = () => {
                const w = picture.naturalWidth, h = picture.naturalHeight;
                if (w * h > 16000000) return reset('图片超过 1600 万像素，请缩小后再试。');
                ready(picture, w + ' × ' + h);
            };
            picture.onerror = () => reset('无法读取图片，请重新选择。');
            picture.src = currentURL;
        }
    }

    input.addEventListener('change', () => select(input.files));
    drop.addEventListener('dragover', event => {
        event.preventDefault();
        drop.classList.add('over');
    });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', event => {
        event.preventDefault();
        drop.classList.remove('over');
        select(event.dataTransfer.files);
    });
    form.addEventListener('submit', event => {
        if (start.disabled) return event.preventDefault();
        start.disabled = true;
        start.querySelector('span').textContent = '提交中…';
        feedback.className = '';
        feedback.textContent = '上传完成后任务将进入后台队列。';
        form.setAttribute('aria-busy', 'true');
    });
    window.addEventListener('pageshow', event => {
        if (!event.persisted) return;
        form.removeAttribute('aria-busy');
        start.querySelector('span').textContent = '开始检测';
        if (input.files.length) select(input.files);
        else reset();
    });
}

for (const job of document.querySelectorAll('[data-job]')) {
    const label = job.querySelector('[data-state]');
    const bar = job.querySelector('progress');
    async function poll() {
        try {
            const response = await fetch(job.dataset.job, {cache: 'no-store'});
            if (response.redirected || response.status === 404) return location.reload();
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (!data.pending) return location.reload();
            label.textContent = data.label + (data.status === 'running' && data.progress != null ? ' ' + data.progress + '%' : '');
            if (bar) bar.value = data.progress;
        } catch {
            label.textContent = '重新连接中…';
        }
        setTimeout(poll, 2000);
    }
    setTimeout(poll, 1200);
}

const player = document.querySelector('#playback');
if (player) {
    const markers = [...document.querySelectorAll('.hits button')];
    for (const marker of markers) {
        marker.addEventListener('click', () => {
            player.pause();
            player.currentTime = Number(marker.dataset.time) + 0.01;
            if (player.getBoundingClientRect().top < 0) player.scrollIntoView({block: 'center'});
        });
    }
    player.addEventListener('timeupdate', () => {
        const index = Math.floor(player.currentTime * 3 + 0.001);
        for (const marker of markers) {
            marker.classList.toggle('current', Math.round(Number(marker.dataset.time) * 3) === index);
        }
    });
}
