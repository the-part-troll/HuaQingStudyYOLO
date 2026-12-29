import {TILE, can, drawHud, flames, landscape, oval, surface} from './art.js';

const field = document.querySelector('#meadow');
const counter = document.querySelector('#count');
const hint = document.querySelector('#hint');
const message = hint.querySelector('span');
const pause = document.querySelector('#pause');
const obstacles = document.querySelectorAll('header > *, #hint, #account-panel, #panel-title, .account-menu');
const touch = matchMedia('(pointer: coarse)').matches;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const instruction = touch ? '轻点着火的草地即可浇水' : message.textContent;
message.textContent = instruction;
drawHud();

const pointer = {x: 0, y: 0, visible: !touch, active: false, tilt: 0};
let ctx, ground, width, height, limit;
let spots = [], fires = [];
let clock = 0, nextFire = 4, score = 0, paused = false;
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

// 只在完整可见的格子上点火，并避开操作按钮和提示文字。
function ignite(preferred, existing) {
    const choices = spots.filter(p => fires.every(f => distance(p, f) >= TILE * 2.4)
        && (!pointer.active || distance(p, pointer) > TILE));
    if (!choices.length) return;
    const spot = preferred
        ? choices.reduce((a, b) => distance(a, preferred) < distance(b, preferred) ? a : b)
        : choices[Math.floor(Math.random() * choices.length)];
    fires.push({...existing, ...spot});
}

function newFire(preferred) {
    ignite(preferred, {heat: 1, age: preferred ? 1 : 0, recovery: 0, phase: Math.random() * 10});
}

function resize() {
    const oldW = width, oldH = height;
    const hadSpots = spots.length > 0;
    const scale = Math.max(2, Math.round(Math.min(field.clientWidth / 455, field.clientHeight / 262)));
    width = Math.ceil(field.clientWidth / scale);
    height = Math.ceil(field.clientHeight / scale);
    ctx = surface(width, height, field);
    ground = landscape(width, height);
    const reserved = [...obstacles].filter(el => el.getClientRects().length).map(el => el.getBoundingClientRect());
    spots = [];
    for (let y = TILE * 1.5; y + TILE <= height; y += TILE) {
        for (let x = TILE * 1.5; x + TILE <= width; x += TILE) {
            const px = x * field.clientWidth / width, py = y * field.clientHeight / height;
            const margin = TILE * scale * 0.8;
            if (reserved.some(r => px > r.left - margin && px < r.right + margin &&
                                   py > r.top - margin && py < r.bottom + margin)) continue;
            if (Math.min(x, width - x) < 48 && Math.min(y, height - y) < 60) continue;
            spots.push({x, y});
        }
    }
    limit = clamp(Math.round(spots.length / 21), 4, 7);
    const oldFires = fires;
    fires = [];
    if (oldW && hadSpots) {
        // 旋转屏幕时保留灭火进度，将火苗移到就近的可用格子。
        oldFires.slice(0, limit).forEach(f => ignite({x: f.x * width / oldW, y: f.y * height / oldH}, f));
        pointer.x *= width / oldW;
        pointer.y *= height / oldH;
    } else {
        const zones = width > height
            ? [[.19,.34], [.73,.26], [.46,.59], [.83,.68], [.24,.77], [.48,.23]]
            : [[.26,.28], [.73,.58], [.31,.77], [.72,.31]];
        for (const [x, y] of zones.slice(0, limit - 1)) {
            newFire({x: (x + Math.random() * .12 - .06) * width, y: (y + Math.random() * .1 - .05) * height});
        }
        const panel = document.querySelector('#account-panel');
        pointer.x = panel ? Math.round((panel.getBoundingClientRect().right + 30) / scale) : Math.round(width * .5);
        pointer.y = Math.round(height * (panel ? .53 : .4));
        if (pointer.x + 30 > width) pointer.visible = false;
    }
    paint();
}

function target() {
    return pointer.active && fires.find(f => f.heat > 0 &&
        Math.abs(pointer.x - f.x) <= TILE / 2 && Math.abs(pointer.y - f.y) <= TILE / 2);
}

