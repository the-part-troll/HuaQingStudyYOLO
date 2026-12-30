// 所有图案按低分辨率像素绘制，放大时保持清晰的方格边缘。
export const TILE = 24;

export function surface(width, height, canvas = document.createElement('canvas')) {
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    ctx.imageSmoothingEnabled = false;
    return ctx;
}

function sprite(rows, colors) {
    const ctx = surface(Math.max(...rows.map(row => row.length)), rows.length);
    rows.forEach((row, y) => [...row].forEach((key, x) => {
        if (key !== '.') {
            ctx.fillStyle = colors[key];
            ctx.fillRect(x, y, 1, 1);
        }
    }));
    return ctx.canvas;
}

export const can = sprite([
    '............kkkkkkkk......',
    '...........kwwcccccck.....',
    '..........kwckkkkkkcbk....',
    '...k......kck......kbk....',
    '..kwk.....kck......kbk....',
    '.kwgkk..kkkkkkkkkkkkkkk...',
    'kwggdk..kwwwwcccccccbkdkk.',
    'kgddkck.kccllllaaaaabkccbk',
    '.kkkackkkclaaaaaaaabk.kkbk',
    '....kbakkcaaaawwaaabk..kbk',
    '.....kbakcaawwggwwabk..kbk',
    '......kbkcaawwggwwabk.kcbk',
    '.......kkcaaaawwaabbkkcbk.',
    '........kcaaaaaabbbbkbbk..',
    '........kbbbbbbbbbbdkdk...',
    '........kggggggggggok.....',
    '........kdddddddddddk.....',
    '.........kkkkkkkkkkk......',
], {k:'#182e40', d:'#165479', b:'#197da0', a:'#36b8c6', c:'#83ebe3', l:'#b5fff1',
    w:'#fff8dc', g:'#ffce58', o:'#c86a2d'});

const drop = sprite([
    '......x......', '.....xbx.....', '.....xcx.....', '....xccbx....',
    '...xccbbbx...', '..xccbbbbbx..', '.xcwwbbbbbbx.', '.xwwbbbbbaax.',
    'xcwbbbbbbaaax', 'xcbbbbbbbaaax', 'xcbbbbbaaaaax', '.xcbbbaaaadx.',
    '.xbbaaaaaddx.', '..xbaaadddx..', '...xxxxxxx...'
], {x:'#292541', c:'#75fafd', b:'#26ceee', w:'#edffff', a:'#218ee1', d:'#205196'});

// 用几层摆动方向不同的火舌组成动画帧，不需要外部图片。
function flameFrame(phase) {
    const ctx = surface(TILE, TILE);
    const wave = offset => Math.sin(phase + offset);
    function tongue(x, y, height, width, lean, color, pad = 0) {
        ctx.fillStyle = color;
        for (let i = 0; i < height; i++) {
            const t = (i + 0.5) / height;
            const r = Math.max(0.55, width * Math.sin(Math.PI * Math.pow(t, 0.68)));
            const center = x + lean * t * t + wave(t * 7 + x) * t * 1.4;
            const left = Math.round(center - r);
            ctx.fillRect(left - pad, y - i - pad, Math.round(center + r) - left + pad * 2, 1 + pad * 2);
        }
    }
    const lobes = [
        [12, 21, 20 + Math.round(1.5 * wave(0)), 5.6, 1.9 * wave(1)],
        [6.5, 20, 11 + Math.round(1.5 * wave(2)), 3.4, -2],
        [17.5, 20, 13 + Math.round(1.5 * wave(4)), 3.4, 2],
    ];
    for (const lobe of lobes) tongue(...lobe, '#ad311e', 1);
    for (const lobe of lobes) tongue(...lobe, '#f54a14');
    tongue(12, 21, 16 + 2 * wave(0), 5, 1, '#ff8712');
    tongue(7.5, 20, 8 + 1.7 * wave(2), 3.2, -2, '#ff9310');
    tongue(16.5, 20, 10 + 2 * wave(4), 3.3, 1, '#ff9310');
    tongue(12, 21, 12 + 1.5 * wave(2), 4.3, -1.5, '#ffe036');
    tongue(15, 20, 7 + wave(5), 2.8, 1.2, '#ffe036');
    tongue(9, 20, 6 + wave(4), 2.8, -1.5, '#ffe036');
    tongue(12, 21, 7 + wave(4), 3.5, 1.4, '#fffbc3');
    return ctx.canvas;
}

