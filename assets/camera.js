const panel = document.querySelector('#camera');
const toggle = document.querySelector('#camera-toggle');
const state = document.querySelector('#camera-state');
const message = document.querySelector('#camera-message');
const elapsed = document.querySelector('#elapsed');
const link = document.querySelector('#session-link');
const video = document.querySelector('#live');
const overlay = document.querySelector('#overlay');
const pen = overlay.getContext('2d');
const objects = document.querySelector('#objects');
const csrf = document.querySelector('[name=csrfmiddlewaretoken]').value;
const colors = ['#92f1b1', '#ffda71', '#8aeaff', '#ffad9e', '#dbc0ff'];
let current = null;

async function post(url, body, signal) {
    const response = await fetch(url, {
        method: 'POST', body, signal, headers: {'X-CSRFToken': csrf}, cache: 'no-store',
    });
    if (response.redirected || response.status === 403) throw new Error('登录已失效，请重新登录。');
    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('检测服务暂时不可用。');
    const data = await response.json();
    if (!response.ok && !data.skip) throw new Error(data.error || '检测服务暂时不可用。');
    return data;
}

function showBoxes(boxes) {
    const {width, height} = overlay;
    pen.clearRect(0, 0, width, height);
    objects.replaceChildren();
    document.querySelector('#object-count').textContent = '当前画面 · ' + boxes.length + ' 个物体';
    const font = Math.max(14, Math.round(width / 34));
    pen.font = 'bold ' + font + 'px "Microsoft YaHei", sans-serif';
    pen.lineWidth = Math.max(2, width / 210);
    boxes.forEach(({label, confidence, xyxy}, index) => {
        const color = colors[index % colors.length];
        const score = (confidence * 100).toFixed(1) + '%';
        const [x1, y1, x2, y2] = xyxy;
        const text = (index + 1) + ' ' + label + ' ' + score;
        const w = Math.ceil(pen.measureText(text).width) + 10;
        const x = Math.max(0, Math.min(x1 * width, width - w));
        const y = Math.max(0, y1 * height - font - 8);
        pen.fillStyle = pen.strokeStyle = color;
        pen.strokeRect(x1 * width, y1 * height, (x2 - x1) * width, (y2 - y1) * height);
        pen.fillRect(x, y, w, font + 8);
        pen.fillStyle = '#192734';
        pen.fillText(text, x + 5, y + font + 1);

        const item = document.createElement('li');
        const name = document.createElement('span');
        const number = document.createElement('b');
        const value = document.createElement('strong');
        number.style.setProperty('--color', color);
        number.textContent = index + 1;
        name.append(number, label);
        value.textContent = score;
        item.append(name, value);
        objects.append(item);
    });
}

function switchMode(active) {
    panel.classList.toggle('on', active);
    toggle.querySelector('span').textContent = active ? '停止识别' : '开启摄像头';
    document.querySelector('#camera-info').hidden = active;
    document.querySelector('#live-results').hidden = !active;
}

function notifyExit(url) {
    const body = new URLSearchParams({csrfmiddlewaretoken: csrf});
    if (!navigator.sendBeacon?.(url, body)) {
        fetch(url, {method: 'POST', body, keepalive: true}).catch(() => {});
    }
}

async function stop(reason = '', leaving = false) {
    const session = current;
    if (!session) return;
    current = null;
    clearTimeout(session.next);
    clearInterval(session.timer);
    session.controller.abort();
    session.stream?.getTracks().forEach(track => track.stop());
    video.srcObject = null;
    video.hidden = overlay.hidden = true;
    document.querySelector('#standby').hidden = false;
    session.canvas.width = 0;
    showBoxes([]);
    switchMode(false);
    state.textContent = '已关闭';
    message.textContent = reason;
    if (!session.urls) return;
    link.href = session.urls.detail;
    link.hidden = false;
    if (leaving) return notifyExit(session.urls.stop);

    toggle.disabled = true;
    try {
        await post(session.urls.stop, null, AbortSignal.timeout(5000));
    } catch {
        if (!reason) message.textContent = '摄像头已关闭。本次记录将在断线超时后结束。';
    } finally {
        toggle.disabled = false;
    }
}