function update(dt) {
    clock += dt;
    const hit = target();
    pointer.tilt += ((hit ? 1 : 0) - pointer.tilt) * (1 - Math.exp(-dt * 16));
    for (const f of fires) {
        f.age += dt;
        if (f.heat === 0) {
            f.recovery += dt / 2.6;
        } else if (hit === f) {
            f.heat = Math.max(0, f.heat - dt / 1.15);
            if (!f.heat) {
                counter.value = ++score;
                hint.classList.add('done');
            }
        } else {
            f.heat = Math.min(1, f.heat + dt * .24);
        }
    }
    fires = fires.filter(f => f.recovery < 1);
    if (clock >= nextFire) {
        if (fires.length < limit) newFire();
        nextFire = clock + 3 + Math.random() * 3;
    }
}

function rect(x, y, w, h, color) {
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x), Math.round(y), w, h);
}

function drawFire(f) {
    const {x, y, heat, recovery, phase} = f;
    const t = calm ? phase : clock + phase;
    const size = Math.min(1, f.age * 2) * (1 - recovery);
    ctx.save();
    ctx.globalAlpha = size;
    rect(x - 11, y - 11, 23, 23, '#bc7534ac');
    rect(x - 9, y - 9, 19, 20, '#965330');
    oval(ctx, x, y + 5, 10, 6, '#543536');
    oval(ctx, x, y + 6, 8, 4, '#392838');
    for (let i = -9; i <= 9; i += 3) {
        rect(x + i, y + 5 + (i * i % 7), 2, 1, heat > 0 ? '#ff8734' : '#787275');
    }
    if (heat > 0) {
        const power = Math.min(1, f.age * 2.6) * (.3 + .7 * heat);
        const glow = ctx.createRadialGradient(x, y, 0, x, y, 23);
        glow.addColorStop(0, '#ffcb36dc');
        glow.addColorStop(1, '#ff972000');
        ctx.fillStyle = glow;
        ctx.fillRect(x - 23, y - 23, 46, 46);
        const d = Math.round(TILE * power);
        ctx.drawImage(flames[Math.floor(t * 10) % flames.length], x - Math.floor(d / 2), y + 9 - d, d, d);
        if (!calm) {
            for (let i = 0; i < 7; i++) {
                const a = (t * .91 + i * .37) % 1;
                const cx = x + Math.sin(i * 8 + phase) * 7 + Math.sin(t * 4 + i) * 2;
                const cy = y + 4 - (10 + a * 19) * power;
                ctx.globalAlpha = Math.min(1, 1.6 - a * 1.6) * size;
                if (i < 2) {
                    const r = 1 + Math.floor(a * 2);
                    ctx.globalAlpha *= .38;
                    oval(ctx, Math.round(cx), Math.round(cy - 6), r, r, '#554451');
                } else {
                    rect(cx, cy, 1, 2, i % 2 ? '#fff6a0' : '#ff6a16');
                }
            }
        }
    } else {
        // 熄灭后焦土逐渐透明，透出该格原来的草地和花草。
        rect(x - 10, y - 10, 21, 21, '#47aec072');
        for (let i = 0; i < 6; i++) {
            const p = clamp(recovery * 3 - i * .11, 0, 1);
            ctx.globalAlpha = (1 - p) * .85;
            oval(ctx, x - 7 + i * 3, y + 3 - Math.round(p * 16), 2, 2, '#e6fff4');
        }
        ctx.globalAlpha = Math.sin(recovery * Math.PI);
        const top = y + 5 - Math.round(recovery * 11);
        rect(x, top, 1, y + 6 - top, '#176743');
        for (const side of [-1, 1]) {
            oval(ctx, x + 3 * side, top + side, 3, 2, '#287a3f');
            oval(ctx, x + 3 * side, top + side - 1, 2, 1, '#b4f260');
        }
    }
    ctx.restore();
}