export const flames = Array.from({length: 10}, (_, i) => flameFrame(i * Math.PI / 5));

export function drawHud() {
    surface(can.width, can.height, document.querySelector('#can')).drawImage(can, 0, 0);
    surface(drop.width, drop.height, document.querySelector('#drop')).drawImage(drop, 0, 0);
    const sprig = document.querySelector('#sprig');
    if (sprig) {
        const petals = sprite([
            '........kkk..........kkk',
            '.......kllgk........klgk',
            '.......klggk..kkk..klggk',
            '..kkkk.kggdk.kllgkkggdk.',
            '..kllgkkgddk.klggkgddk..',
            '...klggdkkkkkgdgddkkk...',
            '....kkdkwWWWwkdkkk.kkk..',
            '.kkkkkkkwWWWwkk..kkllgk.',
            'klggkkwwwoooWWWkkllggk..',
            'klggdkwWwhyyWWWkggddk...',
            '.kggdkwWwhyowwwkddkk....',
            '..kkddkkwWWWwkkggggk....',
            '....kkgkwWWWwkddkkk.....',
            '....klggkkkkkgdk........',
            '...klggdk..kggdk........',
            '...kggdk....kddk........',
            '...kkk.......kk.........',
        ], {k:'#3b3330', d:'#287040', g:'#78bb39', l:'#ceeb50', W:'#fffef1',
            w:'#ffe4a5', h:'#f29b1f', o:'#bf671e', y:'#ffde44'});
        surface(petals.width, petals.height, sprig).drawImage(petals, 0, 0);
    }
    drawBrand();
}

export function drawBrand() {
    // 火眼金壶。每字 18 × 18 像素，保留木色描边和下方的立体阴影。
    const rows = [
        '........##........   ........#########.   ........##........   ........##........',
        '........##........   ######..#########.   .......####.......   .################.',
        '........##........   ######..##.....##.   ......######......   .################.',
        '...##...##....##..   ##..##..##.....##.   ....####..####....   ........##........',
        '...##...##...###..   ##..##..#########.   ..####......####..   ...############...',
        '...##...##...##...   ######..#########.   ####..........####   ...############...',
        '..###...##..###...   ######..##.....##.   ##..##########..##   ..................',
        '..##....##.###....   ##..##..##.....##.   ....##########....   ##################',
        '.###...####.......   ##..##..#########.   ........##........   ##################',
        '.##....####.......   ######..#########.   ..##############..   ##..............##',
        '.......#####......   ######..##.##..##.   ..##############..   ##....##..##....##',
        '......###.###.....   ##..##..##.##.###.   ........##........   ......##..##......',
        '.....###...###....   ##..##..##..####..   ...##...##...##...   ..##..##..##..##..',
        '....###.....###...   ######..##..###...   ...###..##..###...   ..###.##..##.###..',
        '...###.......###..   ######..##...###..   ....##..##..##....   ...##.##..##.##...',
        '..###.........###.   ##......####..###.   ........##........   ......##..##......',
        '.###...........###   ........###....###   .################.   .################.',
        '###.............##   ........##......##   .################.   .################.',
    ];
    const title = surface(110, 25, document.querySelector('#brand'));
    title.drawImage(flames[1], 0, 0);
    for (const edge of [2, 1, 0]) {
        rows.forEach((row, y) => {
            const ivory = y < 12 ? '#fff8d9' : '#ffd477';
            const gold = y < 5 ? '#fff5ac' : y < 13 ? '#ffda56' : '#ffa93d';
            for (let x = 0; x < row.length; x++) {
                if (row[x] !== '#') continue;
                title.fillStyle = edge === 2 ? '#442538' : edge ? '#8e4526' : x < 42 ? ivory : gold;
                title.fillRect(26 + x - edge, 3 + y - edge, 1 + edge * 2, 1 + edge * 3);
            }
        });
    }
}

