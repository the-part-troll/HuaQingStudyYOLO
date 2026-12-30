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
if (form) {
    const input = form.elements.image;
    const drop = document.querySelector('#drop');
    const preview = document.querySelector('#preview');
    const info = document.querySelector('#file-info');
    const hint = info.textContent;
    const feedback = document.querySelector('#feedback');
    const start = document.querySelector('#start');
    start.disabled = true;
    let currentURL;

    function reject(message) {
        input.value = '';
        drop.querySelector('.prompt').hidden = false;
        drop.querySelector('.replace').hidden = preview.hidden = true;
        info.textContent = hint;
        feedback.className = 'error';
        feedback.textContent = message;
        start.disabled = true;
    }

    function select(files) {
        if (currentURL) URL.revokeObjectURL(currentURL);
        if (files.length !== 1) return reject('每次请选择一张图片。');
        const file = files[0];
        if (!/\.(jpe?g|png)$/i.test(file.name)) return reject('请选择 JPG 或 PNG 图片。');
        if (file.size > 10 * 1024 * 1024) return reject('图片不能超过 10 MB。');
        input.files = files;
        start.disabled = true;
        feedback.textContent = '';
        preview.onload = () => {
            const w = preview.naturalWidth, h = preview.naturalHeight;
            if (w * h > 16000000) return reject('图片超过 1600 万像素，请缩小后再试。');
            drop.querySelector('.prompt').hidden = true;
            drop.querySelector('.replace').hidden = preview.hidden = false;
            info.textContent = file.name + ' · ' + w + ' × ' + h;
            start.disabled = false;
        };
        preview.onerror = () => reject('无法读取图片，请重新选择。');
        currentURL = URL.createObjectURL(file);
        preview.src = currentURL;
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
        start.querySelector('span').textContent = '检测中…';
        feedback.className = '';
        feedback.textContent = '正在本机处理，首次加载模型需要稍等片刻。';
        form.setAttribute('aria-busy', 'true');
    });
    window.addEventListener('pageshow', event => {
        if (!event.persisted) return;
        form.removeAttribute('aria-busy');
        start.querySelector('span').textContent = '开始检测';
        if (input.files.length) select(input.files);
        else reject('');
    });
}