function wateringCan() {
    if (!pointer.visible || paused) return;
    const {x, y, tilt} = pointer;
    const f = target();
    const flip = x + 28 > width ? -1 : 1;
    const angle = -35 * Math.PI / 180 * tilt;
    const ox = Math.round(x + flip * (15 + 4 * tilt));
    const oy = clamp(Math.round(y + 4 - 31 * tilt), 14, height - 9);
    if (f) {
        for (const u of [-1, 1]) for (const v of [-1, 1]) {
            rect(f.x + 11 * u, f.y + 11 * v, -4 * u, -v, '#ffffdb');
            rect(f.x + 11 * u, f.y + 11 * v, -u, -4 * v, '#ffffdb');
        }
        if (tilt > .52) {
            // 水滴起点与壶嘴共用同一个旋转中心，水流落在着火格中心。
            const sx = ox + flip * (-15 * Math.cos(angle) + 3 * Math.sin(angle));
            const sy = oy - 15 * Math.sin(angle) - 3 * Math.cos(angle);
            for (let i = 0; i < 25; i++) {
                const p = (clock * 2.9 + i * .13) % 1;
                const dx = sx + (f.x - sx) * p + Math.sin(p * Math.PI) * (i % 5 - 4) * 1.7 * flip;
                const dy = sy + (f.y + 5 - sy) * p * p;
                rect(dx, dy, 2, 2, '#1b8acd');
                rect(dx, dy, 1, 2, i % 2 ? '#efffff' : '#70f3ff');
            }
            for (let i = 0; i < 8; i++) {
                const p = (clock * 3.4 + i * .27) % 1;
                rect(f.x + (i % 2 ? -1 : 1) * p * 10, f.y + 6 - p * (1 - p) * 18, 2, 1, '#a4f9ff');
            }
        }
    }
    ctx.save();
    ctx.translate(ox, oy);
    ctx.scale(flip, 1);
    ctx.rotate(angle);
    ctx.drawImage(can, -16, -10);
    ctx.restore();
}

function butterfly(cx, cy, t, color) {
    const x = Math.round(cx + Math.sin(t) * 16 + Math.cos(t * 1.3) * 5);
    const y = Math.round(cy + Math.cos(t * 1.7) * 9 + Math.sin(t * 5) * 2);
    const wing = 2 + Math.round(Math.sin(t * 19));
    rect(x - 2, y + 6, 5, 1, '#25513144');
    rect(x, y - 1, 1, 4, '#402c42');
    for (const side of [-1, 1]) {
        const left = side < 0 ? x - wing : x + 1;
        rect(left, y - 2, wing, 3, '#46538c');
        rect(left, y - 2, wing, 2, color);
        rect(x + side, y + 1, side * 2, 1, '#ffffd3');
    }
}

function paint() {
    ctx.drawImage(ground, 0, 0);
    if (!calm) {
        butterfly(width * .32, height * .48, clock * .65, '#83e8ff');
        if (width > 300) butterfly(width * .69, height * .81, clock * .84 + 2, '#f5baff');
    }
    for (const fire of fires) drawFire(fire);
    wateringCan();
}

function move(e) {
    if (paused) return;
    pointer.visible = pointer.active = true;
    pointer.x = e.clientX * width / field.clientWidth;
    pointer.y = e.clientY * height / field.clientHeight;
}

field.addEventListener('pointermove', move);
field.addEventListener('pointerdown', move);
field.addEventListener('pointerleave', e => {
    // 触屏抬手后让水壶停在点击的位置，完成浇水。
    if (e.pointerType !== 'touch') pointer.visible = pointer.active = false;
});
field.addEventListener('pointercancel', () => pointer.visible = pointer.active = false);
field.addEventListener('keydown', e => {
    const arrows = {ArrowUp: [0,-1], ArrowDown: [0,1], ArrowLeft: [-1,0], ArrowRight: [1,0]};
    if (!arrows[e.key] || paused) return;
    e.preventDefault();
    const [dx, dy] = arrows[e.key];
    pointer.active = pointer.visible = true;
    pointer.x = clamp(Math.floor(pointer.x / TILE) + dx, 0, Math.floor(width / TILE) - 1) * TILE + TILE / 2;
    pointer.y = clamp(Math.floor(pointer.y / TILE) + dy, 0, Math.floor(height / TILE) - 1) * TILE + TILE / 2;
});

let last = 0, frame;
function animate(now) {
    if (now - last >= (calm ? 80 : 30)) {
        update(Math.min((now - last) / 1000, .1));
        paint();
        last = now;
    }
    frame = requestAnimationFrame(animate);
}

pause.addEventListener('click', () => {
    paused = !paused;
    pause.setAttribute('aria-pressed', paused);
    pause.title = paused ? '继续' : '暂停';
    pause.setAttribute('aria-label', pause.title);
    message.textContent = paused ? '已暂停，点击右上角继续' : instruction;
    hint.classList.toggle('done', !paused && score > 0);
    field.classList.toggle('ready', !paused);
    paint();
    if (paused) cancelAnimationFrame(frame);
    else frame = requestAnimationFrame(animate);
});

// 注册、表单报错或收起面板时，重新计算允许点火的区域。
const observer = new ResizeObserver(resize);
observer.observe(field);
obstacles.forEach(el => observer.observe(el));
resize();
field.classList.add('ready');
frame = requestAnimationFrame(animate);