const stone = sprite([
    '....ddd....','..ddllmd...','.dlllmmbd..','.dmmmmmbd..',
    'dmmmbbbbbd.','dbbbbbbbbd.','.dddddddd..'
], {d:'#416050', l:'#e3dcb0', m:'#b6bb9e', b:'#808e83'});

const mushroom = sprite([
    '...ddd...', '..drwrd..', '.drwrrrd.', 'drwrrwrbd', 'drrwrbbbd',
    '.dbbbbbd.', '..dwwad..', '..dwwad..', '...ddd...'
], {d:'#633b32',r:'#f45b30', b:'#b93125',w:'#fff5ca',a:'#e4bb7b'});

function flower(ctx, x, y, petal) {
    ctx.fillStyle = '#3a9244';
    ctx.fillRect(x, y + 1, 1, 4);
    ctx.fillRect(x - 2, y + 2, 2, 1);
    ctx.fillRect(x + 1, y + 3, 2, 1);
    ctx.fillStyle = '#cc8d38';
    ctx.fillRect(x - 2, y, 5, 2);
    ctx.fillStyle = petal;
    ctx.fillRect(x - 1, y - 2, 2, 5);
    ctx.fillRect(x - 2, y - 1, 5, 2);
    ctx.fillStyle = '#ffb32e';
    ctx.fillRect(x - 1, y - 1, 2, 2);
}

// 像素圆，画草丛、树荫和着火后的焦土。
export function oval(ctx, x, y, rx, ry, color) {
    ctx.fillStyle = color;
    for (let dy = -ry; dy <= ry; dy++) {
        const dx = Math.round(rx * Math.sqrt(1 - (dy / (ry + 0.25)) ** 2));
        ctx.fillRect(x - dx, y + dy, 2 * dx + 1, 1);
    }
}

function bush(ctx, x, y, size, rand) {
    const r = Math.round(size / 2);
    oval(ctx, x + 2, y + 6, size + 2, size - 1, '#174b384a');
    oval(ctx, x, y + 3, size + 1, size - 1, '#184736');
    const clumps = [[x, y - r]];
    for (let i = 0; i < 8; i++) {
        clumps.push([x + Math.round(Math.cos(i * Math.PI / 4) * r),
                     y + Math.round(Math.sin(i * Math.PI / 4) * r)]);
    }
    for (const [a, b] of clumps) oval(ctx, a, b + 1, r + 1, r + 1, '#184736');
    clumps.sort((a, b) => b[1] - a[1]);
    for (const [a, b] of clumps) {
        const light = b < y;
        oval(ctx, a, b + 1, r, r, '#206441');
        oval(ctx, a, b - 1, r, r - 1, light ? '#378f43' : '#287942');
        oval(ctx, a - 1, b - 2, r - 1, r - 2, light ? '#5ab045' : '#449945');
        for (let i = 0; i < r; i++) {
            const px = a + rand(2 * r - 3) - r + 1, py = b + rand(r) - r;
            ctx.fillStyle = light ? '#95d64b' : '#74bf43';
            ctx.fillRect(px, py, 2, 1);
            ctx.fillRect(px + 1, py - 1, 2, 1);
        }
        if (!rand(6)) {
            ctx.fillStyle = '#792c31';
            ctx.fillRect(a, b, 3, 3);
            ctx.fillStyle = '#ff653c';
            ctx.fillRect(a, b - 1, 3, 3);
            ctx.fillStyle = '#ffd798';
            ctx.fillRect(a, b - 1, 1, 1);
        }
    }
    // 不规则的叶簇打散树冠轮廓。
    for (let i = 0; i < size; i++) {
        const angle = rand(64) / 10, radius = rand(size);
        const u = x + Math.round(Math.cos(angle) * radius);
        const v = y + Math.round(Math.sin(angle) * radius);
        ctx.fillStyle = v < y ? '#398442' : '#1b5d3e';
        ctx.fillRect(u - 2, v, 5, 2);
        ctx.fillRect(u, v + 2, 2, 1);
        ctx.fillStyle = v < y ? '#9cd648' : '#58a345';
        ctx.fillRect(u - 2, v - 1, 2, 2);
        ctx.fillRect(u + 1, v - 2, 2, 2);
    }
}