// 每次只发送当前画面，收到结果后才安排下一帧。不会补发跳过的帧。
async function detect(session) {
    if (session !== current) return;
    try {
        const canvas = session.canvas;
        const scale = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
        canvas.width = Math.round(video.videoWidth * scale);
        canvas.height = Math.round(video.videoHeight * scale);
        canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
        const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.8));
        if (session !== current) return;
        if (!jpeg) throw new Error('无法获取画面，请重新开启摄像头。');
        const sent = performance.now();
        const signal = AbortSignal.any([session.controller.signal, AbortSignal.timeout(25000)]);
        const data = await post(session.urls.frame, jpeg, signal);
        if (session !== current) return;
        if (data.stopped) return stop();
        if (!data.skip) {
            overlay.width = canvas.width;
            overlay.height = canvas.height;
            showBoxes(data.boxes || []);
            state.textContent = data.busy ? '检测忙碌，等待空闲…' :
                data.boxes.length ? '正在识别' : '当前画面未检测到物体';
        }
        const delay = data.busy ? 1200 : Math.max(0, 530 - (performance.now() - sent));
        session.next = setTimeout(() => detect(session), delay);
    } catch (err) {
        if (session === current) stop(err.name === 'Error' ? err.message : '连接中断，请重新开启摄像头。');
    }
}

async function start() {
    message.textContent = '';
    link.hidden = true;
    if (!navigator.mediaDevices?.getUserMedia) {
        message.textContent = '摄像头需要受支持的浏览器，请使用 localhost、127.0.0.1 或 HTTPS 访问。';
        return;
    }
    const session = {controller: new AbortController(), canvas: document.createElement('canvas')};
    current = session;
    switchMode(true);
    state.textContent = '等待摄像头授权…';
    elapsed.textContent = '00:00:00';
    try {
        const stream = await navigator.mediaDevices.getUserMedia({
            video: {width: {ideal: 960}, height: {ideal: 540}}, audio: false,
        });
        if (current !== session) return stream.getTracks().forEach(track => track.stop());
        session.stream = stream;
        stream.getVideoTracks()[0].onended = () => {
            if (current === session) stop('设备已断开或摄像头权限已撤销。');
        };
        video.srcObject = stream;
        video.hidden = false;
        document.querySelector('#standby').hidden = true;
        await video.play();
        if (current !== session) return;
        session.urls = await post(panel.dataset.start, null, AbortSignal.timeout(10000));
        if (current !== session) return notifyExit(session.urls.stop);
        const began = performance.now();
        session.timer = setInterval(() => {
            const seconds = Math.floor((performance.now() - began) / 1000);
            elapsed.textContent = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
                .map(n => String(n).padStart(2, '0')).join(':');
        }, 1000);
        state.textContent = '正在准备模型，首次加载需要几秒…';
        overlay.hidden = false;
        detect(session);
    } catch (err) {
        if (current !== session) return;
        const explanations = {
            NotAllowedError: '未获摄像头权限。请在浏览器的网站设置中允许摄像头后重试。',
            NotFoundError: '没有找到摄像头，请检查设备连接。',
            NotReadableError: '摄像头可能被其他程序占用，请关闭占用程序后重试。',
        };
        stop(explanations[err.name] || (err.name === 'Error' ? err.message : '无法开启检测，请检查设备和网络。'));
    }
}

toggle.disabled = false;
toggle.addEventListener('click', () => current ? stop() : start());
window.addEventListener('pagehide', () => stop('', true));
document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop('', true);
});
window.addEventListener('offline', () => stop('网络已断开，摄像头已关闭。'));
document.querySelector('.account form').addEventListener('submit', async event => {
    if (!current) return;
    event.preventDefault();
    const form = event.currentTarget;
    await stop();
    form.submit();
});
