"""网页面板的 JavaScript（与 ``webui.py`` 的 CSS/HTML 配套）。

约定几条，后面看代码时不用再猜：

* ``S`` 是全局状态（当前实例、日志偏移、历史采样）。没有前端框架，所以
  所有重绘都是"改数据 → 调 render"。
* 轮询只跑在当前可见、且窗口在前台的页面上：``document.hidden`` 时整条
  定时器休息。一台 VPS 面板开着不管，不该白白每秒打一个请求。
* 控制台日志用**字节偏移增量拉取**（``?after=``），不是每次重读整个文件。
  整合包服务端的日志能到几十 MB，全量重读会让面板自己变成性能问题。
"""

JS = r"""
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const TOKEN = location.search.includes('token=')
  ? new URLSearchParams(location.search).get('token') : '';
const HDR = TOKEN ? { 'x-mcauto-token': TOKEN } : {};

const S = {
  // 一进来就当"在首页"：否则 loadInstances 会顺手选中第一台，把人直接扔进控制台
  name: null, list: [], info: null, tab: 'home',
  logOff: 0, logLines: [], stats: null, hist: { cpu: [], rss: [] },
  props: null, tasks: [], sys: null, timer: null, busy: false,
  host: null, policy: null, backups: [],
  pack: null, mods: null, tools: null,
  worlds: null, plugins: null, recommend: null, plugres: null,
  doctor: null,
  tunnel: null, tp: { pick: '', cfg: {} },
  lite: localStorage.getItem('mc-lite') === '1',
};

/* ------------------------------------------------------------ HTTP */
async function api(path, opt = {}) {
  const init = { headers: { ...HDR, ...(opt.body ? { 'content-type': 'application/json' } : {}) }, ...opt };
  if (init.body && typeof init.body !== 'string') init.body = JSON.stringify(init.body);
  const r = await fetch('/api' + path, init);
  const txt = await r.text();
  let data = null;
  try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = { detail: txt }; }
  if (!r.ok) throw new Error((data && (data.detail || data.error)) || ('HTTP ' + r.status));
  return data;
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = 0; el.style.transition = '.3s'; }, 3200);
  setTimeout(() => el.remove(), 3600);
}
const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// 单位约定：hbytes 收的是 MB；hbl 收的是字节。混用一次就会显示成
// "115179849.0 GB 可用"（真发生过），所以名字里带 b 的只管字节。
function hbytes(mb) {
  if (mb == null) return '—';
  const n = Number(mb);
  if (!isFinite(n) || n <= 0) return '0';
  if (n >= 1024) return (n / 1024).toFixed(1) + ' GB';
  if (n < 1) return Math.max(1, Math.round(n * 1024)) + ' KB';
  if (n < 10) return n.toFixed(1) + ' MB';
  return Math.round(n) + ' MB';
}
function hbl(bytes) {
  if (bytes == null) return '—';
  return hbytes(Number(bytes) / 1048576);
}
function hdur(s) {
  if (s == null) return '—';
  s = Math.floor(s);
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  if (d) return d + '天' + h + '小时';
  if (h) return h + '小时' + m + '分';
  if (m) return m + '分' + (s % 60) + '秒';
  return s + '秒';
}
function hcount(n) {
  if (n == null) return '—';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}
// "2026-11-30T04:29:28+08:00" → "2026-11-30 04:29"，原来的 ISO 串又长又难读
function hts(v) {
  if (!v) return '—';
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(String(v));
  return m ? m[1] + ' ' + m[2] : String(v);
}
// unix 秒 → 浏览器本地时区的 "MM-DD HH:MM"。后端给的是 UTC 秒，
// 直接用 toISOString() 再截字符串会显示成 UTC（差 8 小时），所以要过 Date。
function hdt(sec) {
  if (!sec) return '—';
  const d = new Date(Number(sec) * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/* ------------------------------------------------------------ 侧栏 */
async function loadInstances(silent) {
  try {
    const list = await api('/instances');
    S.list = list;
    renderInstances();
    // 首页是入口，不抢着陆点：停在首页时不自动选中第一台
    if (!S.name && list.length && S.tab !== 'home') select(list[0].name);
  } catch (e) { if (!silent) toast('读取服务器列表失败: ' + e.message, 'bad'); }
}

function renderInstances() {
  const box = $('#instlist');
  if (!S.list.length) {
    box.innerHTML = '<div class="empty">还没有服务器<br>点上面的按钮装一个</div>';
    return;
  }
  // 每台一个色调：颜色只用来区分"这是哪一台"，不代表状态（状态看圆点）
  box.innerHTML = S.list.map((i, idx) => `
    <div class="inst ${i.name === S.name ? 'active' : ''} ${i.running ? 'run' : ''}" style="--c:${INST_HUES[idx % INST_HUES.length]}" onclick="select(&quot;${esc(i.name)}&quot;)">
      <div class="row">
        <span class="dot ${i.running ? 'on' : ''}"></span>
        <span class="nm">${esc(i.name)}</span>
        <span class="ab">${esc((i.name || '?').slice(0, 1).toUpperCase())}</span>
      </div>
      <div class="sub">${esc(i.loaders || '')} · ${esc(i.minecraft || '')} · ${esc(i.memory || '')}</div>
    </div>`).join('');
}

const INST_HUES = ['#8b5cf6', '#22d3ee', '#f472b6', '#34d399', '#fbbf24', '#60a5fa', '#fb923c', '#a3e635'];

async function loadSystem() {
  try {
    S.sys = await api('/system');
    const s = S.sys;
    const cpu = s.cpu_percent;
    const memPct = s.mem_total_mb ? (s.mem_used_mb / s.mem_total_mb) * 100 : null;
    const disk = s.disk;
    const diskPct = disk && disk.total ? (disk.used / disk.total) * 100 : null;
    // 三个环：颜色按"危不危险"变，不是按数值渐变——一眼要能看出哪项红了
    const ring = (pct, label, tip, color) => `
      <div class="cell" title="${esc(tip)}">
        <div class="ring" style="--p:${pct == null ? 0 : Math.max(0, Math.min(100, pct)).toFixed(1)};--c:${color}">
          <b>${pct == null ? '—' : Math.round(pct) + '%'}</b>
        </div>
        <span>${label}</span>
      </div>`;
    const tone = (v) => v == null ? 'var(--dim2)' : v > 88 ? 'var(--bad)' : v > 70 ? 'var(--warn)' : 'var(--acc)';
    $('#sysrings').innerHTML =
      ring(cpu, 'CPU', `整机 ${s.cpu_count} 线程`, tone(cpu)) +
      ring(memPct, '内存', `${hbytes(s.mem_used_mb)} / ${hbytes(s.mem_total_mb)}`, tone(memPct)) +
      ring(diskPct, '磁盘', disk ? `${hbl(disk.free)} 可用 / ${hbl(disk.total)}` : '读不到', tone(diskPct));
    $('#syshost').innerHTML = `<span>${esc(s.host || '')}</span>` +
      (disk ? `<b>${hbl(disk.free)} 可用</b>` : '');
  } catch (e) { /* 面板还能用，静默 */ }
}

/* ------------------------------------------------------------ 选中实例 */
async function select(name) {
  // 从首页点同一台服务器时，S.info 已经有了，但那不等于"已经在看它"——该进控制台
  if (S.name === name && S.info) {
    if (S.tab !== 'console') { S.tab = 'console'; renderTop(); render(); resetTimer(); }
    return;
  }
  S.name = name; S.logOff = 0; S.logLines = []; S.hist = { cpu: [], rss: [] };
  history.replaceState(null, '', '#' + encodeURIComponent(name));
  renderInstances();
  S.tab = 'console';
  await reloadInfo();
  renderTop();
  render();
  resetTimer();
}

async function reloadInfo() {
  if (!S.name) return;
  try {
    S.info = await api('/instances/' + encodeURIComponent(S.name));
  } catch (e) {
    toast('实例 ' + S.name + ' 读取失败: ' + e.message, 'bad');
    S.name = null; S.info = null; render(); return;
  }
  renderTop();
}

const TAB_DEFS = [['home', '首页'], ['console', '控制台'], ['pack', '整合包'], ['worlds', '地图'],
                  ['players', '玩家'], ['plugins', '插件'], ['tunnel', '公网'], ['doctor', '体检'],
                  ['tools', '工具'], ['host', '托管'], ['settings', '设置'], ['discover', '发现'],
                  ['tasks', '任务'], ['info', '信息']];

function paintTabs() {
  $('#tabs').innerHTML = TAB_DEFS.map(([k, t]) =>
    `<button class="tab ${S.tab === k ? 'active' : ''}" onclick="switchTab('${k}')">${t}</button>`).join('');
  // 顶栏页签只在窄屏显示；宽屏用右侧悬浮栏，两份一起画省得漏掉一处调用
  paintRail();
}

/* ------------------------------------------------ 右侧刻度栏（SAO 式）
   每个选项自带一个色调，选中就放大 + 发光；左边那条刻度线由 CSS 画，
   发光滑块的位置按选中项的 offsetTop 算，所以换页签时它会滑过去。 */
const RAIL_DEFS = [
  ['home', '⌂', '首页', '#a78bfa'],
  ['console', '▤', '控制台', '#22d3ee'],
  ['pack', '❖', '整合包', '#f472b6'],
  ['worlds', '◎', '地图', '#34d399'],
  ['players', '☺', '玩家', '#fbbf24'],
  ['plugins', '✚', '插件', '#fb923c'],
  ['tunnel', '☁', '公网', '#7dd3fc'],
  ['doctor', '✚', '体检', '#4ade80'],
  ['tools', '◈', '工具', '#60a5fa'],
  ['host', '⏱', '托管', '#a3e635'],
  ['settings', '⚙', '设置', '#c084fc'],
  ['discover', '⌕', '发现', '#38bdf8'],
  ['tasks', '≡', '任务', '#fb7185'],
  ['info', '◎', '信息', '#94a3b8'],
];

function paintRail() {
  const el = $('#rail');
  if (!el) return;
  const items = RAIL_DEFS.map(([k, ic, lb, c]) =>
    `<button class="r ${S.tab === k ? 'on' : ''}" style="--c:${c}" title="${lb}" onclick="switchTab('${k}')">
       <span class="ic">${ic}</span><span class="lb">${lb}</span>
     </button>`).join('');
  // 分隔线下面放全局开关：主题（整站换肤）——它不属于任何一台服务器
  el.innerHTML = '<div class="rk" id="railrk"></div>' + items +
    '<div class="sep"></div>' +
    `<button class="r" style="--c:var(--acc2)" title="切换总体配色" onclick="openTheme()">
       <span class="ic">◑</span><span class="lb">配色</span>
     </button>`;
  requestAnimationFrame(moveRailKey);
}

function moveRailKey() {
  const el = $('#rail');
  const rk = $('#railrk');
  if (!el || !rk) return;
  const on = el.querySelector('.r.on');
  if (!on) { rk.style.opacity = '0'; return; }
  const c = on.style.getPropertyValue('--c') || '#8b5cf6';
  rk.style.opacity = '1';
  rk.style.top = (on.offsetTop + on.offsetHeight / 2 - 5) + 'px';
  rk.style.background = c;
  rk.style.color = c;
}

/* 左侧服务器列表收起/展开：状态记在 localStorage，刷新后保持 */
function toggleSide(force) {
  const app = $('#app');
  if (!app) return;
  const slim = force === undefined ? !app.classList.contains('slim') : !!force;
  app.classList.toggle('slim', slim);
  try { localStorage.setItem('mc-side', slim ? 'slim' : 'full'); } catch (e) { /* 隐私模式忽略 */ }
  const b = $('#collapseBtn');
  if (b) { b.textContent = slim ? '⟩' : '⟨'; b.title = slim ? '展开服务器列表' : '收起服务器列表'; }
  requestAnimationFrame(moveRailKey);
}

function initSide() {
  let saved = 'full';
  try { saved = localStorage.getItem('mc-side') || 'full'; } catch (e) { /* 隐私模式忽略 */ }
  // ?side=slim|full 强制指定一次（截图与演示用，正常打开走 localStorage）
  const forced = new URLSearchParams(location.search).get('side');
  toggleSide(forced ? forced === 'slim' : saved === 'slim');
  window.addEventListener('resize', () => requestAnimationFrame(moveRailKey), { passive: true });
}

function renderTop() {
  const i = S.info;
  // 首页（或还没选服务器）：顶栏换成总览口径，页签照样都在——首页本身就是导航
  if (!i || S.tab === 'home') {
    const list = S.list || [];
    const on = list.filter((x) => x.running).length;
    const sys = S.sys || {};
    $('#ttl').textContent = '总览';
    $('#tmeta').innerHTML = [
      `<span class="pill ${on ? 'on' : 'off'}">${on} 台在运行</span>`,
      `<span>共 ${list.length} 台服务器</span>`,
      sys.mem_total_mb ? `<span>· 内存 ${hbytes(sys.mem_used_mb)} / ${hbytes(sys.mem_total_mb)}</span>` : '',
      sys.host ? `<span>· <span class="mono">${esc(sys.host)}</span></span>` : '',
    ].join('');
    $('#tacts').innerHTML = `${densitySeg()}<button class="btn primary" onclick="openInstaller()">＋ 新建服务器</button>`;
    paintTabs();
    return;
  }
  const running = !!i.running;
  $('#ttl').textContent = i.name;
  $('#tmeta').innerHTML = [
    `<span class="pill ${running ? 'on' : 'off'}">${running ? '运行中' : '已停止'}</span>`,
    `<span>${esc(i.pack || i.loaders || '')}</span>`,
    `<span>· MC ${esc(i.minecraft)}</span>`,
    `<span>· ${esc(i.loaders || '')}</span>`,
    `<span>· ${esc(i.memory)}</span>`,
    running && i.pid ? `<span>· PID <span class="mono">${i.pid}</span></span>` : '',
  ].join('');
  $('#tacts').innerHTML = `
    ${densitySeg()}
    ${running
      ? `<button class="btn bad" onclick="act('stop')">停止</button>
         <button class="btn" onclick="act('restart')">重启</button>`
      : `<button class="btn primary" onclick="act('start')">启动</button>`}
    <button class="btn ghost sm" title="更多" onclick="openDanger()">⋯</button>`;
  paintTabs();
}

/* 详细 / 简略：一条设置贯穿全站，存在 localStorage 里，下次打开还生效 */
function densitySeg() {
  return `<div class="seg" id="dseg" title="简略模式会藏掉走势图和说明，一屏能看更多">
    <button class="${S.lite ? '' : 'on'}" onclick="setLite(0)">详细</button>
    <button class="${S.lite ? 'on' : ''}" onclick="setLite(1)">简略</button>
  </div>`;
}

function setLite(on) {
  S.lite = !!on;
  localStorage.setItem('mc-lite', S.lite ? '1' : '0');
  document.body.classList.toggle('lite', S.lite);
  const el = document.getElementById('dseg');
  if (el) el.outerHTML = densitySeg();
  render();
}

/* 滚动进入动画：卡片依次淡入，像官网那样"往下拉有反应" */
let _IO = null;
let _revealTimer = null;
function revealAll() {
  const pending = $$('.reveal:not(.in)');
  // 已经在视口里的直接显示：IntersectionObserver 的回调是异步的，
  // 只靠它会在首屏出现"卡片空着"的一瞬间（截图和慢机器上尤其明显）。
  const vh = window.innerHeight || 900;
  pending.forEach((el, i) => {
    const r = el.getBoundingClientRect();
    if (r.top < vh && r.bottom > 0) { el.style.transitionDelay = Math.min(i * 28, 260) + 'ms'; el.classList.add('in'); }
  });
  if (!('IntersectionObserver' in window)) { pending.forEach((el) => el.classList.add('in')); return; }
  if (!_IO) {
    _IO = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) { e.target.classList.add('in'); _IO.unobserve(e.target); }
      });
    }, { rootMargin: '0px 0px -30px 0px', threshold: 0.02 });
  }
  $$('.reveal:not(.in)').forEach((el, i) => {
    el.style.transitionDelay = Math.min(i * 28, 260) + 'ms';
    _IO.observe(el);
  });
  // 兜底：万一观察器没回调（容器高度为 0、页面被整体替换等），1.2 秒后一律显示
  if (_revealTimer) clearTimeout(_revealTimer);
  _revealTimer = setTimeout(() => { $$('.reveal:not(.in)').forEach((el) => el.classList.add('in')); }, 1200);
}

/* 整合包大横幅随滚动轻微收缩（纯 CSS 过渡，JS 只切 class） */
function onScroll() {
  const hero = document.getElementById('packhero');
  if (hero) hero.classList.toggle('shrunk', window.scrollY > 40);
}

/* 页面渲染的门卫：接口是异步的，数据回来时用户很可能已经点走了。
   少了这一句，上一个页签的响应会把它自己的内容糊回 #body —— 表现就是
   "点一下新页签，闪一下又回到上一页"。 */
function onTab(tab) { return S.tab === tab; }

function switchTab(k) {
  // 点的是当前页签：只回到顶部，不重绘（重绘会重新触发淡入，看着像闪了一下）
  const box0 = document.getElementById('body');
  if (k === S.tab && box0 && box0.dataset.tab === k) {
    box0.scrollTop = 0;
    return;
  }
  S.tab = k;
  // 还没选过服务器就点了具体页签：自动进第一台，别让用户对着"未选择服务器"发呆
  if (k !== 'home' && !S.info && (S.list || []).length) { enterServer(S.list[0].name); return; }
  // 页签也进地址栏（#实例/页签）：刷新不跳回控制台，也能直接把链接发给别人
  if (k === 'home') history.replaceState(null, '', '#home');
  else if (S.name) history.replaceState(null, '', '#' + encodeURIComponent(S.name) + '/' + k);
  const box = document.getElementById('body');
  if (box) box.scrollTop = 0;
  renderTop();
  render();
  if (k === 'home') { loadSystem(); }
  if (k === 'settings' && !S.props) loadProps();
  if (k === 'host') loadHost();
  if (k === 'pack') { loadPack(); loadMods(); }
  if (k === 'worlds') loadWorlds();
  if (k === 'plugins') { loadPlugins(); loadRecommend(); loadPluginMarket(); }
  if (k === 'tunnel') loadTunnel();
  if (k === 'doctor') loadDoctor();
  if (k === 'tools') loadTools();
  if (k === 'discover' && !$('#packlist')) renderDiscover();
  if (k === 'tasks') loadTasks();
}

async function act(what) {
  if (!S.info || S.busy) return;
  S.busy = true;
  try {
    if (what === 'start') {
      toast('正在启动（要等 Java 起来，整合包可能要 1 分钟）…');
      const r = await api('/instances/' + encodeURIComponent(S.name) + '/start', { method: 'POST' });
      toast('已启动，PID ' + (r.pid || '?'), 'ok');
      S.logOff = 0; S.logLines = [];
    } else if (what === 'stop' || what === 'restart') {
      toast(what === 'stop' ? '正在优雅关服…' : '正在重启…');
      await api('/instances/' + encodeURIComponent(S.name) + '/' + what, { method: 'POST' });
      toast(what === 'stop' ? '已停止' : '已重启', 'ok');
    }
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    S.busy = false;
    await reloadInfo();
    await loadInstances(true);
    render();
    resetTimer();
  }
}

/* ------------------------------------------------------------ 主渲染 */
function render() {
  const body = $('#body');
  // 记下"这一屏画的是哪个页签"，switchTab 用它判断是不是重复点击
  if (body) body.dataset.tab = S.tab;
  // 首页不依赖"选中哪台服务器"：它就是选服务器的入口
  if (S.tab === 'home') {
    renderHome();
    revealAll();
    applyParallax();
    return;
  }
  if (!S.info) {
    body.innerHTML = '<div class="empty" style="padding:60px 20px">左边选一个服务器，或点「新建服务器」装一个整合包。</div>';
    return;
  }
  if (S.tab === 'console') renderConsole();
  else if (S.tab === 'pack') renderPack();
  else if (S.tab === 'worlds') renderWorlds();
  else if (S.tab === 'players') renderPlayers();
  else if (S.tab === 'plugins') renderPlugins();
  else if (S.tab === 'tools') renderTools();
  else if (S.tab === 'host') renderHost();
  else if (S.tab === 'tunnel') renderTunnel();
  else if (S.tab === 'doctor') renderDoctor();
  else if (S.tab === 'settings') renderSettings();
  else if (S.tab === 'info') renderInfo();
  else if (S.tab === 'discover') renderDiscover();
  else if (S.tab === 'tasks') renderTasks();
  revealAll();
}

/* ------------------------------------------------------------ 控制台 */
function renderConsole() {
  const running = !!S.info.running;
  $('#body').innerHTML = `
    <div class="stats" id="statcards"></div>
    <div class="console">
      <div class="term" id="term"></div>
      <div class="cmdbar">
        <input id="cmd" placeholder="${running ? '输入命令，回车发送（走 RCON，例如 say hi / list / time set day）' : '服务器没运行，启动后才能发命令'}"
               ${running ? '' : 'disabled'}
               onkeydown="if(event.key==='Enter')sendCmd()">
        <button class="btn ${running ? 'primary' : ''}" onclick="sendCmd()" ${running ? '' : 'disabled'}>发送</button>
        <button class="btn ghost sm" onclick="S.logOff=0;S.logLines=[];renderConsole()" title="重新从头拉日志">⟳</button>
      </div>
    </div>`;
  drawStats();
  paintLog();
  pollLog(true);
}

function paintLog() {
  const term = $('#term');
  if (!term) return;
  if (!S.logLines.length) {
    term.innerHTML = `<span class="l sys">${S.info.running
      ? '正在等待服务器输出…（加载世界要几秒到几十秒，Done 出现就绪）'
      : '服务器没在运行。点右上角「启动」；启动后这里的实时输出会自动刷出来。'}</span>`;
    return;
  }
  term.innerHTML = S.logLines.map(l => {
    const cls = /ERROR|Exception|\bat .*\(/.test(l) ? 'err'
      : /WARN/.test(l) ? 'warn' : /=====|mcauto/.test(l) ? 'sys' : '';
    return `<span class="l ${cls}">${esc(l)}</span>`;
  }).join('');
  term.scrollTop = term.scrollHeight;
}

async function pollLog(force) {
  if (!S.name || S.tab !== 'console') return;
  if (document.hidden && !force) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/logs?after=' + S.logOff + '&limit=800');
    if (r.text) {
      const add = r.text.split('\n').filter(l => l.length);
      S.logLines = S.logLines.concat(add).slice(-1500);
      paintLog();
    } else if (!S.logLines.length) {
      paintLog();
    }
    // 服务端清空过日志（换版本重装）会让我们手里的偏移超过文件大小，归零重拉
    S.logOff = r.offset;
  } catch (e) { /* 下次心跳再来 */ }
}

async function sendCmd() {
  const el = $('#cmd');
  if (!el || !el.value.trim()) return;
  const text = el.value; el.value = '';
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/command', { method: 'POST', body: { text } });
    S.logLines.push('> ' + text);
    if (r.reply) S.logLines.push(r.reply);
    paintLog();
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 指标 */
async function pollStats() {
  if (!S.name || !S.info) return;
  if (S.tab !== 'console' && S.tab !== 'players' && S.tab !== 'tools') return;
  if (document.hidden) return;
  try {
    const s = await api('/instances/' + encodeURIComponent(S.name) + '/stats');
    S.stats = s;
    if (s.running) {
      pushHist('cpu', s.cpu_percent == null ? 0 : s.cpu_percent);
      pushHist('rss', s.rss_mb == null ? 0 : s.rss_mb);
    } else { S.hist = { cpu: [], rss: [] }; }
    drawStats();
    if (S.tab === 'players') paintPlayers();
    if (S.tab === 'tools') drawPerf();
    if (!!s.running !== !!S.info.running) { await reloadInfo(); await loadInstances(true); render(); }
  } catch (e) { /* ignore */ }
}

function pushHist(k, v) {
  const a = S.hist[k];
  a.push(v);
  if (a.length > 120) a.shift();
}

function drawStats() {
  const box = $('#statcards');
  if (!box) return;
  const s = S.stats || {};
  const running = !!S.info.running;
  const cpu = running && s.cpu_percent != null ? s.cpu_percent : null;
  const rss = running && s.rss_mb != null ? s.rss_mb : null;
  const total = (S.sys && S.sys.mem_total_mb) || null;
  const rssPct = rss != null && total ? (rss / total) * 100 : null;
  const tps = s.tps;
  const pl = s.players || {};
  const tone = (v) => v == null ? 'var(--dim2)' : v > 85 ? 'var(--bad)' : v > 60 ? 'var(--warn)' : 'var(--acc)';
  const cards = [
    { lab: 'CPU 占用', ring: cpu, color: tone(cpu),
      sub: (S.sys ? S.sys.cpu_count : '?') + ' 线程整机', chart: 'cpu',
      cls: cpu != null && cpu > 85 ? 'bad' : cpu != null && cpu > 60 ? 'warn' : '',
      tip: '整机占比（已除以 ' + (S.sys ? S.sys.cpu_count : 16) + ' 线程）' },
    { lab: '内存', ring: rssPct, color: tone(rssPct), chart: 'rss',
      sub: rss == null ? '—' : hbytes(rss) + (total ? ' / ' + hbytes(total) : ''),
      tip: total ? '占整机的 ' + Math.round(rssPct || 0) + '%' : '' },
    { lab: '线程', val: running && s.threads != null ? s.threads : '—', sub: 'JVM 线程数' },
    { lab: '运行时长', val: running ? hdur(s.uptime_s) : '—', sub: running ? '本次启动以来' : '未运行' },
    { lab: 'TPS', ring: tps == null ? null : Math.min(100, (tps / 20) * 100),
      color: tps != null && tps < 15 ? 'var(--warn)' : 'var(--ok)',
      cls: tps != null && tps < 15 ? 'warn' : '', sub: tps == null ? '需要 spark 插件' : Number(tps).toFixed(1) + ' / 20',
      tip: '20 是满分；低于 15 玩家能感觉到卡' },
    { lab: '在线玩家', ring: pl.max ? (pl.online / pl.max) * 100 : null, color: 'var(--acc2)',
      sub: (pl.online ?? 0) + ' 人 · 上限 ' + (pl.max ?? '?') },
  ];
  box.innerHTML = cards.map(c => `
    <div class="stat ${c.cls || ''}" title="${esc(c.tip || '')}">
      ${c.ring == null ? '' : `<div class="ring" style="--p:${Math.max(0, Math.min(100, c.ring)).toFixed(1)};--c:${c.color || 'var(--acc)'}"><b>${Math.round(c.ring)}<i>%</i></b></div>`}
      <div class="txt">
        <div class="lab">${c.lab}</div>
        ${c.val == null ? '' : `<div class="val">${c.val}</div>`}
        <div class="sub">${esc(c.sub || '')}</div>
      </div>
      ${c.chart ? `<canvas data-chart="${c.chart}" height="26"></canvas>` : ''}
    </div>`).join('');
  $$('canvas[data-chart]').forEach(c => drawSpark(c, S.hist[c.dataset.chart], c.dataset.chart));
}

function drawSpark(cv, data, kind) {
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth || 120, h = cv.clientHeight || 26;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  if (!data || data.length < 2) return;
  const max = Math.max(...data, kind === 'cpu' ? 100 : 1);
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, kind === 'cpu' ? 'rgba(124,92,255,.65)' : 'rgba(34,211,238,.6)');
  grad.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.beginPath();
  data.forEach((v, i) => {
    const x = (i / (data.length - 1)) * w;
    const y = h - (v / max) * (h - 3) - 1.5;
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  });
  ctx.strokeStyle = kind === 'cpu' ? '#7c5cff' : '#22d3ee';
  ctx.lineWidth = 1.4; ctx.stroke();
  ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
  ctx.fillStyle = grad; ctx.fill();
}

/* ------------------------------------------------------------ 玩家 */
function renderPlayers() {
  $('#body').innerHTML = `
    <div class="grid" style="grid-template-columns:1fr 1fr">
      <div class="card">
        <h3>在线玩家</h3>
        <div id="plist" class="empty">读取中…</div>
      </div>
      <div class="card">
        <h3>白名单 <span class="hint">走 RCON，服务器需在运行</span></h3>
        <div style="display:flex;gap:8px;margin-bottom:10px">
          <input id="wlname" placeholder="玩家名" style="flex:1;background:#0c1017;border:1px solid var(--line2);border-radius:9px;padding:8px 11px;outline:none">
          <button class="btn sm primary" onclick="whitelist('add')">加入</button>
          <button class="btn sm" onclick="whitelist('remove')">移除</button>
        </div>
        <div id="wlist" class="empty">读取中…</div>
      </div>
    </div>
    <div class="grid" style="grid-template-columns:1fr 1fr;margin-top:12px">
      <div class="card">
        <h3>管理员（OP） <span class="hint">读 ops.json，加/删走 RCON</span></h3>
        <div style="display:flex;gap:8px;margin-bottom:10px">
          <input id="opname" placeholder="玩家名" style="flex:1;background:#0c1017;border:1px solid var(--line2);border-radius:9px;padding:8px 11px;outline:none">
          <button class="btn sm primary" onclick="ops('add')">设为 OP</button>
          <button class="btn sm" onclick="ops('remove')">取消 OP</button>
        </div>
        <div id="oplist" class="empty">读取中…</div>
      </div>
      <div class="card">
        <h3>常用操作 <span class="hint">发到服务器控制台</span></h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn sm" onclick="rcon('save-all')">立即存档</button>
          <button class="btn sm" onclick="rcon('whitelist reload')">重载白名单</button>
          <button class="btn sm" onclick="rcon('weather clear')">关天气</button>
          <button class="btn sm" onclick="rcon('time set day')">设为白天</button>
          <button class="btn sm" onclick="rcon('difficulty peaceful')">和平模式</button>
          <button class="btn sm" onclick="rcon('list')">看在线</button>
        </div>
        <div class="tip" style="margin-top:10px;color:var(--dim2);font-size:12px">
          存档是异步的；关服前建议先点「立即存档」，避免丢进度。</div>
      </div>
    </div>`;
  pollStats();
  loadPlayers();
  loadWhitelist();
  loadOps();
}

async function loadOps() {
  const box = $('#oplist');
  if (!box) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/ops');
    const names = r.names || [];
    box.className = names.length ? '' : 'empty';
    box.innerHTML = names.length
      ? `<div class="mono" style="font-size:12px;line-height:1.9">${names.map(n => esc(n) + '　<span style="color:var(--dim2)">L' + (r.levels[n] ?? 4) + '</span>').join('<br>')}</div>`
      : '还没有管理员';
  } catch (e) {
    box.className = 'empty';
    box.innerHTML = esc(e.message);
  }
}

async function ops(op) {
  const el = $('#opname');
  const name = (el.value || '').trim();
  if (!name) return toast('先填玩家名', 'bad');
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/ops', { method: 'POST', body: { op, name } });
    toast(op === 'add' ? name + ' 已设为管理员' : name + ' 已取消管理员', 'ok');
    el.value = '';
    loadOps();
  } catch (e) { toast(e.message, 'bad'); }
}

async function loadPlayers() {
  const box = $('#plist');
  if (!box) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/players');
    paintPlayers(r);
  } catch (e) {
    box.className = 'empty';
    box.innerHTML = esc(e.message);
  }
}

function paintPlayers(r) {
  if (!onTab('players')) return;
  const box = $('#plist');
  if (!box) return;
  r = r || (S.stats && S.stats.players) || {};
  const names = r.names || [];
  if (!r.online && !names.length) {
    box.className = 'empty';
    box.innerHTML = S.info.running ? '当前没有玩家在线' : '服务器没运行';
    return;
  }
  box.className = '';
  box.innerHTML = `<div style="color:var(--dim2);font-size:12px;margin-bottom:8px">
      ${r.online ?? names.length} / ${r.max ?? '?'} 人在线</div>
    <table><thead><tr><th>玩家</th><th class="right">操作</th></tr></thead><tbody>
    ${names.map(n => `<tr><td>${esc(n)}</td>
      <td class="right"><button class="btn sm ghost" onclick="kick('${esc(n).replace(/'/g, '')}')">踢出</button>
      <button class="btn sm ghost" onclick="opPlayer('${esc(n).replace(/'/g, '')}')">OP</button></td></tr>`).join('')}
    </tbody></table>`;
}

async function kick(n) { await rcon('kick ' + n); toast('已踢出 ' + n, 'ok'); }
async function opPlayer(n) { await rcon('op ' + n); toast(n + ' 已设为管理员', 'ok'); }
async function rcon(text) {
  return api('/instances/' + encodeURIComponent(S.name) + '/command', { method: 'POST', body: { text } });
}

async function loadWhitelist() {
  const box = $('#wlist');
  if (!box) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/whitelist');
    box.className = r.names.length ? '' : 'empty';
    box.innerHTML = r.names.length
      ? `<div class="mono" style="font-size:12px;line-height:1.9">${r.names.map(esc).join('<br>')}</div>`
      : (r.note || '白名单是空的');
  } catch (e) { box.className = 'empty'; box.innerHTML = esc(e.message); }
}

async function whitelist(op) {
  const el = $('#wlname');
  const name = el && el.value.trim();
  if (!name) return toast('先填玩家名', 'bad');
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/whitelist',
      { method: 'POST', body: { op, name } });
    el.value = '';
    toast((op === 'add' ? '已加入 ' : '已移除 ') + name, 'ok');
    setTimeout(loadWhitelist, 600);
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 设置 */
const PSCHEMA = [
  ['基础', [
    ['motd', '服务器标语', 'text', '玩家在列表里看到的描述'],
    ['server-port', '端口', 'number', '对外端口，改完要重启'],
    ['max-players', '最大玩家数', 'number'],
    ['online-mode', '正版验证', 'bool', '关掉才能让离线客户端进来（有被冒名的风险）'],
    ['white-list', '启用白名单', 'bool', '配合下面的 enforce-whitelist'],
    ['enforce-whitelist', '强制白名单', 'bool'],
    ['gamemode', '默认模式', 'enum:survival,creative,adventure,spectator'],
    ['difficulty', '难度', 'enum:peaceful,easy,normal,hard'],
    ['hardcore', '极限模式', 'bool', '死亡即旁观'],
    ['pvp', '允许 PVP', 'bool'],
    ['allow-flight', '允许飞行', 'bool', '装了飞行类 mod 才需要开'],
    ['player-idle-timeout', '挂机踢出(分钟)', 'number', '0 = 不踢'],
    ['spawn-protection', '出生点保护(格)', 'number'],
    ['level-name', '世界目录名', 'text'],
    ['level-seed', '世界种子', 'text', '只对新世界生效'],
    ['level-type', '世界类型', 'text', '整合包常改，例如 minecraft:normal'],
  ]],
  ['性能', [
    ['view-distance', '视距(区块)', 'number', '最影响 CPU 和带宽的一项'],
    ['simulation-distance', '模拟距离(区块)', 'number', '红石/刷怪的范围'],
    ['max-tick-time', '卡死判定(ms)', 'number', '-1 = 永不判定为卡死（整合包常用）'],
    ['sync-chunk-writes', '同步写区块', 'bool', '关掉能减轻磁盘压力'],
    ['network-compression-threshold', '压缩阈值', 'number', '-1 关闭，256 常用'],
    ['entity-broadcast-range-percentage', '实体广播范围%', 'number', '调低省带宽'],
    ['max-entity-collisions', '实体碰撞上限', 'number'],
    ['use-native-transport', '原生传输', 'bool', 'Linux 上开，Windows 上开也行'],
    ['prevent-proxy-connections', '阻止代理连接', 'bool'],
    ['rate-limit', '包限速(次/秒)', 'number', '0 = 不限'],
  ]],
  ['世界', [
    ['allow-nether', '允许下界', 'bool'],
    ['generate-structures', '生成结构', 'bool'],
    ['max-world-size', '世界边界半径', 'number'],
    ['spawn-monsters', '生成怪物', 'bool'],
    ['spawn-animals', '生成动物', 'bool'],
    ['spawn-npcs', '生成 NPC', 'bool'],
    ['pause-when-empty-seconds', '空服暂停(秒)', 'number', '0 = 不暂停，省 CPU 有用'],
  ]],
  ['远程管理', [
    ['enable-rcon', '启用 RCON', 'bool', '面板发命令、优雅关服都靠它'],
    ['rcon.port', 'RCON 端口', 'number'],
    ['rcon.password', 'RCON 密码', 'text'],
    ['enable-query', '启用 Query', 'bool'],
    ['query.port', 'Query 端口', 'number'],
  ]],
  ['资源包 / 其它', [
    ['resource-pack', '资源包 URL', 'text'],
    ['resource-pack-sha1', '资源包 SHA1', 'text'],
    ['require-resource-pack', '强制资源包', 'bool'],
    ['enable-command-block', '启用命令方块', 'bool'],
    ['op-permission-level', 'OP 权限等级', 'number', '1-4'],
    ['function-permission-level', '函数权限等级', 'number'],
    ['force-gamemode', '强制默认模式', 'bool'],
    ['hide-online-players', '隐藏在线列表', 'bool'],
    ['broadcast-console-to-ops', '广播面板命令给OP', 'bool'],
    ['log-ips', '记录玩家 IP', 'bool'],
  ]],
];

async function loadProps() {
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/properties');
    S.props = r.properties || {};
    if (S.tab === 'settings') renderSettings();
  } catch (e) { toast('读取配置失败: ' + e.message, 'bad'); }
}

function fieldHtml(key, label, spec, tip, value) {
  const id = 'p_' + key.replace(/[.\-]/g, '_');
  if (spec === 'bool') {
    const on = String(value).toLowerCase() === 'true';
    return `<div class="field"><label>${label}</label>
      <label class="switch"><input id="${id}" data-k="${key}" data-t="bool" type="checkbox" ${on ? 'checked' : ''}>
      <span style="color:var(--dim2);font-size:12px">${on ? '开' : '关'}</span></label>
      ${tip ? `<div class="tip">${tip}</div>` : ''}</div>`;
  }
  if (spec.startsWith('enum:')) {
    const opts = spec.slice(5).split(',');
    return `<div class="field"><label>${label}</label>
      <select id="${id}" data-k="${key}" data-t="str">
        ${opts.map(o => `<option value="${o}" ${String(value) === o ? 'selected' : ''}>${o}</option>`).join('')}
      </select>${tip ? `<div class="tip">${tip}</div>` : ''}</div>`;
  }
  const t = spec === 'number' ? 'number' : 'text';
  return `<div class="field"><label>${label}</label>
    <input id="${id}" data-k="${key}" data-t="${t === 'number' ? 'num' : 'str'}" type="${t}" value="${esc(value)}">
    ${tip ? `<div class="tip">${tip}</div>` : ''}</div>`;
}

function renderSettings() {
  if (!onTab('settings')) return;
  const i = S.info;
  if (!S.props) {
    $('#body').innerHTML = '<div class="empty">读取配置中…</div>';
    loadProps();
    return;
  }
  const p = S.props;
  const known = new Set();
  let html = `
    <div class="card" style="margin-bottom:14px">
      <h3>实例 <span class="hint">这些是 mcauto 自己记住的，改完下次启动生效</span></h3>
      <div class="form">
        <div class="field"><label>堆内存</label>
          <input id="cf_memory" type="text" value="${esc(i.memory)}">
          <div class="tip">-Xmx，4G/6G 这种写法。官方建议不超过物理内存的一半</div></div>
        <div class="field"><label>端口</label><input id="cf_port" type="number" value="${i.port}"></div>
        <div class="field wide"><label>额外的 JVM 参数</label>
          <textarea id="cf_jvm" rows="3" spellcheck="false"
                 placeholder="-XX:+UseZGC …（留空用默认 Aikar 参数）">${esc((i.launcher && i.launcher.jvm_flags || []).join(' '))}</textarea>
          <div class="tip">留空就用内置的 Aikar 全套 G1 参数（区块加载/GC 停顿已调过）</div></div>
        <div class="field wide"><label>性能预设 <span class="hint">点一下把内存、视距、模拟距离、JVM 参数一起填好，再点保存</span></label>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn sm" onclick="applyPreset('low')">低配（2 人 / 1 核 2G）</button>
            <button type="button" class="btn sm" onclick="applyPreset('mid')">均衡（10 人 / 4G）</button>
            <button type="button" class="btn sm" onclick="applyPreset('high')">高配（20 人 / 6G+）</button>
            <button type="button" class="btn sm ghost" onclick="applyPreset('aikar')">只重置 JVM 为 Aikar</button>
          </div>
          <div class="tip">视距越小越省 CPU 和带宽；玩家超过 10 人时模拟距离别超过 6</div></div>
      </div>
      <div style="margin-top:12px;display:flex;gap:8px">
        <button class="btn primary" onclick="saveInstanceConfig()">保存实例设置</button>
        <span style="color:var(--dim2);font-size:12px;align-self:center">Java: <span class="mono">${esc(i.java || '自动')}</span></span>
      </div>
    </div>
    <form id="pform" onsubmit="return saveProps(event)">`;

  for (const [group, fields] of PSCHEMA) {
    html += `<fieldset><legend>${group}</legend><div class="form">`;
    for (const [key, label, spec, tip] of fields) {
      known.add(key);
      html += fieldHtml(key, label, spec, tip, key in p ? p[key] : (spec === 'bool' ? 'false' : ''));
    }
    html += '</div></fieldset>';
  }

  const extra = Object.keys(p).filter(k => !known.has(k)).sort();
  if (extra.length) {
    html += `<fieldset><legend>其它键（原样保留）</legend><div class="form">`;
    for (const k of extra) html += fieldHtml(k, k, 'text', '', p[k]);
    html += '</div></fieldset>';
  }

  html += `</form>
    <div style="display:flex;gap:8px;margin-top:12px;align-items:center">
      <button class="btn primary" onclick="saveProps()">保存 server.properties</button>
      <span style="color:var(--dim2);font-size:12px">改完需要重启服务器才生效</span>
    </div>`;
  $('#body').innerHTML = html;
}

/* 性能预设：开服最常见的问题就是视距/内存/GC 参数不配套。
   这里只负责把表单填好（用户还能手改），保存仍然走各自的按钮。 */
const PRESETS = {
  low:    { mem: '2G', view: '6',  sim: '4', players: '4',  compress: '256' },
  mid:    { mem: '4G', view: '10', sim: '6', players: '10', compress: '256' },
  high:   { mem: '6G', view: '12', sim: '8', players: '20', compress: '128' },
};

function applyPreset(kind) {
  if (kind === 'aikar') {
    const el = $('#cf_jvm');
    if (el) { el.value = ''; toast('JVM 参数已清空，保存后使用内置 Aikar 参数', 'ok'); }
    return;
  }
  const p = PRESETS[kind];
  if (!p) return;
  const setV = (sel, v) => { const el = $(sel); if (el) el.value = v; };
  setV('#cf_memory', p.mem);
  setV('#pform [data-k="view-distance"]', p.view);
  setV('#pform [data-k="simulation-distance"]', p.sim);
  setV('#pform [data-k="max-players"]', p.players);
  setV('#pform [data-k="network-compression-threshold"]', p.compress);
  // 卡顿的一大来源是每次存盘都强制刷盘；性能优先就关掉（Paper 也这么建议）
  const cbOff = (sel) => { const el = $(sel); if (el && el.type === 'checkbox') el.checked = false; };
  cbOff('#pform [data-k="sync-chunk-writes"]');
  toast('已填入「' + ({ low: '低配', mid: '均衡', high: '高配' }[kind]) + '」预设，确认后再点两个保存', 'ok');
}

function collectProps() {  const out = {};
  $$('#pform [data-k]').forEach(el => {
    const k = el.dataset.k, t = el.dataset.t;
    if (t === 'bool') out[k] = el.checked ? 'true' : 'false';
    else out[k] = el.value;
  });
  return out;
}

async function saveProps(ev) {
  if (ev) ev.preventDefault();
  const updates = collectProps();
  const changed = {};
  for (const [k, v] of Object.entries(updates)) {
    if (String(S.props[k] ?? '') !== String(v)) changed[k] = v;
  }
  if (!Object.keys(changed).length) return toast('没有改动'), false;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/properties',
      { method: 'PUT', body: { updates: changed } });
    S.props = { ...S.props, ...changed };
    toast('已保存 ' + Object.keys(changed).length + ' 项，重启后生效', 'ok');
    if (S.info.running) toast('服务器在跑，改动要重启才生效', '');
  } catch (e) { toast(e.message, 'bad'); }
  return false;
}

async function saveInstanceConfig() {
  const body = {
    memory: $('#cf_memory').value.trim(),
    port: Number($('#cf_port').value),
    jvm_flags: $('#cf_jvm').value.trim(),
  };
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/config', { method: 'POST', body });
    toast('实例设置已保存', 'ok');
    await reloadInfo();
    renderSettings();
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 信息 */
async function loadJava() {
  try {
    const r = await api('/java');
    S.java = r;
    if (S.tab === 'info') renderInfo();
  } catch (e) { /* ignore */ }
}

function renderInfo() {
  const i = S.info;
  const cmd = (i.command || []).join(' ');
  $('#body').innerHTML = `
    <div class="grid" style="grid-template-columns:1fr 1fr">
      <div class="card">
        <h3>实例</h3>
        <div class="kv">
          <div class="k">名称</div><div class="v">${esc(i.name)}</div>
          <div class="k">整合包</div><div class="v">${esc(i.pack || '—')}</div>
          <div class="k">版本</div><div class="v">${esc(i.pack_version || '—')}</div>
          <div class="k">MC / 加载器</div><div class="v">${esc(i.minecraft)} / ${esc(i.loaders || '')}</div>
          <div class="k">Java</div><div class="v">${esc(i.java || '自动')}</div>
          <div class="k">内存 / 端口</div><div class="v">${esc(i.memory)} / ${i.port}</div>
          <div class="k">RCON</div><div class="v">127.0.0.1:${i.rcon_port}</div>
          <div class="k">目录</div><div class="v">${esc(i.path)}</div>
          <div class="k">创建 / 更新</div><div class="v">${esc(hts(i.created))} / ${esc(hts(i.updated))}</div>
        </div>
      </div>
      <div class="card">
        <h3>启动命令 <span class="hint">只读，改参数去「设置」</span></h3>
        <div class="mono" style="font-size:11.5px;line-height:1.7;word-break:break-all;max-height:320px;overflow:auto">${esc(cmd)}</div>
        <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn sm" onclick="openTail()">看最新日志</button>
          <button class="btn sm" onclick="copyText()">复制命令</button>
          <button class="btn sm" onclick="openVersion()">换服务端版本</button>
        </div>
      </div>
    </div>
    <div class="card" style="margin-top:12px">
      <h3>本机 Java <span class="hint">mcauto 会自动挑"正好"需要的那个主版本</span></h3>
      <div id="javalist" class="empty">读取中…</div>
    </div>`;
  loadJavaInto();
}

async function loadJavaInto() {
  const box = $('#javalist');
  if (!box) return;
  try {
    const r = await api('/java');
    box.className = '';
    box.innerHTML = `<table><thead><tr><th>路径</th><th>主版本</th></tr></thead><tbody>
      ${(r.javas || []).map(j => `<tr><td class="mono">${esc(j.path)}</td><td>${j.major ?? '?'}</td></tr>`).join('')
        || '<tr><td colspan="2" style="color:var(--dim2)">没找到 Java，装整合包时会自动下载</td></tr>'}
      </tbody></table>`;
  } catch (e) { box.className = 'empty'; box.innerHTML = esc(e.message); }
}

function copyText() {
  navigator.clipboard.writeText((S.info.command || []).join(' ')).then(
    () => toast('已复制', 'ok'), () => toast('复制失败', 'bad'));
}
/* 在弹窗里看最新日志：服务端日志能有几十 MB，绝不能让浏览器整个拖下来 */
async function openTail() {
  if (!S.name) return;
  openModal(`<h2>最新日志 <span class="hint">${esc(S.name)}</span></h2>
    <pre id="tailbox" class="mono" style="margin:0;max-height:60vh;overflow:auto;font-size:11.5px;line-height:1.65;white-space:pre-wrap;word-break:break-all">读取中…</pre>
    <div class="row"><button class="btn ghost" onclick="closeModal()">关闭</button></div>`);
  try {
    const r = await api(`/instances/${encodeURIComponent(S.name)}/logs?tail=300`);
    const box = $('#tailbox');
    if (box) box.textContent = (r.lines || []).join('\n') || '（还没有日志）';
  } catch (e) {
    const box = $('#tailbox');
    if (box) box.textContent = '读取失败: ' + e.message;
  }
}

/* ------------------------------------------------------------ 发现/安装 */
function renderDiscover() {
  $('#body').innerHTML = `
    <div class="card" style="margin-bottom:14px">
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end">
        <div class="field" style="flex:2;min-width:200px"><label>搜索</label>
          <input id="q" placeholder="整合包名 / 关键词，例如 optimize、cobblemon" onkeydown="if(event.key==='Enter')doSearch()"></div>
        <div class="field" style="width:130px"><label>加载器</label>
          <select id="q_loader"><option value="">不限</option><option value="fabric">Fabric</option>
            <option value="neoforge">NeoForge</option><option value="forge">Forge</option></select></div>
        <div class="field" style="width:130px"><label>MC 版本</label>
          <input id="q_mc" placeholder="1.21.1"></div>
        <button class="btn primary" onclick="doSearch()">搜索</button>
      </div>
      <div class="tip" style="margin-top:8px">只显示"服务端能装"的整合包（Modrinth 的 server_side 是 required/optional）</div>
    </div>
    <div id="packlist" class="packs"><div class="empty"><span class="spin"></span> 正在列出热门服务端整合包…</div></div>`;

  const q = $('#q');
  if (q) q.focus();
  // 打开就先把"能开服的热门包"列出来，省得面对一片空白
  doSearch();
}

async function doSearch() {
  const box = $('#packlist');
  box.innerHTML = '<div class="empty"><span class="spin"></span> 搜索中…</div>';
  const p = new URLSearchParams({ q: $('#q').value || '', limit: '24', server_only: '1' });
  const l = $('#q_loader').value; if (l) p.set('loader', l);
  const mc = $('#q_mc').value.trim(); if (mc) p.set('mc', mc);
  try {
    const r = await api('/search?' + p.toString());
    if (!r.packs.length) { box.innerHTML = '<div class="empty">没找到，换个关键词试试</div>'; return; }
    box.innerHTML = r.packs.map(k => `
      <div class="pack" onclick="openProject(&quot;${esc(k.slug)}&quot;)">
        ${k.icon_url ? `<img src="${esc(k.icon_url)}" loading="lazy" onerror="this.style.visibility='hidden'">`
                     : '<span class="pack-ph">MC</span>'}
        <div class="info">
          <div class="t">${esc(k.title)}</div>
          <div class="m"><span>↓ ${hcount(k.downloads)}</span>
            <span>${(k.loaders || []).join(' ') || '—'}</span>
            <span class="tag ${k.server_ok ? 'ok' : 'no'}">${k.server_ok ? '可开服' : '仅客户端'}</span></div>
          <div class="d">${esc(k.description || '')}</div>
        </div>
      </div>`).join('');
  } catch (e) { box.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; }
}

async function openProject(slug) {
  openModal('<h2>读取中…</h2><div class="sub">' + esc(slug) + '</div>');
  try {
    const r = await api('/projects/' + encodeURIComponent(slug));
    const vers = (r.versions || []).slice(0, 40);
    openModal(`
      <h2>${esc(r.title)}</h2>
      <div class="sub">${esc(r.description || '')}</div>
      <div class="form">
        <div class="field"><label>版本</label>
          <select id="iv">${vers.map(v => `<option value="${esc(v.id)}">${esc(v.version_number)} · ${esc((v.game_versions || []).slice(-1)[0] || '')} · ${esc(v.version_type || '')}</option>`).join('')}</select>
          <div class="tip">${r.server_ok ? '这个包服务端可用' : '⚠ Modrinth 标注仅客户端，装了也开不起来'}</div></div>
        <div class="field"><label>实例名</label><input id="iname" value="${esc(r.slug)}"></div>
        <div class="field"><label>堆内存</label><input id="imem" value="4G"></div>
        <div class="field"><label>端口</label><input id="iport" type="number" value="25565"></div>
      </div>
      <div class="foot">
        <button class="btn ghost" onclick="closeModal()">取消</button>
        <button class="btn primary" ${r.server_ok ? '' : 'disabled'} onclick="doInstall(&quot;${esc(r.slug)}&quot;)">安装</button>
      </div>`);
  } catch (e) { openModal('<h2>读取失败</h2><div class="sub">' + esc(e.message) + '</div><div class="foot"><button class="btn" onclick="closeModal()">关闭</button></div>'); }
}

async function doInstall(slug) {
  const body = {
    slug,
    version: $('#iv').value,
    name: $('#iname').value.trim() || slug,
    memory: $('#imem').value.trim(),
    port: Number($('#iport').value),
  };
  closeModal();
  toast('开始安装，进度看「任务」标签', 'ok');
  try {
    const r = await api('/install', { method: 'POST', body });
    S.tab = 'tasks'; renderTop(); render();
    pollTask(r.task_id);
  } catch (e) { toast(e.message, 'bad'); }
}

function openInstaller() {
  openModal(`
    <h2>新建服务器</h2>
    <div class="sub">两条路：装整合包（会自动装加载器和只属于服务端的 mod），或开一个纯净服务端。</div>
    <div class="form">
      <div class="field"><label>整合包 slug</label>
        <input id="inslug" placeholder="例如 cobblemon-fabric、vanilla-perfected">
        <div class="tip">不确定填什么就去「发现」里搜</div></div>
      <div class="field"><label>实例名</label><input id="inname" placeholder="默认用 slug"></div>
      <div class="field"><label>堆内存</label><input id="inmem" value="4G"></div>
      <div class="field"><label>端口</label><input id="inport" type="number" value="25565"></div>
    </div>
    <div class="foot" style="justify-content:space-between">
      <button class="btn ghost" onclick="openVanilla()">开纯净服务端 →</button>
      <span>
        <button class="btn ghost" onclick="closeModal()">取消</button>
        <button class="btn primary" onclick="quickInstall()">安装</button>
      </span>
    </div>`);
}

async function quickInstall() {
  const slug = $('#inslug').value.trim();
  if (!slug) return toast('填一个 slug', 'bad');
  const body = {
    slug, name: $('#inname').value.trim() || slug,
    memory: $('#inmem').value.trim(), port: Number($('#inport').value),
  };
  closeModal();
  toast('开始安装，进度看「任务」标签', 'ok');
  try {
    const r = await api('/install', { method: 'POST', body });
    S.tab = 'tasks'; renderTop(); render();
    pollTask(r.task_id);
  } catch (e) { toast(e.message, 'bad'); }
}

function openVanilla() {
  openModal(`
    <h2>纯净服务端</h2>
    <div class="sub">不装整合包。Paper 有插件生态和内置 TPS 命令，Purpur 是 Paper 的增强分支。</div>
    <div class="form">
      <div class="field"><label>类型</label>
        <select id="vk"><option value="paper">Paper（推荐）</option><option value="purpur">Purpur</option>
          <option value="vanilla">原版 Vanilla</option></select></div>
      <div class="field"><label>MC 版本</label><input id="vmc" value="1.21.1" placeholder="1.21.11 / 1.21.1"></div>
      <div class="field"><label>实例名</label><input id="vname" value="paper-server"></div>
      <div class="field"><label>堆内存</label><input id="vmem" value="2G"></div>
      <div class="field"><label>端口</label><input id="vport" type="number" value="25565"></div>
    </div>
    <div class="foot"><button class="btn ghost" onclick="closeModal()">取消</button>
      <button class="btn primary" onclick="doVanilla()">安装</button></div>`);
}

async function doVanilla() {
  const body = {
    kind: $('#vk').value, mc: $('#vmc').value.trim(), name: $('#vname').value.trim() || undefined,
    memory: $('#vmem').value.trim(), port: Number($('#vport').value),
  };
  closeModal();
  toast('开始安装，进度看「任务」标签', 'ok');
  try {
    const r = await api('/server', { method: 'POST', body });
    S.tab = 'tasks'; renderTop(); render();
    pollTask(r.task_id);
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 托管 */
/* 这一页回答三个问题：现在有没有人在替我看着服务器、规则设成什么样、备份在哪。
   策略表单是"改完点保存才生效"，跟设置页一样，不玩即时保存那套（误触代价太大）。 */
async function loadHost() {
  try {
    const [h, p] = await Promise.all([
      api('/host'),
      api('/instances/' + encodeURIComponent(S.name) + '/policy'),
    ]);
    S.host = h; S.policy = p;
    if (S.tab === 'host') renderHost();
  } catch (e) {
    if (S.tab === 'host') $('#body').innerHTML = `<div class="empty">读取托管状态失败：${esc(e.message)}</div>`;
  }
}

function renderHost() {
  if (!onTab('host')) return;
  const box = $('#body');
  if (!box) return;
  const h = S.host || { alive: false, instances: [], events: [] };
  const p = (S.policy && S.policy.policy) || {};
  const mine = (h.instances || []).find(x => x.name === S.name) || {};
  const on = k => (p[k] === true ? 'checked' : '');
  const num = (k, v) => `<input id="pl_${k}" type="number" value="${esc(v === undefined ? '' : v)}">`;

  let html = `
    <div class="grid" style="grid-template-columns:1fr 1.4fr;margin-bottom:14px">
      <div class="card">
        <h3>托管状态</h3>
        <div class="kv">
          <b>守护进程</b><span class="pill ${h.alive ? 'on' : 'off'}" style="justify-self:start">${h.alive ? '在跑' : '没跑'}</span>
          <b>已运行</b><span>${h.uptime_s ? hdur(h.uptime_s) : '—'}</span>
          <b>巡检间隔</b><span>${h.tick_s ? h.tick_s + ' 秒' : '—'}</span>
          <b>本机下次重启</b><span>${mine.next_restart ? hts(mine.next_restart) : '不重启'}</span>
          <b>本机下次备份</b><span>${mine.next_backup ? hts(mine.next_backup) : '不备份'}</span>
        </div>
        ${h.alive ? '' : `<div class="tip" style="margin-top:8px">没在跑：崩溃不会自动重启、定时备份也不会执行。
          面板正常启动时会自动带上守护进程；如果是 <span class="mono">--headless</span> 部署，用
          <span class="mono">mcauto host run</span> 或计划任务拉起来。</div>`}
        <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn sm" onclick="backupNow()">立即备份本机</button>
          <button class="btn sm ghost" onclick="loadHost()">刷新</button>
        </div>
      </div>
      <div class="card">
        <h3>备份 <span class="hint">存在实例目录下的 backups\，不进归档包</span></h3>
        <div id="bklist"><div class="empty">读取中…</div></div>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <h3>本机托管策略 <span class="hint">跟着实例走，换机器拷目录一起带走</span></h3>
      <div class="form">
        <div class="field"><label>开机/守护启动时自动启动</label>
          <label class="switch"><input id="pl_auto_start" type="checkbox" ${on('auto_start')}>
          <span style="color:var(--dim2);font-size:12px">开</span></label>
          <div class="tip">服务器重启后没人管也能自己起来</div></div>
        <div class="field"><label>崩溃后自动重启</label>
          <label class="switch"><input id="pl_auto_restart" type="checkbox" ${on('auto_restart')}>
          <span style="color:var(--dim2);font-size:12px">开</span></label>
          <div class="tip">只认非正常退出；你手动停的不会被拉起来</div></div>
        <div class="field"><label>重启等待（秒）</label>${num('restart_delay', p.restart_delay)}
          <div class="tip">进程退干净再起，避免世界锁冲突</div></div>
        <div class="field"><label>每小时最多重启</label>${num('restart_burst', p.restart_burst)}
          <div class="tip">防"起来就崩"的循环把 CPU 打满</div></div>
        <div class="field wide"><label>定时重启（24 小时制，逗号分隔）</label>
          <input id="pl_restart_at" type="text" value="${esc((p.restart_at || []).join(', '))}"
                 placeholder="04:00, 16:00">
          <div class="tip">重启前会倒计时公告；留空为不重启</div></div>
        <div class="field"><label>提前多久公告（秒）</label>${num('restart_announce', p.restart_announce)}</div>
        <div class="field"><label>内存超限自动重启（MB，0=关）</label>${num('mem_limit_mb', p.mem_limit_mb)}
          <div class="tip">整合包内存泄漏时兜底，建议留在关闭</div></div>
        <div class="field"><label>自动备份</label>
          <label class="switch"><input id="pl_backup" type="checkbox" ${on('backup')}>
          <span style="color:var(--dim2);font-size:12px">开</span></label></div>
        <div class="field"><label>每几小时备份一次</label>${num('backup_every_hours', p.backup_every_hours)}</div>
        <div class="field"><label>保留几份</label>${num('backup_keep', p.backup_keep)}
          <div class="tip">超出按时间删最旧的</div></div>
        <div class="field"><label>运行中也备份（热备）</label>
          <label class="switch"><input id="pl_backup_while_running" type="checkbox" ${on('backup_while_running')}>
          <span style="color:var(--dim2);font-size:12px">开</span></label>
          <div class="tip">会执行 save-off/save-all flush，备份完再 save-on</div></div>
        <div class="field wide"><label>定时命令</label>
          <textarea id="pl_crons" rows="3" spellcheck="false"
            placeholder="08:30 = say 早上好&#10;20:00 = weather clear">${esc((p.crons || []).map(c => c.at + ' = ' + c.cmd).join('\n'))}</textarea>
          <div class="tip">每行「时间 = 命令」，只支持每天一次</div></div>
      </div>
      <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <button class="btn primary" onclick="savePolicy()">保存策略</button>
        <button class="btn sm" onclick="presetPolicy('basic')">基础</button>
        <button class="btn sm" onclick="presetPolicy('standard')">标准</button>
        <button class="btn sm" onclick="presetPolicy('aggressive')">激进</button>
        <span style="color:var(--dim2);font-size:12px">保存后守护进程下一轮巡检就按新规则走</span>
      </div>
    </div>

    <div class="card">
      <h3>托管日志 <span class="hint">最近 80 条</span></h3>
      <div class="term" style="max-height:220px;padding:10px 12px;font-size:12px;overflow:auto">${
        (h.events || []).length
          ? h.events.map(e => `<div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.85">
              <span style="color:var(--dim2)">${esc(hts(e.at))}</span>
              <span style="color:var(--acc2)">${esc(e.name || '-')}</span>
              <span style="color:var(--dim2)">[${esc(e.kind)}]</span> ${esc(e.text)}</div>`).join('')
          : '<div class="empty">还没有事件。</div>'}</div>
    </div>`;
  box.innerHTML = html;
  loadBackups();
}

async function loadBackups() {
  const box = $('#bklist');
  if (!box) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/backups');
    S.backups = r.backups || [];
    if (!S.backups.length) {
      box.innerHTML = '<div class="empty">还没有备份。点「立即备份」或等自动备份。</div>';
      return;
    }
    box.innerHTML = `
      <div class="tip" style="margin-bottom:6px">共 ${r.count} 份，占 ${hbytes(r.bytes / 1048576)}</div>
      <table class="tbl"><thead><tr><th>时间</th><th>大小</th><th>说明</th><th></th></tr></thead><tbody>
      ${S.backups.map(b => `<tr>
        <td class="mono">${esc(hts(b.mtime) || b.name)}</td>
        <td>${hbytes(b.size / 1048576)}</td>
        <td>${esc(b.reason || '')}</td>
        <td style="text-align:right;white-space:nowrap">
          <button class="btn sm ghost" onclick="restoreBackup('${esc(b.name)}')">还原</button>
          <button class="btn sm ghost" onclick="deleteBackup('${esc(b.name)}')">删</button>
        </td></tr>`).join('')}
      </tbody></table>`;
  } catch (e) {
    box.innerHTML = `<div class="empty">读取失败：${esc(e.message)}</div>`;
  }
}

function policyForm() {
  const val = id => { const el = $(id); return el ? el.value : ''; };
  const chk = id => { const el = $(id); return !!(el && el.checked); };
  const crons = val('#pl_crons').split('\n').map(s => s.trim()).filter(Boolean).map(line => {
    const i = line.indexOf('=');
    return i < 0 ? null : { at: line.slice(0, i).trim(), cmd: line.slice(i + 1).trim() };
  }).filter(Boolean);
  return {
    auto_start: chk('#pl_auto_start'),
    auto_restart: chk('#pl_auto_restart'),
    restart_delay: Number(val('#pl_restart_delay') || 15),
    restart_burst: Number(val('#pl_restart_burst') || 3),
    restart_at: val('#pl_restart_at').split(/[,，]/).map(s => s.trim()).filter(Boolean),
    restart_announce: Number(val('#pl_restart_announce') || 0),
    mem_limit_mb: Number(val('#pl_mem_limit_mb') || 0),
    backup: chk('#pl_backup'),
    backup_every_hours: Number(val('#pl_backup_every_hours') || 0),
    backup_keep: Number(val('#pl_backup_keep') || 1),
    backup_while_running: chk('#pl_backup_while_running'),
    crons,
  };
}

async function savePolicy() {
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/policy',
      { method: 'PUT', body: { policy: policyForm() } });
    S.policy = r;
    toast('策略已保存', 'ok');
    renderHost();
  } catch (e) { toast('保存失败: ' + e.message, 'bad'); }
}

/* 三个预设只动"重启/备份"这几项，其余保持用户当前的选择 */
const POLICY_PRESETS = {
  basic:      { auto_start: true, auto_restart: true, backup: true, backup_every_hours: 12, backup_keep: 7,
                restart_at: [], restart_announce: 120 },
  standard:   { auto_start: true, auto_restart: true, backup: true, backup_every_hours: 6, backup_keep: 14,
                restart_at: ['04:00'], restart_announce: 300 },
  aggressive: { auto_start: true, auto_restart: true, backup: true, backup_every_hours: 3, backup_keep: 24,
                restart_at: ['04:00', '16:00'], restart_announce: 600, restart_burst: 5 },
};

function presetPolicy(kind) {
  const p = POLICY_PRESETS[kind] || {};
  const set = (id, v) => { const el = $(id); if (el) el.value = v; };
  const cb = (id, v) => { const el = $(id); if (el) el.checked = !!v; };
  ['auto_start', 'auto_restart', 'backup', 'backup_while_running'].forEach(k => {
    if (k in p) cb('#pl_' + k, p[k]);
  });
  ['backup_every_hours', 'backup_keep', 'restart_announce', 'restart_burst'].forEach(k => {
    if (k in p) set('#pl_' + k, p[k]);
  });
  if ('restart_at' in p) set('#pl_restart_at', (p.restart_at || []).join(', '));
  toast('已填入「' + ({ basic: '基础', standard: '标准', aggressive: '激进' }[kind]) + '」预设，确认后点保存', 'ok');
}

async function backupNow() {
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/backups', { method: 'POST' });
    toast('备份已开始，完成后会提示');
    pollTask(r.task_id);
  } catch (e) { toast('备份失败: ' + e.message, 'bad'); }
}

async function restoreBackup(file) {
  if (!confirm('把当前存档换成这份备份？\n\n' + file + '\n\n当前世界的改动会丢失（还原前会自动再备一份当保险）。')) return;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/backups/restore',
      { method: 'POST', body: { file } });
    toast('已还原：' + file, 'ok');
    loadBackups(); loadHost();
  } catch (e) { toast('还原失败: ' + e.message, 'bad'); }
}

async function deleteBackup(file) {
  if (!confirm('删除这份备份？\n\n' + file)) return;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/backups/' + encodeURIComponent(file),
      { method: 'DELETE' });
    toast('已删除', 'ok');
    loadBackups();
  } catch (e) { toast('删除失败: ' + e.message, 'bad'); }
}

/* ------------------------------------------------------------ 任务 */
/* ------------------------------------------------------------ 整合包 / 模组 */
async function loadPack(refresh) {
  if (!S.name) return;
  try {
    S.pack = await api('/instances/' + encodeURIComponent(S.name) + '/pack?refresh=' + (refresh ? 1 : 0));
  } catch (e) { S.pack = null; }
  renderPack(true);
}

async function loadMods(refresh) {
  if (!S.name) return;
  const box = $('#modsbox');
  if (box && !S.mods) box.innerHTML = '<div class="empty">正在读 mods/ 目录…第一次要给每个 jar 算哈希，180 MB 大约 3 秒</div>';
  try {
    S.mods = await api('/instances/' + encodeURIComponent(S.name) + '/mods?refresh=' + (refresh ? 1 : 0));
  } catch (e) {
    toast('模组列表读取失败: ' + e.message, 'bad');
    S.mods = null;
  }
  renderMods(true);
  renderPack(true);
}

function renderPack(keep) {
  if (!onTab('pack')) return;
  if ($('#packhero') && keep) { paintPack(); return; }
  $('#body').innerHTML = `
    <div id="packhero"></div>
    <div class="card" style="margin-top:12px">
      <h3>模组清单 <span class="hint" id="modhint"></span></h3>
      <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap">
        <input id="mq" placeholder="搜名字 / 简介 / 文件名" oninput="filterMods()"
               style="flex:1;min-width:180px;background:#0b0f16;border:1px solid var(--line2);border-radius:9px;padding:8px 11px;outline:none">
        <select id="mf" onchange="filterMods()"
                style="background:#0b0f16;border:1px solid var(--line2);border-radius:9px;padding:8px 10px;outline:none">
          <option value="all">全部</option><option value="on">只启用</option><option value="off">只禁用</option>
        </select>
        <button class="btn sm" onclick="loadMods(true)" title="重新算哈希并查询 Modrinth">刷新</button>
      </div>
      <div class="mods" id="modsbox"><div class="empty">读取中…</div></div>
    </div>`;
  paintPack();
  renderMods();
}

function paintPack() {
  const box = $('#packhero');
  if (!box) return;
  const p = S.pack;
  const mods = S.mods || {};
  if (!p) { box.innerHTML = '<div class="card"><h3>整合包</h3><div class="empty">读取中…</div></div>'; return; }
  const chips = [
    `<span class="tag acc">${esc((p.loader || '') + ' ' + (p.loader_version || ''))}</span>`,
    `<span class="tag">MC ${esc(p.minecraft || '')}</span>`,
    p.installed_version ? `<span class="tag">已装 ${esc(p.installed_version)}</span>` : '',
    p.update_available ? `<span class="tag gold">可更新到 ${esc(p.latest_version)}</span>` : '',
    p.online === false && p.slug ? '<span class="tag no">离线：只能看本地信息</span>' : '',
    ...(p.categories || []).slice(0, 4).map(c => `<span class="tag">${esc(c)}</span>`),
  ].filter(Boolean).join('');
  const icon = p.icon_url
    ? `<img class="icon" src="${esc(p.icon_url)}" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'icon-ph',textContent:'MC'}))">`
    : `<div class="icon-ph">MC</div>`;
  box.innerHTML = `
    <div class="hero">
      ${icon}
      <div class="h-main">
        <h2 class="h-title">${esc(p.name || S.name)}
          ${p.update_available ? '<span class="tag gold">有新版本</span>' : ''}</h2>
        <div class="chips">${chips}</div>
        <div class="h-desc">${esc(p.description || '（这个整合包没有简介，或者面板没连上 Modrinth）')}</div>
        <div class="h-acts">
          ${p.url ? `<a class="btn sm" href="${esc(p.url)}" target="_blank" rel="noopener">打开 Modrinth 主页 ↗</a>` : ''}
          <button class="btn sm" onclick="loadPack(true);loadMods(true)">刷新信息</button>
          ${p.update_available
            ? `<button class="btn sm primary" onclick="updatePack()">更新到 ${esc(p.latest_version)}</button>`
            : ''}
        </div>
        <div class="h-stats">
          <div>下载量<b>${hcount(p.downloads || 0)}</b></div>
          <div>关注<b>${hcount(p.follows || 0)}</b></div>
          <div>可用版本<b>${p.versions || '—'}</b></div>
          <div>模组<b>${mods.count == null ? '—' : mods.count}</b></div>
          <div>mods 体积<b>${mods.total_bytes == null ? '—' : hbytes(mods.total_bytes / 1048576)}</b></div>
          <div>目录<b class="mono" style="font-size:12px">${esc(S.info.path || '')}</b></div>
        </div>
      </div>
    </div>`;
}

function renderMods(keepScroll) {
  const box = $('#modsbox');
  if (!box) return;
  const m = S.mods;
  if (!m) { box.innerHTML = '<div class="empty">读取失败</div>'; return; }
  if (!m.count) {
    box.innerHTML = '<div class="empty">mods/ 目录是空的。整合包加载器可能把模组放在别处，或者这是纯净服务端。</div>';
    if ($('#modhint')) $('#modhint').textContent = '';
    return;
  }
  if ($('#modhint')) {
    $('#modhint').textContent = `${m.count} 个 · ${m.linked} 个有 Modrinth 主页 · ${hbytes(m.total_bytes / 1048576)}`;
  }
  box.innerHTML = m.mods.map(mod => {
    const p = mod.project || {};
    const icon = p.icon_url
      ? `<img src="${esc(p.icon_url)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">`
      : `<div class="icon-ph">${esc((mod.name || '?').slice(0, 2).toUpperCase())}</div>`;
    const desc = p.description || mod.description || '（无简介）';
    return `<div class="mod ${mod.enabled ? '' : 'off'}" data-k="${esc((mod.name + ' ' + mod.file + ' ' + desc).toLowerCase())}" data-on="${mod.enabled ? 1 : 0}">
      ${icon}
      <div class="m-main">
        <div class="m-top">
          <span class="m-nm" title="${esc(mod.file)}">${esc(p.title || mod.name)}</span>
          <span class="m-ver">${esc(mod.version || '')}</span>
        </div>
        <div class="m-desc">${esc(desc)}</div>
        <div class="m-foot">
          ${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">主页 ↗</a>` : '<span>无主页</span>'}
          <span>· ${hbytes(mod.size / 1048576)}</span>
          ${(mod.authors || []).length ? `<span>· ${esc(mod.authors.join(', '))}</span>` : ''}
          <span class="sp"></span>
          <button class="btn xs" onclick="toggleMod('${esc(mod.file)}')">${mod.enabled ? '停用' : '启用'}</button>
        </div>
      </div>
    </div>`;
  }).join('');
  filterMods();
  if (!keepScroll) box.scrollTop = 0;
}

function filterMods() {
  const box = $('#modsbox');
  if (!box) return;
  const q = ($('#mq') && $('#mq').value || '').trim().toLowerCase();
  const mode = ($('#mf') && $('#mf').value) || 'all';
  let shown = 0;
  $$('.mod', box).forEach(el => {
    const okQ = !q || el.dataset.k.includes(q);
    const okM = mode === 'all' || (mode === 'on' ? el.dataset.on === '1' : el.dataset.on === '0');
    const show = okQ && okM;
    el.classList.toggle('hidden', !show);
    if (show) shown++;
  });
  if ($('#modhint') && S.mods) {
    $('#modhint').textContent = `${shown} / ${S.mods.count} 个 · ${S.mods.linked} 个有 Modrinth 主页`;
  }
}

async function toggleMod(file) {
  if (!S.info || S.info.running) { toast('先停止服务器再改模组', 'bad'); return; }
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/mods/toggle', { method: 'POST', body: { file } });
    toast(r.enabled ? '已启用 ' + file : '已停用 ' + file, 'ok');
    await loadMods();
  } catch (e) { toast(e.message, 'bad'); }
}

async function updatePack() {
  if (!S.pack || !S.pack.slug) return;
  if (S.info.running) { toast('先停止服务器再更新整合包', 'bad'); return; }
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/update',
      { method: 'POST', body: { version: S.pack.latest_version || '' } });
    toast('已开始更新，去「任务」页看进度', 'ok');
    switchTab('tasks');
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 工具 */
async function loadTools() {
  if (!S.name) return;
  const box = $('#toolsbox');
  if (box && !S.tools) box.innerHTML = '<div class="empty">正在统计目录…</div>';
  try {
    S.tools = await api('/instances/' + encodeURIComponent(S.name) + '/tools');
  } catch (e) {
    toast('工具数据读取失败: ' + e.message, 'bad');
    S.tools = null;
  }
  renderTools(true);
}

function renderTools(keep) {
  if (!onTab('tools')) return;
  if ($('#toolsbox') && keep) { paintTools(); return; }
  $('#body').innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:12px">
      <button class="btn sm" onclick="loadTools()">重新统计</button>
      <span class="muted" id="toolsat"></span>
    </div>
    <div id="toolsbox"><div class="empty">读取中…</div></div>
    <div class="card perf reveal" style="margin-top:14px">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
        <h3 style="margin:0">实时负载</h3>
        <span class="muted">最近两分钟 · 紫=CPU（左轴 %） 青=进程内存（右轴 MB）</span>
        <span style="flex:1"></span>
        <button class="btn ghost xs" onclick="setLite(S.lite ? 0 : 1)">详细 / 简略</button>
      </div>
      <div class="legend"><span><i style="background:#a78bfa"></i>CPU 占用</span><span><i style="background:#22d3ee"></i>进程内存</span></div>
      <canvas id="perfcv"></canvas>
    </div>`;
  paintTools();
  setTimeout(drawPerf, 40);
}

function paintTools() {
  const box = $('#toolsbox');
  if (!box) return;
  const t = S.tools;
  if (!t) { box.innerHTML = '<div class="empty">读取失败</div>'; return; }
  if ($('#toolsat')) $('#toolsat').textContent = '统计于 ' + hdt(t.at) + '（本机时间）';

  const total = Math.max(1, ...t.sizes.map(s => s.bytes));
  const bars = t.sizes.length
    ? t.sizes.map(s => `<div class="bar" title="${esc(s.name)}">
        <span class="n">${esc(s.name)}</span>
        <span class="track"><i style="width:${(s.bytes / total * 100).toFixed(1)}%"></i></span>
        <span class="v">${hbytes(s.bytes / 1048576)}</span></div>`).join('')
    : '<div class="muted">目录还是空的</div>';

  const portTone = { own: 'ok', free: 'acc', busy: 'no', unknown: '' };
  const portText = { own: '本服占用', free: '空闲', busy: '被别的程序占了', unknown: '未知' };
  const ports = t.ports.length
    ? t.ports.map(p => `<span class="tag ${portTone[p.state] || ''}">${esc(p.kind)} ${p.port} · ${portText[p.state] || p.state}</span>`).join('')
    : '<span class="muted">没有端口信息</span>';

  const crashes = t.crashes.length
    ? t.crashes.map(c => `<div style="padding:7px 0;border-bottom:1px solid var(--line)">
        <div style="font-size:12.5px">${esc(c.description || '（没有 Description 行）')}</div>
        <div class="muted mono" style="font-size:11px">${esc(c.file)} · ${hbl(c.bytes)} · ${hdt(c.mtime)}</div>
      </div>`).join('')
    : '<div class="muted">没有崩溃报告，挺好。</div>';

  const players = t.players.length
    ? `<table><thead><tr><th>玩家</th><th class="right">游玩时长</th><th class="right">死亡</th><th class="right">走过</th></tr></thead><tbody>
       ${t.players.map(p => `<tr><td>${esc(p.name)}</td><td class="right mono">${hdur(p.seconds)}</td>
         <td class="right mono">${p.deaths}</td><td class="right mono">${(p.mined / 1000).toFixed(1)} km</td></tr>`).join('')}
       </tbody></table>`
    : '<div class="muted">还没有玩家统计（世界统计文件要玩一会儿才生成）</div>';

  const logs = (t.logs || []).map(l => `<span class="tag">${esc(l.file)} · ${hbl(l.bytes)}</span>`).join(' ');

  box.innerHTML = `
    <div class="grid" style="grid-template-columns:1.15fr 1fr">
      <div class="card">
        <h3>磁盘都去哪了 <span class="hint">服务器目录 ${hbytes(t.dir.bytes / 1048576)} · ${hcount(t.dir.files)} 个文件</span></h3>
        <div class="bars">${bars}</div>
        <div class="stat-mini">
          <div>磁盘可用<b>${t.disk.total ? hbytes(t.disk.free / 1048576) : '—'}</b></div>
          <div>磁盘总量<b>${t.disk.total ? hbytes(t.disk.total / 1048576) : '—'}</b></div>
          <div>备份<b>${((t.sizes.find(s => s.name === 'backups') || {}).bytes ? hbytes((t.sizes.find(s => s.name === 'backups') || {}).bytes / 1048576) : '0')}</b></div>
        </div>
      </div>
      <div class="card">
        <h3>端口 <span class="hint">同机开第二个服务器最常撞这里</span></h3>
        <div class="chips">${ports}</div>
        <h3 style="margin-top:16px">日志文件 <span class="hint">${(t.logs || []).length} 个</span></h3>
        <div class="chips">${logs || '<span class="muted">还没有日志</span>'}</div>
      </div>
      <div class="card">
        <h3>崩溃报告 <span class="hint">${t.crashes.length} 份</span></h3>
        ${crashes}
      </div>
      <div class="card">
        <h3>谁玩了多久 <span class="hint">来自 world/stats，按游玩时长排</span></h3>
        ${players}
      </div>
      <div class="card" style="grid-column:1/-1">
        <h3>日志里搜东西 <span class="hint">搜的是 latest.log 与面板控制台日志</span></h3>
        <div style="display:flex;gap:8px">
          <input id="lq" placeholder="例如 Exception、Done、Chunk、player joined"
                 onkeydown="if(event.key==='Enter')searchLogs()"
                 style="flex:1;background:#0b0f16;border:1px solid var(--line2);border-radius:9px;padding:9px 12px;outline:none">
          <button class="btn sm primary" onclick="searchLogs()">搜索</button>
        </div>
        <div id="lres" style="margin-top:10px"></div>
      </div>
    </div>`;
}

async function searchLogs() {
  const q = ($('#lq') && $('#lq').value || '').trim();
  const out = $('#lres');
  if (!out) return;
  if (!q) { out.innerHTML = ''; return; }
  out.innerHTML = '<div class="muted">搜索中…</div>';
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/logs/search?q=' +
      encodeURIComponent(q) + '&limit=200');
    if (!r.hits.length) {
      out.innerHTML = `<div class="muted">在 ${esc((r.scanned || []).join(', '))} 里没找到「${esc(q)}」</div>`;
      return;
    }
    out.innerHTML = `<div class="muted" style="margin-bottom:6px">${r.hits.length} 条命中</div>
      <div class="term" style="max-height:320px;height:auto">${r.hits.map(h =>
        `<span class="l">${esc(h.file)}:${h.line}  ${esc(h.text)}</span>`).join('')}</div>`;
  } catch (e) { out.innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
}


/* ============================================================ 地图 */
async function loadWorlds() {
  if (!S.name) return;
  try {
    S.worlds = await api('/instances/' + encodeURIComponent(S.name) + '/worlds');
  } catch (e) {
    toast('世界信息读取失败: ' + e.message, 'bad');
    S.worlds = null;
  }
  renderWorlds();
}

function renderWorlds() {
  if (!onTab('worlds')) return;
  const w = S.worlds;
  const mainName = (w && w.level_name) || 'world';
  const running = w && w.running;
  $('#body').innerHTML = `
    <div class="grid" style="grid-template-columns:1.25fr 1fr">
      <div class="card reveal">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:6px">
          <h3 style="margin:0">服务端世界</h3>
          <span class="tag acc">level-name · ${esc(mainName)}</span>
          <span style="flex:1"></span>
          <button class="btn sm" onclick="loadWorlds()">重新读</button>
        </div>
        <div class="muted" style="margin-bottom:10px">导出就是打包成客户端认的存档；导入反过来。跑图之前先停服，运行中换世界会写坏区块。</div>
        <div id="wlist"><div class="empty">读取中…</div></div>
      </div>
      <div class="card reveal">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:6px">
          <h3 style="margin:0">导出过的存档包</h3>
          <span style="flex:1"></span>
          <span class="muted" id="wexpdir"></span>
        </div>
        <div class="muted" style="margin-bottom:10px">zip 丢进 <span class="mono">.minecraft/saves/</span> 就能单机打开，里面已经带好一层目录。</div>
        <div id="wexp"><div class="empty">读取中…</div></div>
      </div>
    </div>
    <div class="grid" style="grid-template-columns:1.25fr 1fr">
      <div class="card reveal">
        <h3 style="margin:0 0 8px">导入别人的存档</h3>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <input id="wfile" type="file" accept=".zip" style="max-width:280px">
          <input id="was" class="txt" placeholder="装成哪个世界名（留空=沿用）" style="flex:1;min-width:160px">
          <button class="btn primary" onclick="uploadWorld()">上传并导入</button>
        </div>
        <div class="muted" style="margin-top:8px">同名世界会先改名备份成 <span class="mono">&lt;名字&gt;.bak-时间</span>，不会直接盖掉。</div>
        <div id="wimp" style="margin-top:10px"></div>
      </div>
      <div class="card reveal">
        <h3 style="margin:0 0 8px">客户端存档在</h3>
        <div class="mono muted" style="word-break:break-all">${esc((w && w.client_saves_dir) || '这台机器上没找到 .minecraft/saves（装过官方启动器才有）')}</div>
        <div class="muted" style="margin-top:10px">服务端世界与客户端存档是同一种格式，所以这条路只做两件事：搬文件、删掉 session.lock。版本不同的档能用，但 DataVersion 高的档在老版本里会缺方块。</div>
      </div>
    </div>`;
  paintWorlds();
  revealAll();
}

function paintWorlds() {
  const w = S.worlds;
  const list = $('#wlist');
  if (!list) return;
  const exd = $('#wexpdir');
  if (exd && w) exd.textContent = w.exports_dir || '';
  if (!w) { list.innerHTML = '<div class="empty">读取失败</div>'; $('#wexp').innerHTML = '<div class="empty">读取失败</div>'; return; }

  const running = w.running;
  list.innerHTML = (w.worlds || []).length ? `<div class="wgrid">${w.worlds.map((x) => `
    <div class="wcard">
      <div class="wn">${esc(x.name)} ${x.main ? '<span class="tag acc">主世界</span>' : '<span class="tag">维度</span>'}</div>
      <div class="wm">${hbytes(x.bytes / 1048576)} · ${hcount(x.files)} 个文件
        ${x.data_version ? `· dv${x.data_version}` : ''}${x.level_name ? ` · 世界名 ${esc(x.level_name)}` : ''}</div>
      ${x.error ? `<div class="muted" style="color:var(--bad)">${esc(x.error)}</div>` : ''}
      <div class="wa">
        <button class="btn sm" onclick="exportWorld('${esc(x.name)}')">导出成客户端存档</button>
        ${x.main ? '' : `<button class="btn ghost sm" onclick="setLevelName('${esc(x.name)}')">设为 level-name</button>`}
      </div>
    </div>`).join('')}</div>`
    : '<div class="empty">还没有世界目录。服务器第一次启动才会生成。</div>';

  const exp = w.exports || [];
  $('#wexp').innerHTML = exp.length ? exp.map((e) => `
    <div style="display:flex;align-items:center;gap:8px;padding:7px 0;border-bottom:1px solid var(--line)">
      <div style="flex:1;min-width:0">
        <div class="mono" style="font-size:12px;word-break:break-all">${esc(e.file)}</div>
        <div class="muted" style="font-size:11px">${hbl(e.bytes)} · ${hdt(e.mtime)}</div>
      </div>
      <button class="btn xs" onclick="downloadExport('${esc(e.file)}')">下载</button>
      <button class="btn ghost xs" onclick="importExport('${esc(e.file)}')" ${running ? 'disabled title="先停服"' : ''}>装回服务端</button>
      <button class="btn ghost xs" onclick="deleteExport('${esc(e.file)}')">删</button>
    </div>`).join('')
    : '<div class="empty">还没有导出过。点左边的「导出成客户端存档」。</div>';
}

async function exportWorld(world) {
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/worlds/export',
      { method: 'POST', body: JSON.stringify({ world }) });
    toast('正在打包 ' + world + '…');
    pollTask(r.task_id);
    await waitTask(r.task_id);
    await loadWorlds();
  } catch (e) { toast(e.message, 'bad'); }
}

function downloadExport(file) {
  const t = TOKEN ? '?token=' + encodeURIComponent(TOKEN) : '';
  window.open('/api/instances/' + encodeURIComponent(S.name) + '/worlds/download/' + encodeURIComponent(file) + t, '_blank');
}

async function deleteExport(file) {
  if (!confirm('删掉导出包 ' + file + '？')) return;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/worlds/export/' + encodeURIComponent(file), { method: 'DELETE' });
    toast('已删除'); await loadWorlds();
  } catch (e) { toast(e.message, 'bad'); }
}

async function importExport(file) {
  const as = prompt('装成哪个世界名？（留空=沿用包里的名字）', '') || '';
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/worlds/import',
      { method: 'POST', body: JSON.stringify({ file, as }) });
    toast('已导入 ' + r.world + '：' + hcount(r.files) + ' 个文件，' + hbytes(r.bytes / 1048576), 'ok');
    if (r.note) toast(r.note, 'warn');
    await loadWorlds();
  } catch (e) { toast(e.message, 'bad'); }
}

async function setLevelName(world) {
  if (!confirm('把主世界切到 ' + world + '？下次启动生效。')) return;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/worlds/level-name',
      { method: 'POST', body: JSON.stringify({ world }) });
    toast('level-name 已改为 ' + world, 'ok'); await loadWorlds();
  } catch (e) { toast(e.message, 'bad'); }
}

/* 上传走裸字节：后端用 await request.body() 收，不需要 python-multipart */
async function uploadWorld() {
  const inp = $('#wfile');
  const f = inp && inp.files && inp.files[0];
  if (!f) { toast('先选一个 .zip', 'warn'); return; }
  const box = $('#wimp');
  if (box) box.innerHTML = `<div class="muted">上传中… ${hbl(f.size)}</div>`;
  const h = {};
  if (TOKEN) h['x-mcauto-token'] = TOKEN;
  try {
    const res = await fetch('/api/instances/' + encodeURIComponent(S.name) + '/worlds/upload?filename=' + encodeURIComponent(f.name),
      { method: 'POST', headers: h, body: f });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || res.status + ' ' + res.statusText);
    const saved = j.file || j.path || j.saved;
    const as = ($('#was') && $('#was').value.trim()) || '';
    if (!saved) throw new Error('上传成功但没拿到文件路径');
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/worlds/import',
      { method: 'POST', body: JSON.stringify({ file: saved, as }) });
    if (box) box.innerHTML = `<div class="muted" style="color:var(--ok)">已导入 ${esc(r.world)}：${hcount(r.files)} 个文件，${hbytes(r.bytes / 1048576)}${r.backup ? '（旧世界备份 ' + esc(r.backup) + '）' : ''}</div>`;
    toast('导入完成', 'ok');
    await loadWorlds();
  } catch (e) {
    if (box) box.innerHTML = `<div class="muted" style="color:var(--bad)">${esc(e.message)}</div>`;
    toast(e.message, 'bad');
  }
}

/* ============================================================ 插件 / 推荐 */
async function loadPlugins() {
  if (!S.name) return;
  try { S.plugins = await api('/instances/' + encodeURIComponent(S.name) + '/plugins'); }
  catch (e) { S.plugins = null; }
  renderPlugins();
}

async function loadRecommend() {
  if (!S.name) return;
  try { S.recommend = await api('/instances/' + encodeURIComponent(S.name) + '/recommend'); }
  catch (e) { S.recommend = null; }
  paintPlugins();
}

async function loadPluginMarket(force) {
  if (!S.name) return;
  if (S.plugres && !force) { paintPlugins(); return; }
  const q = ($('#pq') && $('#pq').value.trim()) || '';
  const mc = ($('#pmc') && $('#pmc').value.trim()) || '';
  try {
    S.plugres = await api('/plugins/search?q=' + encodeURIComponent(q) + '&mc=' + encodeURIComponent(mc) + '&limit=12');
  } catch (e) { S.plugres = { total: 0, packs: [] }; }
  paintPlugins();
}

function renderPlugins() {
  if (!onTab('plugins')) return;
  $('#body').innerHTML = `
    <div id="recbox"></div>
    <div class="grid" style="grid-template-columns:1fr 1fr;align-items:start">
      <div class="card reveal">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
          <h3 style="margin:0">已装插件</h3><span class="muted" id="plstat"></span>
          <span style="flex:1"></span>
          <button class="btn sm" onclick="loadPlugins()">刷新</button>
        </div>
        <div id="plist"><div class="empty">读取中…</div></div>
      </div>
      <div class="card reveal">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
          <h3 style="margin:0">插件商城</h3><span class="muted" id="pmsum"></span>
        </div>
        <div style="display:flex;gap:8px;margin-bottom:10px">
          <input id="pq" class="txt" placeholder="搜插件名 / 关键词，例如 economy、claim" style="flex:1">
          <input id="pmc" class="txt" placeholder="MC 版本" style="width:96px">
          <button class="btn primary" onclick="loadPluginMarket(1)">搜</button>
        </div>
        <div id="pms"><div class="empty">搜一下试试，默认给热门</div></div>
      </div>
    </div>`;
  paintPlugins();
  loadPluginMarket();
}

function paintPlugins() {
  const r = S.recommend;
  const rec = $('#recbox');
  if (rec) {
    if (!r || !(r.items || []).length) {
      rec.innerHTML = '';
    } else {
      const kindWord = r.kind === 'plugin' ? '插件' : '模组';
      rec.innerHTML = `<div class="card reveal">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:4px">
          <h3 style="margin:0">开服必备${kindWord}</h3>
          <span class="tag acc">${esc(r.group)}</span>
          <span class="muted">按这个服务端类型挑的，已装 ${r.installed_count} / ${r.total}</span>
          <span style="flex:1"></span>
          <button class="btn sm" onclick="installRecommend()">把必装的都装上</button>
        </div>
        <div class="mods">${r.items.map((m) => `
          <div class="mod ${m.installed ? 'off' : ''}">
            <div class="m-main">
              ${m.icon_url ? `<img class="m-ico" src="${esc(m.icon_url)}" alt="" loading="lazy">` : '<span class="pack-ph">' + esc((m.name || '?').slice(0, 2)) + '</span>'}
              <div class="m-body">
                <div class="m-top"><span class="m-nm">${esc(m.name)}</span>${m.required ? '<span class="tag acc">必装</span>' : '<span class="tag">可选</span>'}</div>
                <div class="m-desc">${esc(m.why)}</div>
                <div class="m-foot">
                  <button class="btn ghost xs" onclick="window.open('https://modrinth.com/${m.kind === 'plugin' ? 'plugin' : 'mod'}/${encodeURIComponent(m.slug)}', '_blank')">主页 ↗</button>
                  <span style="flex:1"></span>
                  ${m.installed ? '<span class="tag ok">已装</span>' : `<button class="btn xs" onclick="installOne('${esc(m.slug)}')">装上</button>`}
                </div>
              </div>
            </div>
          </div>`).join('')}</div>
      </div>`;
    }
  }

  const p = S.plugins;
  const list = $('#plist');
  if (list) {
    if ($('#plstat')) $('#plstat').textContent = p ? `${p.count} 个 · ${hbl(p.total_bytes)}` : '';
    if (!p) list.innerHTML = '<div class="empty">读取失败</div>';
    else if (!p.can_install) list.innerHTML = `<div class="empty">这个服务器是 ${esc(p.loader)}，装不了 Bukkit 系插件。插件只能装在 Paper / Purpur / Spigot 上。</div>`;
    else if (!(p.plugins || []).length) list.innerHTML = '<div class="empty">plugins/ 还是空的。右边搜一个装上，或者先装推荐清单。</div>';
    else list.innerHTML = `<table class="tbl"><thead><tr><th>文件</th><th>插件</th><th class="right">版本</th><th class="right">大小</th><th></th></tr></thead><tbody>
      ${p.plugins.map((x) => `<tr>
        <td class="mono" style="font-size:11.5px;word-break:break-all">${esc(x.file)}</td>
        <td>${x.project ? `<a href="${esc(x.project.url)}" target="_blank" style="color:var(--acc2);text-decoration:none">${esc(x.project.title)}</a>` : esc(x.name)}
            <div class="muted" style="font-size:11px">${esc((x.description || '').slice(0, 70))}</div></td>
        <td class="right mono">${esc(x.version || '—')}</td>
        <td class="right mono">${hbl(x.size)}</td>
        <td class="right"><button class="btn ghost xs" onclick="removePlugin('${esc(x.file)}')">删</button></td>
      </tr>`).join('')}</tbody></table>`;
  }

  const m = S.plugres;
  const ms = $('#pms');
  if (ms) {
    if ($('#pmsum')) $('#pmsum').textContent = m ? m.total + ' 个结果' : '';
    if (!m) ms.innerHTML = '<div class="empty">读取中…</div>';
    else if (!(m.packs || []).length) ms.innerHTML = '<div class="empty">没搜到。换个词，或把 MC 版本清空。</div>';
    else ms.innerHTML = m.packs.map((x) => `
      <div style="display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)">
        ${x.icon_url ? `<img class="m-ico" src="${esc(x.icon_url)}" alt="" loading="lazy">` : '<span class="pack-ph">PL</span>'}
        <div style="flex:1;min-width:0">
          <div style="font-size:13px">${esc(x.title)} <span class="muted" style="font-size:11px">${hcount(x.downloads)} 下载</span></div>
          <div class="muted" style="font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(x.description)}</div>
        </div>
        <button class="btn xs" onclick="installOne('${esc(x.slug)}')">装</button>
      </div>`).join('');
  }
  revealAll();
}

async function installOne(slug) {
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/plugins/install',
      { method: 'POST', body: JSON.stringify({ slug }) });
    toast('正在装 ' + slug + '…');
    await waitTask(r.task_id);
    await loadPlugins();
  } catch (e) { toast(e.message, 'bad'); }
}

async function removePlugin(file) {
  if (!confirm('删掉插件 ' + file + '？')) return;
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/plugins/' + encodeURIComponent(file), { method: 'DELETE' });
    toast('已删除'); await loadPlugins();
  } catch (e) { toast(e.message, 'bad'); }
}

async function installRecommend() {
  const r = S.recommend;
  if (!r) return;
  const slugs = (r.items || []).filter((m) => m.required && !m.installed).map((m) => m.slug);
  if (!slugs.length) { toast('必装的都已经装好了'); return; }
  try {
    const res = await api('/instances/' + encodeURIComponent(S.name) + '/recommend/install',
      { method: 'POST', body: JSON.stringify({ slugs }) });
    toast(`装了 ${res.installed.length} 个` + (res.failed.length ? `，失败 ${res.failed.length} 个` : ''), res.failed.length ? 'warn' : 'ok');
    await loadPlugins();
    await loadRecommend();
  } catch (e) { toast(e.message, 'bad'); }
}

/* ============================================================ 性能大图 */
function drawPerf() {
  const cv = $('#perfcv');
  if (!cv) return;
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth || 640, h = 184;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);

  const cpu = S.hist.cpu || [];
  const rss = S.hist.rss || [];
  const n = Math.max(cpu.length, rss.length);
  const pad = { l: 34, r: 42, t: 12, b: 18 };
  const iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;

  // 网格 + 左轴（CPU 0-100%）
  g.strokeStyle = 'rgba(255,255,255,.07)'; g.lineWidth = 1;
  g.fillStyle = 'rgba(154,160,180,.75)'; g.font = '10px ui-monospace,monospace';
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + ih * i / 4;
    g.beginPath(); g.moveTo(pad.l, y); g.lineTo(pad.l + iw, y); g.stroke();
    g.fillText(String(100 - i * 25), 6, y + 3);
  }
  if (n < 2) { g.fillText('数据还不够，等几秒…', pad.l + 8, pad.t + 16); return; }

  const maxRss = Math.max(256, ...rss) * 1.12;
  const x = (i) => pad.l + iw * (i / Math.max(1, n - 1));
  const yCpu = (v) => pad.t + ih * (1 - Math.min(100, Math.max(0, v)) / 100);
  const yRss = (v) => pad.t + ih * (1 - Math.min(1, v / maxRss));

  const fill = (pts, y0, c1, c2) => {
    g.beginPath(); g.moveTo(pts[0][0], y0);
    pts.forEach((p) => g.lineTo(p[0], p[1]));
    g.lineTo(pts[pts.length - 1][0], y0); g.closePath();
    const grad = g.createLinearGradient(0, pad.t, 0, pad.t + ih);
    grad.addColorStop(0, c1); grad.addColorStop(1, c2);
    g.fillStyle = grad; g.fill();
  };
  const line = (pts, color) => {
    g.beginPath(); pts.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])));
    g.strokeStyle = color; g.lineWidth = 1.8; g.lineJoin = 'round'; g.stroke();
  };

  const cpuPts = cpu.map((v, i) => [x(i), yCpu(v)]);
  const rssPts = rss.map((v, i) => [x(i), yRss(v)]);
  if (rssPts.length > 1) { fill(rssPts, pad.t + ih, 'rgba(34,211,238,.28)', 'rgba(34,211,238,0)'); line(rssPts, '#22d3ee'); }
  if (cpuPts.length > 1) { fill(cpuPts, pad.t + ih, 'rgba(139,92,246,.30)', 'rgba(139,92,246,0)'); line(cpuPts, '#a78bfa'); }

  // 右轴（内存 MB）
  g.fillStyle = 'rgba(34,211,238,.8)'; g.textAlign = 'right';
  for (let i = 0; i <= 2; i++) {
    const v = Math.round(maxRss * (1 - i / 2));
    g.fillText(v >= 1024 ? (v / 1024).toFixed(1) + 'G' : v + 'M', w - 4, pad.t + ih * i / 2 + 3);
  }
  g.textAlign = 'left';
  g.fillStyle = 'rgba(154,160,180,.6)';
  g.fillText('近 ' + n + ' 秒', pad.l, h - 4);
  g.textAlign = 'right';
  g.fillText('MB', w - 4, pad.t - 2);
  g.textAlign = 'left';
  g.fillText('%', pad.l - 26, pad.t - 2);
}

/* ============================================================ 换服务端版本 */
async function openVersion() {
  const cur = S.info ? `${S.info.loaders || ''}` : '';
  openModal(`<h3>换服务端版本</h3>
    <div class="muted" style="margin-bottom:12px">现在是 <span class="mono">${esc(cur)}</span>。换版本会下载新的服务端 jar，把旧 jar 备份进 backups/，mods/plugins/world 都不动。</div>
    <div class="form">
      <div class="field"><label>服务端</label>
        <select id="vkind" onchange="fillVersionList()">
          <option value="paper">Paper（最常用）</option>
          <option value="purpur">Purpur（Paper + 更多可调项）</option>
          <option value="vanilla">Vanilla（官方端，只放原版）</option>
        </select></div>
      <div class="field"><label>MC 版本</label><select id="vmc"><option>读取中…</option></select></div>
    </div>
    <div class="muted" id="vhint" style="margin-top:8px"></div>
    <div style="display:flex;gap:8px;margin-top:14px">
      <button class="btn primary" onclick="doVersion()">开始换</button>
      <button class="btn ghost" onclick="closeModal()">取消</button>
    </div>`);
  await fillVersionList();
}

async function fillVersionList() {
  const kind = ($('#vkind') && $('#vkind').value) || 'paper';
  const sel = $('#vmc');
  if (!sel) return;
  sel.innerHTML = '<option>读取中…</option>';
  try {
    const r = await api('/versions?kind=' + kind);
    const list = Array.isArray(r) ? r : (r.versions || []);
    sel.innerHTML = list.length ? list.map((v) => `<option>${esc(String(v))}</option>`).join('') : '<option value="">（没拿到版本列表）</option>';
    if ($('#vhint')) $('#vhint').textContent = `${kind} 共 ${list.length} 个可选版本，默认是最新的。`;
  } catch (e) {
    sel.innerHTML = '<option value="">读取失败</option>';
    if ($('#vhint')) $('#vhint').textContent = e.message;
  }
}

async function doVersion() {
  const kind = $('#vkind').value, mc = $('#vmc').value;
  if (!mc) { toast('先选一个 MC 版本', 'warn'); return; }
  if (!confirm(`把服务端换成 ${kind} ${mc}？会停服→下新 jar→重启。`)) return;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/version',
      { method: 'POST', body: JSON.stringify({ kind, mc }) });
    closeModal();
    toast('正在换版本…');
    await waitTask(r.task_id);
    await reloadInfo();
    toast('换好了，可以启动了', 'ok');
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 任务 */
/* ------------------------------------------------- 总体配色（整站换肤） */
const THEMES = [
  ['aurora', '极光', '紫青粉，默认，最接近游戏官网', ['#8b5cf6', '#22d3ee', '#f472b6']],
  ['abyss', '深海', '冷蓝青，克制、偏工程感', ['#38bdf8', '#2dd4bf', '#818cf8']],
  ['sakura', '樱雾', '粉紫偏柔，夜里看舒服', ['#f472b6', '#fda4af', '#a78bfa']],
  ['forest', '森野', '绿与青柠，最不刺眼的一套', ['#34d399', '#a3e635', '#22d3ee']],
  ['ember', '琥珀', '暖橙炭底，长时间盯日志不累', ['#f59e0b', '#fb7185', '#fbbf24']],
  ['graphite', '石墨', '几乎无色相，只留一点蓝', ['#94a3b8', '#38bdf8', '#e2e8f0']],
];

function applyTheme(id, silent) {
  const hit = THEMES.find((t) => t[0] === id) ? id : 'aurora';
  document.documentElement.dataset.theme = hit;
  try { localStorage.setItem('mc-theme', hit); } catch (e) { /* 隐私模式忽略 */ }
  if (!silent) toast('配色换成「' + (THEMES.find((t) => t[0] === hit) || [0, '极光'])[1] + '」了', 'ok');
  requestAnimationFrame(moveRailKey);
}

function initTheme() {
  let saved = 'aurora';
  try { saved = localStorage.getItem('mc-theme') || 'aurora'; } catch (e) { /* 隐私模式忽略 */ }
  // ?theme=abyss 强制指定（截图用）
  const forced = new URLSearchParams(location.search).get('theme');
  applyTheme(forced || saved, true);
}

function openTheme() {
  const cur = document.documentElement.dataset.theme || 'aurora';
  openModal(`<h3>总体配色</h3>
    <div class="muted" style="margin:6px 0 14px;line-height:1.6">
      整套换：背景、面板、边框、强调色、极光层一起变，不是只改一个按钮。选完立刻生效，记在本机浏览器。
    </div>
    <div class="themes">${THEMES.map(([id, nm, hint, sw]) => `
      <button class="th ${id === cur ? 'on' : ''}" onclick="applyTheme('${id}');openTheme()">
        <div class="sw" style="background:linear-gradient(135deg,${sw[0]},${sw[1]} 55%,${sw[2]})"></div>
        <div class="nm">${nm}</div><div class="hint">${hint}</div>
      </button>`).join('')}</div>`);
}

/* ------------------------------------------------- 公网（云服务器 / 穿透） */
const TP_ICON = {
  direct: '🛰', playit: '🎮', frp: '🔁', ngrok: '⚡', cloudflared: '🅲', tailscale: '🕸', lan: '🏠',
};

function tpPick(provider) {
  S.tp.pick = provider;
  S.tp.cfg = {};
  renderTunnel(true);
}

function tpCfg(key, value) {
  S.tp.cfg[key] = value;
}

async function setShareMode(mode) {
  try {
    await api('/tunnel/mode', { method: 'PUT', body: { mode } });
    toast(mode === 'auto' ? '改为自动判断' : (mode === 'cloud' ? '按云服务器处理' : '按自己电脑处理'), 'ok');
    await loadTunnel();
  } catch (e) { toast('切换失败：' + e.message, 'bad'); }
}

async function loadTunnel() {
  if (!S.name) return;
  try {
    S.tunnel = await api('/instances/' + encodeURIComponent(S.name) + '/tunnel');
    if (!S.tp.pick) S.tp.pick = (S.tunnel.saved && S.tunnel.saved.provider) || (S.tunnel.provider || 'playit');
    renderTunnel();
  } catch (e) { toast('读公网状态失败：' + e.message, 'bad'); }
}

async function saveTunnel(quiet) {
  const pick = S.tp.pick;
  const cfg = tpCfgAll(pick);
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/tunnel', { method: 'POST', body: { provider: pick, cfg } });
    if (!quiet) toast('配置已保存', 'ok');
    await loadTunnel();
  } catch (e) { toast('保存失败：' + e.message, 'bad'); }
}

async function startTunnel() {
  const pick = S.tp.pick;
  const cfg = tpCfgAll(pick);
  S.busy = true;
  try {
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/tunnel/start', { method: 'POST', body: { provider: pick, cfg } });
    toast('穿透进程已起（pid ' + (r.pid || '?') + '），地址几秒后出现', 'ok');
    // 客户端握手要几秒：连拉三次，拉不到就交给 1 秒心跳
    for (let i = 0; i < 4; i++) { await sleep(1800); await loadTunnel(); }
  } catch (e) { toast('启动失败：' + e.message, 'bad'); }
  finally { S.busy = false; loadTunnel(); }
}

async function stopTunnel() {
  try {
    await api('/instances/' + encodeURIComponent(S.name) + '/tunnel/stop', { method: 'POST' });
    toast('已停止穿透', 'ok');
    await loadTunnel();
  } catch (e) { toast('停止失败：' + e.message, 'bad'); }
}

function tpCfgAll(pick) {
  const saved = (S.tunnel && S.tunnel.saved && S.tunnel.saved.provider === pick) ? (S.tunnel.saved.cfg || {}) : {};
  return { ...saved, ...(S.tp.cfg || {}) };
}

async function showFrps() {
  try {
    const r = await api('/tunnel/frps?port=7000');
    openModal(`<h3>在你自己那台云服务器上当中转</h3>
      <div class="muted" style="margin:6px 0 12px;line-height:1.6">
        把这段存成 <span class="mono">frps.toml</span>，同目录放 frps 二进制，运行
        <span class="mono">./frps -c frps.toml</span>；然后回到这个页面，服务器地址填它的公网 IP、token 填一样的。
      </div>
      <textarea class="mono" rows="10" readonly style="width:100%;font-size:12px">${esc(r.text)}</textarea>
      <div class="row" style="margin-top:12px;justify-content:flex-end">
        <button class="btn" onclick="copyText(${JSON.stringify(r.text).replace(/"/g, '&quot;')})">复制</button>
        <button class="btn primary" onclick="closeModal()">知道了</button>
      </div>`);
  } catch (e) { toast('生成失败：' + e.message, 'bad'); }
}

function renderTunnel(keep) {
  if (!onTab('tunnel')) return;
  const box = document.getElementById('body');
  if (!box) return;
  if (!S.name) { box.innerHTML = '<div class="empty" style="padding:60px 20px">先选一台服务器</div>'; return; }
  const scroll = keep ? box.scrollTop : 0;
  const st = S.tunnel || {};
  const host = st.host || {};
  const mode = host.effective_mode || host.mode || 'desktop';
  const pick = S.tp.pick || (st.saved && st.saved.provider) || 'playit';
  const provs = st.providers || [];
  const cur = provs.find((p) => p.id === pick) || provs[0] || {};
  const cfg = tpCfgAll(pick);
  const addr = st.address || '';
  const on = !!st.alive;

  const modeCard = (id, icon, title, desc) => `
    <div class="mcard ${mode === id ? 'on' : ''}" onclick="setShareMode('${id}')">
      <div class="mh"><span style="font-size:17px">${icon}</span>${title}
        ${mode === id ? '<span class="tag ok" style="margin-left:auto">当前</span>' : ''}</div>
      <div class="md">${desc}</div>
    </div>`;

  const provCard = (p) => `
    <div class="prov ${p.id === pick ? 'on' : ''}" style="--c:var(--acc2)" onclick="tpPick('${p.id}')">
      <div class="pn"><span style="font-size:16px">${TP_ICON[p.id] || '•'}</span>${esc(p.name)}
        ${p.id === st.provider && on ? '<span class="tag ok" style="margin-left:auto">运行中</span>' : ''}
        ${p.auto ? '' : '<span class="tag" style="margin-left:auto">要手工</span>'}</div>
      <div class="pd">${esc(p.why)}</div>
      <div class="plist">
        <div>免费额度：<b>${esc(p.free || '—')}</b></div>
        <div>延迟：<b>${esc(p.latency || '—')}</b></div>
        <div>玩家要不要装东西：<b>${esc((p.players_install || '—').replace(/\*\*/g, ''))}</b></div>
        ${p.needs && p.needs.length ? `<div>要你做的：<b>${p.needs.map((n) => esc(n)).join('；')}</b></div>` : ''}
      </div>
    </div>`;

  const fields = (cur.fields || []).map((f) => `
    <div class="field" style="margin-top:10px">
      <label>${esc(f.label)}${f.secret ? ' <span class="muted">（只存在本机，日志/界面里打码）</span>' : ''}</label>
      <input id="tp_${f.key}" type="${f.secret ? 'password' : 'text'}" value="${esc(cfg[f.key] || '')}"
             placeholder="${esc(f.hint || '')}" oninput="tpCfg('${f.key}', this.value)">
      <div class="tip">${esc(f.hint || '')}</div>
    </div>`).join('');

  box.innerHTML = `
  <div class="grid" style="grid-template-columns:1fr">
    <div class="card">
      <div class="h2row"><h3>这台机器是哪一种</h3>
        <span class="pill ${mode === 'cloud' ? 'on' : 'off'}">${mode === 'cloud' ? '云服务器' : '自己电脑'}</span></div>
      <div class="muted" style="margin:6px 0 12px;line-height:1.6">${esc(host.note || '')}</div>
      <div class="mode">
        ${modeCard('auto', '🤖', '自动判断', '让 mcauto 按主板型号、开机时长、核数去猜。猜错就手动选下面两个。')}
        ${modeCard('cloud', '☁', '云服务器', '有公网 IP，玩家直连。要做的是：绑 0.0.0.0 + 安全组放行端口，不需要穿透。')}
        ${modeCard('desktop', '🖥', '自己电脑', '在 NAT 后面，默认连不进来。要么路由做端口映射，要么往下选一个穿透方案。')}
      </div>
      <div class="kv" style="margin-top:14px">
        <b>主机名</b><span class="mono">${esc(host.hostname || '—')}</span>
        <b>内网地址</b><span class="mono">${esc(host.lan_ip || '—')}:${st.port || ''}</span>
        <b>公网地址</b><span class="mono">${esc(host.public_ip || '（查不到：可能没有公网 IPv4）')}</span>
        <b>判断依据</b><span>${esc((host.reasons || []).join('；'))}</span>
      </div>
    </div>

    <div class="card">
      <div class="h2row"><h3>选一个方案</h3><span class="muted">点卡片选中，下面填参数</span></div>
      <div class="provs" style="margin-top:12px">${provs.map(provCard).join('')}</div>
    </div>

    <div class="card">
      <div class="h2row"><h3>${esc(cur.name || '方案')}</h3>
        <span class="pill ${on ? 'on' : 'off'}">${on ? '穿透在跑' : '未启动'}</span></div>
      ${cur.auto ? '' : `<div class="tip" style="margin-top:8px">这个方案需要手工配置，mcauto 只能给你说明——不冒充"一键"。</div>`}
      ${fields}
      ${pick === 'frp' ? `<div class="row" style="margin-top:10px"><button class="btn ghost sm" onclick="showFrps()">生成 frps 配置（给中转服务器用）</button></div>` : ''}
      <div class="row" style="margin-top:14px;flex-wrap:wrap">
        <button class="btn" onclick="saveTunnel()">保存配置</button>
        ${cur.auto ? `<button class="btn primary" onclick="startTunnel()" ${on ? 'disabled' : ''}>${on ? '已在运行' : '启动穿透'}</button>` : ''}
        ${on ? '<button class="btn bad" onclick="stopTunnel()">停止</button>' : ''}
        <button class="btn ghost" onclick="loadTunnel()">刷新状态</button>
      </div>
      ${addr ? `<div class="glass" style="margin-top:14px;padding:12px 14px">
          <div class="muted" style="font-size:11.5px">把下面这个地址发给玩家</div>
          <div class="mono" style="font-size:16px;margin-top:4px;display:flex;align-items:center;gap:10px">
            ${esc(addr)}<button class="btn xs" onclick="copyText('${esc(addr)}')">复制</button></div>
        </div>` : ''}
      ${st.log ? `<div class="muted" style="margin-top:14px;font-size:11.5px">最近日志</div>
        <div class="term" style="max-height:220px;margin-top:6px">${esc(st.log)}</div>` : ''}
      ${!addr && on ? `<div class="tip" style="margin-top:10px">进程在跑但没有对外地址：有的客户端（playit）地址要去它自己的 Dashboard 看，或者再等几秒点刷新。</div>` : ''}
    </div>
  </div>`;
  if (keep) box.scrollTop = scroll;
}


/* ------------------------------------------------------------ 体检 */

const DIAG_GROUPS = [['start', '启动'], ['net', '连通'], ['perf', '性能'], ['content', '内容']];
const DIAG_TAG = { error: '错误', warn: '警告', info: '提示', ok: '正常' };

async function loadDoctor() {
  const box = $('#body');
  if (box && !S.doctor) {
    box.innerHTML = `<section class="act"><div class="h2row"><div><h3>体检</h3>
      <div class="muted">正在查启动条件、端口、公网、性能和 mod……要联网探测公网地址，几秒。</div></div></div>
      <div class="glass" style="padding:26px;text-align:center" class="muted">检查中…</div></section>`;
  }
  try {
    // 静态模式（截图/投屏）跳过公网 IP 探测：那几步是外部请求，几十秒后才有结果。
    // 但文档模式下 IP 是本地假值、不花钱，就不跳——否则截图会多出一条"查不到公网"的假告警
    const fastProbe = STATIC && !(S.sys && S.sys.docs);
    S.doctor = await api('/instances/' + encodeURIComponent(S.name) + '/diagnose'
      + (fastProbe ? '?public=0' : ''));
    renderDoctor();
  } catch (e) {
    toast('体检失败：' + e.message, 'bad');
  }
}

function diagScoreColor(p) {
  if (p >= 90) return '#2dd4a7';
  if (p >= 70) return '#fbbf24';
  return '#ff5f6d';
}

function renderDoctor(keep) {
  if (!onTab('doctor')) return;
  const box = $('#body');
  const scroll = box ? box.scrollTop : 0;
  const d = S.doctor;
  if (!d) { loadDoctor(); return; }
  const fixable = d.items.filter((i) => i.auto);
  const items = d.items.filter((i) => i.level !== 'ok');
  const oks = d.items.filter((i) => i.level === 'ok');

  const head = `<div class="dtop">
    <div class="dscore" style="--p:${d.score};--c:${diagScoreColor(d.score)}"><b>${d.score}<i>分</i></b></div>
    <div>
      <div style="font-size:15px;font-weight:700">${d.errors ? `查出 ${d.errors} 个会开不起来/连不上的问题` : (d.warns ? `${d.warns} 项要留意，但没有致命问题` : '全部正常')}</div>
      <div class="dsum">
        ${d.errors ? `<span class="pill bad">错误 ${d.errors}</span>` : ''}
        ${d.warns ? `<span class="pill warn">警告 ${d.warns}</span>` : ''}
        ${d.infos ? `<span class="pill">提示 ${d.infos}</span>` : ''}
        <span class="pill on">正常 ${d.ok}</span>
        <span class="muted" style="font-size:11px">检查于 ${esc(d.at.replace('T', ' '))}</span>
      </div>
    </div>
    <div class="row" style="gap:8px">
      ${fixable.length ? `<button class="btn ok sm" onclick="fixDiag()">一键修 ${fixable.length} 项</button>` : ''}
      <button class="btn ghost sm" onclick="S.doctor=null;loadDoctor()">重新体检</button>
    </div>
  </div>`;

  const groups = DIAG_GROUPS.map(([g, gname]) => {
    const rows = items.filter((i) => i.group === g);
    if (!rows.length) return '';
    return `<div class="glass" style="padding:14px 16px">
      <div class="h2row" style="margin-bottom:10px"><h4 style="font-size:13px;letter-spacing:.4px">${gname}</h4>
        <span class="muted" style="font-size:11px">${rows.length} 项</span></div>
      <div class="dg">${rows.map(diagRow).join('')}</div>
    </div>`;
  }).join('');

  const okBox = oks.length ? `<div class="glass" style="padding:14px 16px">
      <div class="h2row" style="margin-bottom:10px"><h4 style="font-size:13px;letter-spacing:.4px">已经没问题</h4>
        <span class="muted" style="font-size:11px">${oks.length} 项</span></div>
      <div class="dg" style="grid-template-columns:1fr 1fr">${oks.map(diagRow).join('')}</div></div>` : '';

  box.innerHTML = `<section class="act">${head}</section>
    <section class="act"><div class="h2row"><div><h3>要处理的</h3>
      <div class="muted">每条都写了为什么、怎么改；带「修」按钮的是确定性操作，点一下直接改文件。</div></div></div>
      <div class="grid" style="gap:14px">${groups || '<div class="glass" style="padding:22px;text-align:center" class="muted">没有需要处理的项。</div>'}</div>
    </section>
    <section class="act">${okBox}</section>`;
  if (keep && box) box.scrollTop = scroll;
  revealAll();
}

function diagRow(i) {
  return `<div class="ditem lv-${i.level}">
    <span class="dot-lv"></span>
    <div class="dt">
      <div class="dn">${esc(i.title)}</div>
      ${i.detail ? `<div class="dd">${esc(i.detail)}</div>` : ''}
      ${i.fix ? `<div class="df">→ <b>${esc(i.fix)}</b></div>` : ''}
    </div>
    <div class="dact">
      ${i.auto ? `<button class="btn sm" onclick="fixDiag('${esc(i.id)}')">修</button>` : ''}
    </div>
  </div>`;
}

async function fixDiag(id) {
  try {
    const body = id ? { ids: [id] } : {};
    const r = await api('/instances/' + encodeURIComponent(S.name) + '/diagnose/fix', { method: 'POST', body });
    S.doctor = r.report;
    renderDoctor(true);
    toast(r.done.length ? r.done.join('；') : '没什么可修的', r.done.length ? 'ok' : 'warn');
    loadInstances(true);
  } catch (e) {
    toast('修不了：' + e.message, 'bad');
  }
}


async function loadTasks() {
  try {
    const r = await api('/tasks');
    S.tasks = r;
    renderTasks();
  } catch (e) { /* ignore */ }
}

function renderTasks() {
  if (!onTab('tasks')) return;
  const box = $('#body');
  if (!box) return;
  if (!S.tasks.length) {
    box.innerHTML = '<div class="empty">还没有任务。安装整合包、启动服务器都会在这里显示进度。</div>';
    return;
  }
  box.innerHTML = S.tasks.slice().reverse().map(t => `
    <div class="task" data-task="${esc(t.id)}">
      <div class="h">
        <div class="n">${esc(t.label)}</div>
        <span class="pill ${t.state === 'ok' ? 'on' : t.state === 'error' ? 'bad' : 'busy'}">
          ${t.state === 'ok' ? '完成' : t.state === 'error' ? '失败' : '进行中'}</span>
      </div>
      <pre>${esc(t.tail || '等待输出…')}</pre>
      ${t.state === 'running' ? '<div class="progress"><i></i></div>' : ''}
    </div>`).join('');
}

async function pollTask(id) {
  const iv = setInterval(async () => {
    try {
      const t = await api('/tasks/' + encodeURIComponent(id));
      if (S.tab === 'tasks') { await loadTasks(); }
      if (t.state !== 'running') {
        clearInterval(iv);
        toast(t.state === 'ok' ? '任务完成: ' + t.label : '任务失败: ' + t.label,
              t.state === 'ok' ? 'ok' : 'bad');
        await loadInstances(true);
        await reloadInfo();
        render();
      }
    } catch (e) { clearInterval(iv); }
  }, 1200);
}

/* 等一个后台任务跑完再继续（导出/安装/换版本都靠它，失败时抛错给调用方 toast） */
async function waitTask(id) {
  for (let i = 0; i < 2400; i++) {
    let t = null;
    try { t = await api('/tasks/' + encodeURIComponent(id)); } catch (e) { return null; }
    if (!t || t.state !== 'running') {
      await loadInstances(true);
      if (t && t.state === 'error') throw new Error(t.tail || t.error || '任务失败');
      return t;
    }
    await new Promise((r) => setTimeout(r, 800));
  }
  throw new Error('任务超时（30 分钟）');
}

/* ------------------------------------------------------------ 危险操作 */
function openDanger() {
  openModal(`
    <h2>${esc(S.info.name)}</h2>
    <div class="sub">这些操作不可撤销，请确认。</div>
    <div style="display:flex;flex-direction:column;gap:10px">
      <button class="btn bad block" onclick="removeInstance(true)">移除这个服务器（保留世界和 mod 文件）</button>
      <button class="btn bad block" onclick="removeInstance(false)">连同所有文件一起删除</button>
    </div>
    <div class="foot"><button class="btn ghost" onclick="closeModal()">关闭</button></div>`);
}

async function removeInstance(keep) {
  const name = S.name;
  const sure = prompt('要把 ' + name + ' 删除吗？输入实例名确认:' + (keep ? '（保留文件）' : '（会删文件！）'));
  if (sure !== name) return toast('名字不对，已取消', 'bad');
  try {
    await api('/instances/' + encodeURIComponent(name) + '?keep_files=' + (keep ? 1 : 0), { method: 'DELETE' });
    toast('已删除 ' + name, 'ok');
    closeModal();
    S.name = null; S.info = null;
    await loadInstances(true);
    if (S.list.length) select(S.list[0].name); else render();
  } catch (e) { toast(e.message, 'bad'); }
}

/* ------------------------------------------------------------ 弹窗 */
function openModal(html) { $('#modal').innerHTML = html; $('#mask').classList.add('show'); }
function closeModal() { $('#mask').classList.remove('show'); }
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

/* ------------------------------------------------------------ 定时器 */
// 一个 1 秒的"心跳"就够：指标、日志、列表刷新都挂在这上面，
// 用计数器错开频率，避免开一堆 setInterval（浏览器对每个定时器都要调度）。
// ?static=1 关掉心跳并做一次取数：给截图 / 无交互展示用（Chrome 的
// --virtual-time-budget 遇到持续轮询会一直不收敛，截不出图）。
const STATIC = /(?:^|[?&])static=1(?:&|$)/.test(location.search);
let tick = 0;
function resetTimer() {
  if (STATIC || S.timer) return;
  S.timer = setInterval(async () => {
    tick++;
    if (document.hidden) return;
    if (S.tab === 'console' || S.tab === 'players') await pollStats();
    if (S.tab === 'console') await pollLog();
    if (S.tab === 'host' && tick % 5 === 1) await loadHost();
    if (tick % 5 === 0) { await loadInstances(true); await loadSystem(); paintHomeStats(); }
    if (tick % 5 === 3 && S.tab === 'players') { await loadPlayers(); }
  }, 1000);
}

/* ------------------------------------------------------------ 启动 */
const TABS = ['home', 'console', 'pack', 'worlds', 'players', 'plugins', 'tunnel', 'doctor', 'tools', 'host', 'settings', 'discover', 'tasks', 'info'];

/* ============================================================ 首页：落地页
   一块"大 UI 套小 UI"的入口：视差大图 → 主机现状 → 服务器卡（点进去就是那台
   服务器的小 UI）→ 能力磁贴（点一下切到对应页签）。
   动效取舍：只碰 transform / opacity（不碰 height、top，避免每帧重排），
   滚动回调合并进 requestAnimationFrame，4 核机器上滚也稳。 */

function homeOrbs(speed) {
  return `<div class="layers" data-speed="${speed}">
      <div class="orb o1"></div><div class="orb o2"></div><div class="orb o3"></div>
      <div class="gridveil"></div>
    </div>`;
}

/* 读条：首页里所有"比例"都用同一根条表达，滚到就长出来（二游官网那种交代感） */
function readBar(pct, color) {
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  return `<div class="readbar"><i style="width:${p.toFixed(1)}%;background:linear-gradient(90deg,${color},rgba(255,255,255,.8))"></i></div>`;
}

function homeStats() {
  const items = homeStatItems();
  return items.map((it, i) => `
    <div class="glass reveal" style="transition-delay:${i * 70}ms;padding:20px">
      <div class="zoom">
        <div style="font-size:11.5px;color:var(--dim2);letter-spacing:.04em">${it.k}</div>
        <div id="hv${i}" style="font-size:20px;font-weight:650;letter-spacing:-.015em;margin-top:5px">${esc(it.v)}</div>
        <div class="readbar"><i id="hb${i}" style="width:${Math.max(0, Math.min(100, it.pct || 0)).toFixed(1)}%;background:linear-gradient(90deg,${it.c},rgba(255,255,255,.8))"></i></div>
        <div style="font-size:11.5px;color:var(--dim2);margin-top:9px">${esc(it.sub)}</div>
      </div>
    </div>`).join('');
}

function homeStatItems() {
  const sys = S.sys || {};
  const cpu = sys.cpu_percent == null ? null : Number(sys.cpu_percent);
  const memPct = sys.mem_total_mb ? (sys.mem_used_mb / sys.mem_total_mb) * 100 : 0;
  const disk = sys.disk || {};
  const diskPct = disk.total ? (disk.used / disk.total) * 100 : 0;
  return [
    { k: 'CPU', v: cpu == null ? '—' : cpu.toFixed(0) + '%', pct: cpu || 0,
      sub: (sys.cpu_count || '?') + ' 线程整机', c: 'var(--acc2)' },
    { k: '内存', v: hbytes(sys.mem_used_mb) + ' / ' + hbytes(sys.mem_total_mb), pct: memPct,
      sub: '整机已用', c: 'var(--acc)' },
    { k: '磁盘', v: hbytes((disk.free || 0) / 1048576) + ' 可用', pct: diskPct,
      sub: '总容量 ' + hbytes((disk.total || 0) / 1048576), c: 'var(--gold)' },
  ];
}

/* 心跳里就地更新首页数字：不重绘整页（重绘会把滚动位置弹回顶部） */
function paintHomeStats() {
  if (S.tab !== 'home') return;
  homeStatItems().forEach((it, i) => {
    const v = document.getElementById('hv' + i);
    if (v) v.textContent = it.v;
    const b = document.getElementById('hb' + i);
    if (b) b.style.width = Math.max(0, Math.min(100, it.pct || 0)).toFixed(1) + '%';
  });
}

function homeServers() {
  const list = S.list || [];
  if (!list.length) {
    return `<div class="glass" style="text-align:center;padding:38px;grid-column:1/-1">
      <div style="font-size:14.5px">还没有服务器</div>
      <div style="font-size:12px;color:var(--dim2);margin-top:6px">先装一个整合包，或者开一个纯净 Paper 端。</div>
      <div class="hero-acts" style="margin-top:18px">
        <button class="btn primary" onclick="openInstaller()">＋ 装整合包</button>
        <button class="btn" onclick="openVanilla()">开纯净端</button>
      </div></div>`;
  }
  return list.map((i, idx) => {
    const on = !!i.running;
    const initial = (i.name || '?').trim().charAt(0).toUpperCase();
    const hue = INST_HUES[idx % INST_HUES.length];
    return `<div class="glass srvcard" style="--c:${hue};padding:20px;transition-delay:${idx * 60}ms" onclick="enterServer('${esc(i.name)}')">
      <div class="glow"></div>
      <div class="zoom">
        <div class="s-top">
          <div class="s-ico" style="display:grid;place-items:center;font-weight:700;color:${hue};font-size:16px;border-color:color-mix(in srgb,${hue} 45%,transparent)">${esc(initial)}</div>
          <div style="min-width:0;flex:1">
            <div class="s-nm">${esc(i.name)}</div>
            <div class="s-meta">${esc(i.loaders || '')} · MC ${esc(i.minecraft || '?')}</div>
          </div>
          <span class="pill ${on ? 'on' : 'off'}">${on ? '运行中' : '已停止'}</span>
        </div>
        <div class="s-row">
          <div class="s-kv">内存<b>${esc(i.memory || '—')}</b></div>
          <div class="s-kv">端口<b>${esc(String(i.port || '—'))}</b></div>
          <div class="s-kv">${on && i.pid ? 'PID<b>' + esc(String(i.pid)) + '</b>' : '状态<b>' + (on ? '在线' : '空闲') + '</b>'}</div>
        </div>
        <div style="font-size:11.5px;color:#c4b5fd;margin-top:16px">进入控制台 →</div>
      </div>
    </div>`;
  }).join('');
}

const HOME_TILES = [
  ['host', '⏱', '托管', '崩了自己起、到点自己备份、重启前先公告'],
  ['plugins', '🧩', '插件商城', '两万多个插件，按服务端版本筛，点一下装上'],
  ['worlds', '🗺', '地图互转', '服务端世界 ⇄ 单机存档，一键打包带走'],
  ['pack', '📦', '整合包', '当前模组清单、每个 mod 的主页、一键更新'],
  ['tools', '📊', '诊断工具', '磁盘去哪了、端口被谁占、日志里搜东西'],
  ['discover', '🔍', '找整合包', '只列服务端能装的，不让你装完开不起来'],
];

function renderHome() {
  const list = S.list || [];
  const on = list.filter((x) => x.running).length;
  const sys = S.sys || {};
  const first = list.length ? list[0].name : '';
  $('#body').innerHTML = `
  <section class="hero" id="hero">
    ${homeOrbs(0.16)}
    <div class="hero-in">
      <span class="kicker">● 面板在线 · ${on} 台在跑${sys.host ? ' · ' + esc(sys.host) : ''}</span>
      <h2>把开服这件事<br>变成点几下</h2>
      <p>Modrinth 一键装整合包、进程崩了自动拉起、到点自动备份、世界一键搬进单机存档。
         不用背命令，也不用在论坛里翻半天配置文件。</p>
      <div class="hero-acts">
        <button class="btn primary big glow" onclick="scrollToAct('act-servers')">看看我的服务器 ↓</button>
        <button class="btn big" onclick="openInstaller()">＋ 装一个整合包</button>
        ${first ? `<button class="btn big ghost" onclick="enterServer('${esc(first)}')">直接进控制台</button>` : ''}
      </div>
    </div>
    <div class="scrollhint"><i></i>向下滚动</div>
  </section>

  <section class="act hwrap" id="act-host">
    <div class="h2row"><h3>这台机器现在</h3><small>整机口径，跟着下面的控制台一起刷新</small></div>
    <div class="g3">${homeStats()}</div>
  </section>

  <section class="act hwrap" id="act-servers">
    <div class="h2row"><h3>我的服务器</h3><small>点卡片进入它自己的控制台</small></div>
    <div class="g3">${homeServers()}</div>
  </section>

  <section class="act hwrap" id="act-skills">
    <div class="h2row"><h3>面板能替你干什么</h3><small>点一下直接跳过去</small></div>
    <div class="tiles">${HOME_TILES.map(([k, ic, tn, td], i) => `
      <div class="glass tile reveal" style="transition-delay:${i * 50}ms" onclick="switchTab('${k}')">
        <div class="zoom">
          <div class="ic">${ic}</div>
          <div class="tn">${tn}</div>
          <div class="td">${td}</div>
        </div>
      </div>`).join('')}</div>
  </section>

  <div class="hfoot">mcauto · 守护进程${on ? '在跑' : '待命'} · <b>所有数据只在本机</b>，不上传服务器信息</div>`;
}

async function enterServer(name) {
  await select(name);
  switchTab('console');
}

/* 滚到首页的某一段（用容器自己的滚动量算，getBoundingClientRect 不受 offsetParent 影响） */
function scrollToAct(id) {
  const el = document.getElementById(id);
  const box = document.getElementById('body');
  if (!el || !box) return;
  const delta = el.getBoundingClientRect().top - box.getBoundingClientRect().top;
  box.scrollTo({ top: box.scrollTop + delta - 6, behavior: 'smooth' });
}

/* ------------------------------------------------------------ 视差与缩放
   #body 才是滚动容器（侧栏和顶栏不动），所以监听它而不是 window。 */
let _pxBusy = false;
function initParallax() {
  const box = document.getElementById('body');
  if (!box || box.dataset.px === '1') return;
  box.dataset.px = '1';
  box.addEventListener('scroll', onPxScroll, { passive: true });
  window.addEventListener('resize', onPxScroll);
  onPxScroll();
}

function onPxScroll() {
  if (_pxBusy) return;
  _pxBusy = true;
  requestAnimationFrame(() => { _pxBusy = false; applyParallax(); });
}

function applyParallax() {
  const box = document.getElementById('body');
  if (!box) return;
  const vh = box.clientHeight || 800;
  const max = Math.max(1, box.scrollHeight - vh);
  const prog = Math.max(0, Math.min(1, box.scrollTop / max));
  // 顶部整页读条：滚到哪读到哪
  const fill = document.getElementById('scrollfill');
  if (fill) fill.style.width = (prog * 100).toFixed(1) + '%';
  if (S.tab !== 'home') return;
  const br = box.getBoundingClientRect();
  $$('[data-speed]', box).forEach((n) => {
    const sp = parseFloat(n.dataset.speed) || 0;
    const r = n.getBoundingClientRect();
    const rel = (r.top - br.top) + r.height / 2 - vh / 2;
    n.style.transform = 'translate3d(0,' + (-rel * sp).toFixed(1) + 'px,0)';
  });
  // 卡片随滚动放大：到视口正中最大，往两头缩回去
  $$('.zoom', box).forEach((n) => {
    const r = n.getBoundingClientRect();
    const c = Math.abs((r.top - br.top) + r.height / 2 - vh / 2) / vh;
    const k = Math.min(1, c);
    const s = Math.max(0.93, Math.min(1.05, 1.05 - k * 0.34));
    n.style.transform = 'scale(' + s.toFixed(3) + ')';
  });
}

/* ------------------------------------------------------------ 启动读条 */
function bootStep(pct, text) {
  const bar = document.getElementById('bootbar');
  const num = document.getElementById('bootpct');
  const st = document.getElementById('bootstat');
  if (bar) bar.style.width = pct + '%';
  if (num) num.textContent = Math.round(pct) + '%';
  if (st && text) st.textContent = text;
}

function bootHide() {
  const el = document.getElementById('boot');
  if (el) el.classList.add('gone');
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));


async function boot() {
  document.body.classList.toggle('lite', S.lite);
  window.addEventListener('scroll', onScroll, { passive: true });
  initParallax();
  initSide();
  initTheme();
  // 读条只在真实打开时放；截图用的 static=1 默认跳过（想看就加 &boot=1）
  const wantBoot = /(?:^|[?&])boot=1(?:&|$)/.test(location.search);
  const hasBoot = !!document.getElementById('boot') && (!STATIC || wantBoot);
  // 不放读条时必须主动把遮罩收掉：它盖在最上层，不隐藏整页都是它
  if (!hasBoot) bootHide();
  if (hasBoot) {
    bootStep(10, '正在唤醒守护进程…');
    await sleep(150);
  }
  await loadSystem();
  if (hasBoot) { bootStep(40, '读取主机指标…'); await sleep(160); }
  await loadInstances();
  if (hasBoot) { bootStep(68, '扫描服务器列表…'); await sleep(140); }
  // 地址形如 #实例名/页签，页签可省；也接受 ?tab=页签 与 ?name=实例名
  const qs = new URLSearchParams(location.search);
  const raw = decodeURIComponent((location.hash || '').replace('#', ''));
  const parts = raw.split('/');
  const want = qs.get('name') || parts[0];
  const wantTab = qs.get('tab') || parts[1];
  if (qs.get('trace')) {
    // ?trace=1：只在排查时用，把判定结果摊在标题上（不写文件、不打后端日志）
    document.title = 'TRACE want=' + want + ' tab=' + wantTab
      + ' n=' + S.list.length
      + ' names=' + S.list.map((i) => i.name).join(',')
      + ' match=' + (S.list.some((i) => i.name === want) ? 'y' : 'n')
      + ' S.name=' + S.name + ' S.tab=' + S.tab;
  }
  if (want && want !== 'home' && S.list.some(i => i.name === want)) {
    await select(want);
    if (wantTab && TABS.includes(wantTab)) switchTab(wantTab);
  } else {
    // 没指定就停在首页：落地页是入口，不是"未选择服务器"这种空状态
    S.tab = 'home';
    renderTop();
    render();
    if (hasBoot) { bootStep(86, '检查托管与备份…'); }
    try { await loadHost(); } catch (e) { /* 托管没起来不该挡住整个面板 */ }
  }
  // 静态模式故意不收起读条：截图/演示时要能看到它停在某个百分比
  if (hasBoot && !STATIC) { bootStep(100, '就绪'); await sleep(260); bootHide(); }
  if (STATIC) {
    // 静态模式：只取一次数，把界面填满就停。
    // 实时负载图需要几帧才有走势，这里补采几帧（仅截图/投屏用，不影响正常运行）
    if (wantBoot) bootStep(72, '正在统计…');
    // 整机 CPU 要两次采样才有值（第一次只是记基准），所以这里采两遍
    await loadSystem();
    await sleep(220);
    await loadSystem();
    for (let i = 0; i < 6; i++) { await pollStats(); await new Promise((r) => setTimeout(r, 220)); }
    if (S.tab === 'console') await pollLog(true);
    if (S.tab === 'pack') { await loadMods(); }
    if (S.tab === 'players') await loadPlayers();
    if (S.tab === 'tasks') await loadTasks();
    if (S.tab === 'tools') await loadTools();
    if (S.tab === 'settings' && !S.props) await loadProps();
    if (S.tab === 'host') { await loadHost(); await loadBackups(); }
    if (S.tab === 'worlds') await loadWorlds();
    if (S.tab === 'plugins') { await loadPlugins(); await loadRecommend(); await loadPluginMarket(); }
    if (S.tab === 'tunnel') await loadTunnel();
    if (S.tab === 'doctor') await loadDoctor();
    // ?themepick=1：静态模式下把配色面板直接打开（文档截图用）
    if (qs.get('themepick')) openTheme();
    revealAll();
    applyParallax();
    paintHomeStats();
    // ?scroll=像素：静态模式下先滚到位再截图（文档与验收用，正常打开不会带这个参数）
    const sc = Number(qs.get('scroll') || 0);
    if (sc > 0) {
      const box = document.getElementById('body');
      if (box) { box.scrollTop = sc; revealAll(); applyParallax(); }
    }
    if (qs.get('trace')) document.title = document.title.split(' | after=')[0] + ' | after=' + S.tab + '/' + S.name;
    return;
  }
  resetTimer();
}
boot();
"""