// 草地、花草和灌木只在窗口尺寸变化时重画。
export function landscape(width, height) {
    const ctx = surface(width, height);
    let seed = 861;
    const rand = max => {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        return Math.floor(seed / 4294967296 * max);
    };
    const petals = ['#fffce1', '#fffce1', '#ffdb50', '#dfb6ff'];
    for (let y = 0; y < height; y += TILE) {
        for (let x = 0; x < width; x += TILE) {
            const sun = Math.sin(x / 45 + y / 70) + Math.cos(y / 35 - x / 110);
            const light = 56 + sun * 2 + rand(5) - 2;
            ctx.fillStyle = 'hsl(' + (94 - sun * 3 + rand(4)) + ',55%,' + light + '%)';
            ctx.fillRect(x, y, TILE, TILE);
            ctx.fillStyle = '#2b812725';
            ctx.fillRect(x, y, TILE, 1);
            ctx.fillRect(x, y + 1, 1, TILE - 1);
            ctx.fillStyle = '#eaff8b40';
            ctx.fillRect(x + 1, y + 1, TILE - 1, 1);
            ctx.fillRect(x + 1, y + 2, 1, TILE - 2);
            for (let k = 0; k < 19; k++) {
                ctx.fillStyle = k % 2 ? '#e6fc8140' : '#50963447';
                ctx.fillRect(x + rand(TILE), y + rand(TILE), 1 + rand(3), 1);
            }
            const tufts = 1 + rand(3);
            for (let i = 0; i < tufts; i++) {
                const u = x + rand(20) + 2, v = y + rand(21) + 3;
                ctx.fillStyle = rand(3) ? '#42944288' : '#5895307a';
                ctx.fillRect(u, v - 1, 1, 2);
                ctx.fillRect(u - 1, v - 2, 1, 2);
                ctx.fillRect(u + 2, v - 1, 1, 2);
                ctx.fillRect(u + 3, v - 2, 1, 1);
                ctx.fillStyle = '#daef6caa';
                ctx.fillRect(u + 1, v - 3, 1, 3);
                ctx.fillRect(u + 2, v - 4, 1, 1);
            }
        }
    }

    // 小花成簇出现，大小和位置不与格子边缘对齐。
    for (let i = 0; i < width * height / 5100; i++) {
        const x = rand(width), y = rand(height), color = petals[rand(petals.length)];
        flower(ctx, x, y, color);
        if (rand(3)) flower(ctx, x + 5 + rand(5), y - 2 - rand(4), color);
        if (!rand(3)) flower(ctx, x - 4 - rand(3), y - 4, color);
    }
    for (let i = 0; i < width * height / 18100; i++) {
        const x = rand(width), y = rand(height);
        oval(ctx, x + 5, y + 6, 6, 2, '#35543142');
        ctx.drawImage(stone, x, y);
        ctx.drawImage(stone, x + 10, y + 5, 6, 4);
    }
    for (const right of [false, true]) {
        for (const bottom of [false, true]) {
            const px = x => right ? width - x : x;
            const py = y => bottom ? height - y : y;
            const reach = Math.min(125, Math.round(width / 4));
            for (let d = reach; d > 0; d -= 16) {
                bush(ctx, px(d), py(rand(10) - 13), 11 + rand(10), rand);
            }
            for (let d = Math.min(95, Math.round(height / 3)); d > 0; d -= 17) {
                bush(ctx, px(rand(10) - 11), py(d), 13 + rand(11), rand);
            }
            bush(ctx, px(12), py(14), 23, rand);
            bush(ctx, px(36), py(4), 12, rand);
            bush(ctx, px(5), py(36), 13, rand);
            const mx = px(20), my = py(53 + rand(13));
            if (bottom || right) {
                ctx.drawImage(mushroom, mx - 6, my - 7);
                ctx.drawImage(mushroom, mx + 2, my - 2, 6, 6);
            } else {
                flower(ctx, mx, my, '#fffbe0');
                flower(ctx, mx + 6, my - 6, '#ffbc45');
            }
        }
    }
    return ctx.canvas;
}
