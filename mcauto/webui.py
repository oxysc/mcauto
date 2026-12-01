"""网页面板的前端资源（纯内联，零 CDN、零构建步骤）。

单独一个模块只为一件事：让 ``web.py`` 专注在后端路由上。把 2000 行
CSS/HTML 塞在路由文件里，改一个颜色要翻过一堆 ``@app.get``。

设计取向（为什么长这样）:

* **不引任何前端框架/CDN**。面板默认只监听 127.0.0.1、可能跑在没有外网的
  VPS 上，一个 ``<script src="https://unpkg.com/...">`` 就是白屏。
* **图表自己画**。CPU/内存的折线是 ``<canvas>`` 上几十行手写折线，环形
  指标是 ``conic-gradient``——比引 Chart.js（200 KB）快得多，也省得为一个
  sparkline 付带宽。
* **深色 + 分层**。这玩意儿多半是夜里开着看日志的，浅色主题刺眼。层次靠
  "背景极光 → 面板 → 卡片"三层来分，不靠加粗边框。
* **信息密度优先**。运维要看的是"起来了没、多少内存、TPS 正常吗、谁在线"，
  所以第一屏就给，不藏在二级页面；卡片高度不写死，让一行能塞下三到四个。
* **一屏能看懂**。每张卡只回答一个问题，标题就写成那个问题（"磁盘都去哪了"
  而不是"磁盘统计"）——这是 2026-11-30 那轮被用户说"不够人体工学"之后
  的改法：先摆问题，再摆数字。
"""

CSS = r"""
/* ===== 由 mcauto/shared/theme.json 生成（勿手改）===== */
/* 与原生客户端的配色/尺寸同源；后续把旧的 --accent 等替换成 --p-* 即可完成统一 */
:root{
  --p-bg-top:#0a0b14;
  --p-bg-bottom:#060710;
  --p-accent:#a78bfa;
  --p-accent2:#22d3ee;
  --p-glass-alpha:0.045;
  --p-metal-1:#7c5cff;
  --p-metal-2:#c4b5fd;
  --p-metal-3:#22d3ee;
  --p-sidebar-w:236px;
  --p-sidebar-strip:22px;
  --p-rail-w:134px;
  --p-rail-strip:22px;
  --p-content-pad:18px;
  --p-radius-sm:6px;
  --p-radius-md:8px;
  --p-radius-lg:12px;
}
/* 六个调色板 = 原生客户端「配色」页那六个，名字、色值一一对应。
   JS 把 document.documentElement.dataset.pal 设成下面的 id。 */
:root[data-pal="mirror"]{        /* 镜面 */
  --p-bg-top:#0c0d10;
  --p-bg-bottom:#05060a;
  --p-accent:#c9d3e0;
  --p-accent2:#7e8ca3;
  --p-glass-alpha:0.045;
  --p-metal-1:#5a6472;
  --p-metal-2:#edf2f8;
  --p-metal-3:#808c9e;
}
:root[data-pal="aurora"]{        /* 极光 */
  --p-bg-top:#0a0b14;
  --p-bg-bottom:#060710;
  --p-accent:#a78bfa;
  --p-accent2:#22d3ee;
  --p-glass-alpha:0.045;
  --p-metal-1:#7c5cff;
  --p-metal-2:#c4b5fd;
  --p-metal-3:#22d3ee;
}
:root[data-pal="sakura"]{       /* 樱雾 */
  --p-bg-top:#120b12;
  --p-bg-bottom:#0a070c;
  --p-accent:#f9a8d4;
  --p-accent2:#fdba74;
  --p-glass-alpha:0.05;
  --p-metal-1:#b06a8e;
  --p-metal-2:#ffd9ec;
  --p-metal-3:#f4a7c3;
}
:root[data-pal="forest"]{       /* 森野 */
  --p-bg-top:#08120e;
  --p-bg-bottom:#050a08;
  --p-accent:#6ee7b7;
  --p-accent2:#a3e635;
  --p-glass-alpha:0.045;
  --p-metal-1:#2f7d5c;
  --p-metal-2:#c7f9dc;
  --p-metal-3:#7bc47f;
}
:root[data-pal="ember"]{        /* 琥珀 */
  --p-bg-top:#120d07;
  --p-bg-bottom:#0a0704;
  --p-accent:#f5b04b;
  --p-accent2:#f97316;
  --p-glass-alpha:0.05;
  --p-metal-1:#8a5a22;
  --p-metal-2:#ffe0a3;
  --p-metal-3:#e08b2e;
}
:root[data-pal="graphite"]{     /* 石墨 */
  --p-bg-top:#0e0e11;
  --p-bg-bottom:#08080a;
  --p-accent:#94a3b8;
  --p-accent2:#64748b;
  --p-glass-alpha:0.04;
  --p-metal-1:#3f4650;
  --p-metal-2:#b9c2ce;
  --p-metal-3:#6b7480;
}

:root{
  /* 全部派生自上面那组 --p-*（= mcauto/shared/theme.json = 客户端调色板）。
     H5 以前另有一套靛蓝底 + 大圆角 + 极光层，和客户端不是一回事；这里统一：
     底色用调色板的 bg，面板/边框用白色低透明度叠在底色上，圆角/间距照客户端 tok。 */
  --bg:var(--p-bg-top); --bg2:var(--p-bg-bottom);
  --panel:color-mix(in srgb,#fff 3%,var(--p-bg-top));
  --panel2:color-mix(in srgb,#fff 5.5%,var(--p-bg-top));
  --raise:color-mix(in srgb,#fff 8%,var(--p-bg-top));
  --line:rgba(255,255,255,.07); --line2:rgba(255,255,255,.11); --line3:rgba(255,255,255,.2);
  --text:#e9ebf1; --dim:#9ba1b0; --dim2:#6b7180;
  --acc:var(--p-accent); --acc2:var(--p-accent2);
  --acc3:color-mix(in srgb,var(--p-accent) 60%,var(--p-accent2));
  --ok:#34d399; --warn:#f2b544; --bad:#f4737f; --gold:#fbbf24;
  /* 圆角走客户端 tok::radius（6 / 8 / 12），间距走 tok::space（4 / 8 / 12 / 24） */
  --radius:var(--p-radius-lg); --radius2:var(--p-radius-md);
  --shadow:0 12px 32px rgba(0,0,0,.34);
  --glass:linear-gradient(180deg,rgba(255,255,255,.05),rgba(255,255,255,.015));
  --mono:ui-monospace,SFMono-Regular,"Cascadia Mono",Consolas,"Liberation Mono",monospace;
  /* 客户端没有大片极光，只留一丝色相，靠叠层拉开层次 */
  --aur1:color-mix(in srgb,var(--p-accent) 16%,transparent);
  --aur2:color-mix(in srgb,var(--p-accent2) 9%,transparent);
  --aur3:color-mix(in srgb,var(--p-accent) 6%,transparent);
  --bg-top:var(--p-bg-top); --bg-bottom:var(--p-bg-bottom);
}
*{box-sizing:border-box}
html,body{height:100%}
body{
  margin:0; color:var(--text);
  background:
    radial-gradient(1200px 620px at 6% -14%, var(--aur1), transparent 62%),
    radial-gradient(1000px 560px at 104% -8%, var(--aur2), transparent 58%),
    radial-gradient(820px 560px at 46% 116%, var(--aur3), transparent 62%),
    linear-gradient(180deg,var(--bg-top) 0%,var(--bg) 46%,var(--bg-bottom) 100%);
  font:14px/1.55 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased;
  background-attachment:fixed;
}
button,input,select,textarea{font:inherit;color:inherit}
a{color:var(--acc2);text-decoration:none}
a:hover{text-decoration:underline}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:#242c3c;border-radius:8px;border:2px solid transparent;background-clip:content-box}
::-webkit-scrollbar-thumb:hover{background:#313b50;background-clip:content-box}
::-webkit-scrollbar-track{background:transparent}

/* ---------------------------------------------------------------- 布局 */
#app{display:grid;grid-template-columns:268px 1fr;height:100vh;overflow:hidden}

/* 侧栏 */
.side{
  display:flex;flex-direction:column;gap:12px;padding:16px 12px;min-height:0;
  background:linear-gradient(180deg,rgba(17,22,31,.94),rgba(8,10,15,.96));
  border-right:1px solid var(--line);backdrop-filter:blur(10px);
}
.brand{display:flex;align-items:center;gap:10px;padding:2px 6px 4px}
.logo{
  width:36px;height:36px;border-radius:11px;flex:none;
  background:linear-gradient(135deg,var(--acc),var(--acc2));
  display:grid;place-items:center;font-size:18px;
  box-shadow:0 8px 22px rgba(139,92,246,.42), inset 0 1px 0 rgba(255,255,255,.28);
}
.brand h1{font-size:15px;margin:0;letter-spacing:.3px}
.brand small{display:block;color:var(--dim2);font-size:11px;font-weight:400}

.btn{
  border:1px solid var(--line2);background:var(--panel2);color:var(--text);
  padding:8px 12px;border-radius:10px;cursor:pointer;
  transition:.16s background,.16s border-color,.16s transform,.16s box-shadow;
  display:inline-flex;align-items:center;gap:6px;justify-content:center;
  white-space:nowrap;
}
.btn:hover{background:#1d2433;border-color:var(--line3)}
.btn:active{transform:translateY(1px)}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.primary{
  background:linear-gradient(135deg,var(--acc),color-mix(in srgb,var(--acc2) 70%,var(--acc)));
  border-color:transparent;font-weight:600;
  box-shadow:0 8px 22px color-mix(in srgb,var(--acc) 34%,transparent), inset 0 1px 0 rgba(255,255,255,.22);
}
.btn.primary:hover{filter:brightness(1.08);box-shadow:0 10px 26px rgba(139,92,246,.42)}
.btn.ok{background:rgba(45,212,167,.14);border-color:rgba(45,212,167,.35);color:#8ff0d3}
.btn.bad{background:rgba(255,95,109,.12);border-color:rgba(255,95,109,.32);color:#ffb0b6}
.btn.ghost{background:transparent}
.btn.sm{padding:5px 9px;border-radius:8px;font-size:12px}
.btn.xs{padding:3px 7px;border-radius:7px;font-size:11px}
.btn.block{width:100%}

.instlist{flex:1;overflow:auto;display:flex;flex-direction:column;gap:6px;min-height:0}
.inst{
  --c:#8b5cf6;
  text-align:left;padding:10px 11px;border-radius:var(--radius2);cursor:pointer;
  border:1px solid transparent;background:transparent;color:inherit;
  display:flex;flex-direction:column;gap:4px;transition:.14s;position:relative;overflow:hidden;
}
/* 每台服务器一个色调（--c 由 JS 按下标给），一排看过去不会糊成一片 */
.inst::after{
  content:'';position:absolute;left:0;top:8px;bottom:8px;width:2px;border-radius:2px;
  background:var(--c);opacity:.5;transition:.16s;
}
.inst:hover{background:#181c2b;border-color:var(--line2)}
.inst:hover::after{opacity:.9}
.inst.active{
  background:linear-gradient(135deg,color-mix(in srgb,var(--c) 20%,transparent),transparent 72%);
  border-color:color-mix(in srgb,var(--c) 55%,transparent);
  box-shadow:0 6px 22px color-mix(in srgb,var(--c) 22%,transparent);
}
.inst.active::after{opacity:1;box-shadow:0 0 12px var(--c)}
.inst .row{display:flex;align-items:center;gap:7px;min-width:0}
.inst .nm{font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.inst .sub{color:var(--dim2);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:7px;height:7px;border-radius:50%;flex:none;background:#4a5468}
.dot.on{background:var(--ok);box-shadow:0 0 0 3px rgba(45,212,167,.16)}
.dot.busy{background:var(--warn);box-shadow:0 0 0 3px rgba(247,185,85,.16)}
.empty{color:var(--dim2);font-size:12px;text-align:center;padding:26px 8px;line-height:1.7}

/* 侧栏底部系统条：三个小环 */
.sysbar{
  border-top:1px solid var(--line);padding-top:12px;display:flex;flex-direction:column;gap:8px;
  font-size:11.5px;color:var(--dim2);
}
.rings{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;text-align:center}
.rings .cell{display:flex;flex-direction:column;align-items:center;gap:3px}
.rings .cell span{font-size:10.5px;color:var(--dim2);letter-spacing:.2px}
.ring{
  --p:0; --c:var(--acc);
  width:52px;height:52px;border-radius:50%;position:relative;flex:none;
  background:conic-gradient(var(--c) calc(var(--p) * 1%), #1a2130 0);
  display:grid;place-items:center;
  transition:--p .4s linear;
}
.ring:before{content:"";position:absolute;inset:6px;border-radius:50%;background:#0b0e15}
.ring b{position:relative;font-size:12px;font-weight:650;font-variant-numeric:tabular-nums;letter-spacing:-.2px}
.ring b i{font-style:normal;font-size:8.5px;color:var(--dim2);margin-left:1px}
.ring.lg{width:64px;height:64px}
.ring.lg b{font-size:14px}
.sysbar .host{display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:var(--dim2);padding:0 2px}
.sysbar .host b{color:var(--dim);font-weight:500}

/* 主区 */
main{display:flex;flex-direction:column;min-width:0;min-height:0}
.topbar{
  display:flex;align-items:center;gap:12px;padding:12px 20px;
  border-bottom:1px solid var(--line);background:rgba(12,15,22,.66);backdrop-filter:blur(10px);
  min-height:64px;
}
.topbar .title{font-size:16.5px;font-weight:680;letter-spacing:.2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.topbar .meta{color:var(--dim2);font-size:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:2px}
.topbar .grow{flex:1;min-width:0}
.pill{
  display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;
  font-size:12px;font-weight:600;border:1px solid transparent;white-space:nowrap;
}
.pill.on{background:rgba(45,212,167,.13);color:#7ff0cf;border-color:rgba(45,212,167,.3)}
.pill.off{background:rgba(152,162,184,.1);color:var(--dim);border-color:var(--line2)}
.pill.busy{background:rgba(247,185,85,.13);color:#ffd08a;border-color:rgba(247,185,85,.32)}
.pill.bad{background:rgba(255,95,109,.12);color:#ffb0b6;border-color:rgba(255,95,109,.3)}

.body{flex:1;overflow:auto;padding:16px 20px 30px;min-height:0}
.tabs{display:flex;gap:2px;padding:0 16px;border-bottom:1px solid var(--line);flex:none;overflow-x:auto}
.tab{
  padding:11px 13px;border:none;background:none;color:var(--dim);cursor:pointer;
  border-bottom:2px solid transparent;font-size:13px;transition:.15s;white-space:nowrap;
}
.tab:hover{color:var(--text)}
.tab.active{color:var(--text);border-bottom-color:var(--acc);text-shadow:0 0 18px rgba(139,92,246,.5)}

/* 卡片 */
.grid{display:grid;gap:12px}
.card{
  background:linear-gradient(180deg,var(--panel),var(--bg2));
  border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px;
  box-shadow:0 1px 0 rgba(255,255,255,.025) inset, 0 10px 30px rgba(0,0,0,.18);
  min-width:0;
}
.card h3{margin:0 0 10px;font-size:12.5px;font-weight:650;color:var(--dim);letter-spacing:.5px;text-transform:uppercase;display:flex;align-items:center;gap:8px}
.card h3 .hint{text-transform:none;letter-spacing:0;color:var(--dim2);font-weight:400;margin-left:auto;font-size:11.5px}
.card.pad0{padding:0;overflow:hidden}

/* 指标卡（控制台顶部那一排） */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:10px;margin-bottom:12px}
.stat{
  background:linear-gradient(180deg,var(--panel),var(--bg2));border:1px solid var(--line);
  border-radius:14px;padding:12px 14px;position:relative;overflow:hidden;min-height:78px;
  display:flex;align-items:center;gap:12px;
}
.stat .txt{min-width:0;flex:1}
.stat .lab{font-size:11px;color:var(--dim2);letter-spacing:.3px;margin-bottom:2px}
.stat .val{font-size:22px;font-weight:680;font-variant-numeric:tabular-nums;letter-spacing:-.4px;line-height:1.15}
.stat .val small{font-size:11px;color:var(--dim2);font-weight:400;margin-left:3px}
.stat .sub{font-size:10.5px;color:var(--dim2);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.stat canvas{position:absolute;left:0;right:0;bottom:0;width:100%;height:28px;opacity:.5}
.stat.warn .val{color:var(--warn)} .stat.bad .val{color:var(--bad)}

/* 控制台 */
.console{display:flex;flex-direction:column;gap:10px;height:calc(100vh - 268px);min-height:340px}
.term{
  flex:1;overflow:auto;background:#06080d;border:1px solid var(--line);border-radius:var(--radius2);
  padding:12px 14px;font:12.5px/1.62 var(--mono);white-space:pre-wrap;word-break:break-all;
}
.term .l{display:block}
.term .l.err{color:#ff8d97}
.term .l.warn{color:#ffcf8a}
.term .l.sys{color:var(--acc2)}
.cmdbar{display:flex;gap:8px}
.cmdbar input{
  flex:1;background:#0b0f16;border:1px solid var(--line2);border-radius:10px;
  padding:11px 13px;font-family:var(--mono);font-size:13px;outline:none;
}
.cmdbar input:focus{border-color:var(--acc);box-shadow:0 0 0 3px rgba(139,92,246,.16)}

/* 表单 */
.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px 16px}
.field{display:flex;flex-direction:column;gap:5px;min-width:0}
.field label{font-size:12px;color:var(--dim);display:flex;align-items:center;gap:6px}
.field .tip{font-size:11px;color:var(--dim2);line-height:1.5}
.field input[type=text],.field input[type=number],.field select,.field textarea{
  background:var(--bg);border:1px solid var(--line2);border-radius:9px;padding:8px 11px;outline:none;
  width:100%;transition:.15s;
}
/* 不在 .field 里的裸控件也要跟主题走：穿透参数表、日志搜索框都是直接生成 input */
input,select,textarea{font:inherit;color:var(--text)}
input:not([type=checkbox]):not([type=radio]),select,textarea{
  background:var(--bg);border:1px solid var(--line2);border-radius:9px;padding:8px 11px;outline:none;
  width:100%;transition:.15s;
}
input:not([type=checkbox]):not([type=radio]):focus,select:focus,textarea:focus{
  border-color:var(--acc);box-shadow:0 0 0 3px color-mix(in srgb,var(--acc) 18%,transparent);
}
input::placeholder,textarea::placeholder{color:var(--dim2)}
.field input:focus,.field select:focus,.field textarea:focus{
  border-color:var(--acc);box-shadow:0 0 0 3px rgba(139,92,246,.15);
}
.field.wide{grid-column:1/-1}
.switch{display:flex;align-items:center;gap:9px;cursor:pointer;user-select:none}
.switch input{appearance:none;width:38px;height:21px;border-radius:99px;background:#232a38;
  position:relative;cursor:pointer;transition:.18s;flex:none;border:1px solid var(--line2);margin:0}
.switch input:checked{background:linear-gradient(135deg,var(--acc),#5b8cff);border-color:transparent}
.switch input:after{content:"";position:absolute;top:2px;left:2px;width:15px;height:15px;border-radius:50%;
  background:#fff;transition:.18s;box-shadow:0 1px 3px rgba(0,0,0,.4)}
.switch input:checked:after{left:19px}
fieldset{border:1px solid var(--line);border-radius:var(--radius2);padding:12px 14px 14px;margin:0 0 12px}
legend{padding:0 7px;font-size:12px;color:var(--acc2);font-weight:600;letter-spacing:.3px}

/* 表格 */
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
th{color:var(--dim2);font-size:11px;font-weight:600;letter-spacing:.4px;text-transform:uppercase}
tr:last-child td{border-bottom:none}
tbody tr:hover{background:rgba(255,255,255,.02)}
td.mono,.mono{font-family:var(--mono);font-size:12px}
.right{text-align:right}

/* 发现/安装 */
.packs{display:grid;grid-template-columns:repeat(auto-fill,minmax(258px,1fr));gap:12px}
.pack{
  display:flex;gap:11px;padding:12px;border:1px solid var(--line);border-radius:var(--radius2);
  background:linear-gradient(180deg,var(--panel),var(--bg2));cursor:pointer;transition:.15s;
}
.pack:hover{border-color:rgba(139,92,246,.5);transform:translateY(-1px)}
.pack img{width:46px;height:46px;border-radius:9px;background:#1b2130;flex:none;object-fit:cover}
.pack .info{min-width:0;display:flex;flex-direction:column;gap:3px}
.pack .t{font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pack .d{color:var(--dim2);font-size:11.5px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pack .m{color:var(--dim2);font-size:11px;display:flex;gap:8px;flex-wrap:wrap}
.pack-ph{
  width:46px;height:46px;border-radius:9px;flex:none;background:#1b2130;
  display:flex;align-items:center;justify-content:center;
  font-size:12px;font-weight:700;color:var(--dim2);letter-spacing:.5px;
}
.tag{
  font-size:10.5px;padding:1px 7px;border-radius:999px;background:#1b2130;
  border:1px solid var(--line2);color:var(--dim);
}
.tag.ok{background:rgba(45,212,167,.12);border-color:rgba(45,212,167,.3);color:#8ff0d3}
.tag.no{background:rgba(255,95,109,.1);border-color:rgba(255,95,109,.28);color:#ffb0b6}
.tag.acc{background:rgba(139,92,246,.14);border-color:rgba(139,92,246,.36);color:#c9b6ff}
.tag.gold{background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.34);color:#ffdb8a}

/* 整合包页：头部横幅 */
.hero{
  display:flex;gap:16px;align-items:flex-start;padding:16px 18px;border-radius:var(--radius);
  border:1px solid var(--line);margin-bottom:12px;position:relative;overflow:hidden;
  background:
    radial-gradient(600px 200px at 0% 0%, rgba(139,92,246,.18), transparent 70%),
    linear-gradient(180deg,var(--panel),var(--bg2));
}
.hero img.icon,.hero .icon-ph{
  width:84px;height:84px;border-radius:16px;flex:none;object-fit:cover;
  background:#1b2130;box-shadow:0 10px 26px rgba(0,0,0,.45);
}
.hero .icon-ph{display:grid;place-items:center;font-size:22px;font-weight:700;color:var(--dim2)}
.hero .h-main{flex:1;min-width:0}
.hero .h-title{font-size:20px;font-weight:700;letter-spacing:.2px;margin:0 0 4px;display:flex;gap:9px;align-items:center;flex-wrap:wrap}
.hero .h-desc{color:var(--dim);font-size:12.5px;line-height:1.6;max-width:80ch;margin:2px 0 10px}
.hero .chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}
.hero .h-acts{display:flex;gap:8px;flex-wrap:wrap}
.hero .h-stats{display:flex;gap:18px;flex-wrap:wrap;margin-top:10px}
.hero .h-stats div{font-size:11px;color:var(--dim2)}
.hero .h-stats b{display:block;font-size:15px;color:var(--text);font-variant-numeric:tabular-nums;font-weight:650}

/* 模组卡片 */
.mods{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:10px}
.mod{
  display:flex;gap:11px;padding:11px 12px;border:1px solid var(--line);border-radius:var(--radius2);
  background:linear-gradient(180deg,var(--panel),var(--bg2));transition:.15s;min-width:0;
}
.mod:hover{border-color:var(--line3);transform:translateY(-1px)}
.mod.off{opacity:.52}
.mod img,.mod .icon-ph{
  width:42px;height:42px;border-radius:10px;flex:none;object-fit:cover;background:#1b2130;
}
.mod .icon-ph{display:grid;place-items:center;font-weight:700;font-size:14px;color:var(--dim2)}
.mod .m-main{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}
.mod .m-top{display:flex;align-items:center;gap:6px;min-width:0}
.mod .m-nm{font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mod .m-ver{font:11px var(--mono);color:var(--dim2);flex:none}
.mod .m-desc{color:var(--dim2);font-size:11.5px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.mod .m-foot{display:flex;align-items:center;gap:8px;font-size:11px;color:var(--dim2);margin-top:2px}
.mod .m-foot .sp{flex:1}
.mod .m-foot a{font-size:11px}
/* 体检：一条一条列出来，颜色只表示严重程度 */
.dtop{display:grid;grid-template-columns:auto 1fr auto;gap:16px;align-items:center;
  border:1px solid var(--line2);border-radius:18px;padding:16px 18px;background:var(--panel2)}
.dscore{width:78px;height:78px;border-radius:50%;display:grid;place-items:center;flex:none;
  background:conic-gradient(var(--c,var(--acc)) calc(var(--p) * 1%),#141a26 0);position:relative}
.dscore::before{content:'';position:absolute;inset:7px;border-radius:50%;background:var(--panel)}
.dscore b{position:relative;font-size:20px;font-weight:800;display:flex;align-items:baseline;gap:1px}
.dscore i{position:relative;font-style:normal;font-size:9px;color:var(--dim2)}
.dsum{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:6px}
.dg{display:flex;flex-direction:column;gap:8px}
.ditem{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:12px;
  border:1px solid var(--line);background:var(--panel);transition:.15s}
.ditem:hover{border-color:var(--line3)}
.ditem .dt{flex:1;min-width:0}
.ditem .dn{font-size:12.8px;font-weight:600;line-height:1.5}
.ditem .dd{font-size:11.5px;color:var(--dim2);line-height:1.6;margin-top:3px;white-space:pre-line}
.ditem .df{font-size:11.5px;color:var(--dim);line-height:1.6;margin-top:4px}
.ditem .df b{color:var(--acc2);font-weight:400}
.dot-lv{width:9px;height:9px;border-radius:50%;flex:none;margin-top:6px}
.lv-error .dot-lv{background:#ff5f6d;box-shadow:0 0 10px #ff5f6d}
.lv-warn  .dot-lv{background:#fbbf24;box-shadow:0 0 10px #fbbf24}
.lv-info  .dot-lv{background:#38bdf8;box-shadow:0 0 10px #38bdf8}
.lv-ok    .dot-lv{background:#2dd4a7}
.lv-error{border-color:color-mix(in srgb, #ff5f6d 40%, var(--line))}
.lv-warn{border-color:color-mix(in srgb, #fbbf24 32%, var(--line))}
.ditem .dact{flex:none;display:flex;gap:6px;align-items:center}


.m-ico{width:38px;height:38px;border-radius:9px;object-fit:cover;flex:none;background:#0b0f16;border:1px solid var(--line)}
.tag{white-space:nowrap}
.searchrow{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)}
/* 文件选择框是浏览器原生控件，不染一下在深色页面上像贴了张白纸 */
input[type=file]{color:var(--dim2);font-size:12px;max-width:100%}
input[type=file]::file-selector-button{background:#1a2130;color:#d7dbe8;border:1px solid var(--line2);
  border-radius:8px;padding:6px 10px;margin-right:8px;cursor:pointer;font-size:12px}
input[type=file]::file-selector-button:hover{background:#222a3d;color:#fff}

/* 工具页 */
.bars{display:flex;flex-direction:column;gap:7px}
.bar{display:grid;grid-template-columns:88px 1fr 82px;gap:9px;align-items:center;font-size:12px}
.bar .n{color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar .track{height:8px;border-radius:99px;background:#161d29;overflow:hidden}
.bar .track i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--acc),var(--acc2))}
.bar .v{text-align:right;color:var(--dim2);font-variant-numeric:tabular-nums;font-size:11.5px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.stat-mini{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px}
.stat-mini div{font-size:11px;color:var(--dim2)}
.stat-mini b{display:block;font-size:16px;color:var(--text);font-variant-numeric:tabular-nums;font-weight:650}

/* 任务 */
.task{border:1px solid var(--line);border-radius:var(--radius2);padding:11px 13px;margin-bottom:9px;background:var(--panel)}
.task .h{display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:6px}
.task .n{font-weight:600;font-size:13px}
.task pre{
  margin:0;max-height:170px;overflow:auto;font:11.5px/1.55 var(--mono);color:var(--dim);
  white-space:pre-wrap;word-break:break-all;
}
.progress{height:4px;border-radius:99px;background:#1b2130;overflow:hidden;margin-top:8px}
.progress i{display:block;height:100%;width:30%;background:linear-gradient(90deg,var(--acc),var(--acc2));
  animation:slide 1.2s infinite ease-in-out}
@keyframes slide{0%{margin-left:-30%}100%{margin-left:100%}}

/* 弹窗 */
.mask{
  position:fixed;inset:0;background:rgba(3,5,9,.76);backdrop-filter:blur(4px);
  display:none;place-items:center;z-index:50;padding:20px;
}
.mask.show{display:grid}
.modal{
  width:min(700px,100%);max-height:86vh;overflow:auto;background:var(--panel);
  border:1px solid var(--line3);border-radius:18px;padding:20px 22px;box-shadow:var(--shadow);
}
.modal h2{margin:0 0 4px;font-size:17px}
.modal .sub{color:var(--dim2);font-size:12.5px;margin-bottom:16px}
.modal .foot{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}

/* 提示 */
#toasts{position:fixed;right:18px;bottom:18px;display:flex;flex-direction:column;gap:8px;z-index:80}
.toast{
  padding:10px 14px;border-radius:11px;background:var(--panel2);border:1px solid var(--line3);
  box-shadow:var(--shadow);font-size:13px;max-width:380px;animation:in .18s ease-out;
}
.toast.ok{border-color:rgba(45,212,167,.4)}
.toast.bad{border-color:rgba(255,95,109,.42)}
@keyframes in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}

.hidden{display:none!important}
.spin{display:inline-block;width:13px;height:13px;border:2px solid rgba(255,255,255,.25);
  border-top-color:var(--text);border-radius:50%;animation:sp .7s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.kv{display:grid;grid-template-columns:132px 1fr;gap:6px 12px;font-size:13px}
.kv .k{color:var(--dim2)}
.kv .v{font-family:var(--mono);font-size:12px;word-break:break-all}
.kv b{color:var(--dim2);font-weight:400}
.muted{color:var(--dim2);font-size:12px}
/* 分段控件（详细/简略这类二选一） */
.seg{display:inline-flex;background:#0e131c;border:1px solid var(--line);border-radius:10px;padding:2px}
.seg button{border:0;background:none;color:var(--dim2);font:inherit;font-size:12px;
  padding:4px 10px;border-radius:8px;cursor:pointer;transition:background .15s,color .15s}
.seg button:hover{color:var(--text)}
.seg button.on{background:linear-gradient(135deg,var(--acc),#6d4bf0);color:#fff;
  box-shadow:0 2px 10px rgba(139,92,246,.35)}
/* 简略模式：去掉次要说明与走势图，一屏塞更多 */
body.lite .stat canvas{display:none}
body.lite .stat .sub{display:none}
body.lite .tip{display:none}
body.lite .hero .h-stats{display:none}
body.lite .hero{--pad:14px}
body.lite .mod .m-desc{display:none}
/* 简略模式连大图一起收起来：这个开关的意思是"我只要数字，不要趋势" */
body.lite .perf{display:none}

/* ============ 左侧栏最小化 ============ */
#app.slim{grid-template-columns:76px 1fr}
#app.slim .side{padding:14px 8px;align-items:center}
#app.slim .brand{padding:2px 0 6px;flex-direction:column;gap:8px;align-items:center}
#app.slim .brand div.sp{display:none}
#app.slim .btn.block{font-size:0;padding:10px 0;letter-spacing:0}
#app.slim .btn.block::before{content:'＋';font-size:16px;font-weight:700}
#app.slim .inst{padding:8px 4px;align-items:center}
#app.slim .inst .nm,#app.slim .inst .sub{display:none}
#app.slim .inst .row{justify-content:center;gap:0}
#app.slim .inst .dot{display:none}
#app.slim .inst .ab{display:grid}
#app.slim .sysbar{display:none}
#app.slim .instlist{gap:6px}
#collapseBtn{width:26px;height:26px;line-height:1;padding:0;border-radius:8px;flex:none;
  background:rgba(255,255,255,.05);border:1px solid var(--line);color:var(--dim);cursor:pointer;
  font-size:13px;transition:.16s}
#collapseBtn:hover{background:rgba(139,92,246,.2);border-color:var(--acc);color:#fff}
.inst .ab{display:none;width:30px;height:30px;border-radius:10px;place-items:center;
  font-size:13px;font-weight:700;color:var(--c);
  background:color-mix(in srgb,var(--c) 16%,transparent);
  border:1px solid color-mix(in srgb,var(--c) 40%,transparent)}
.inst.run .ab{box-shadow:0 0 0 1px color-mix(in srgb,var(--ok) 65%,transparent),0 0 14px color-mix(in srgb,var(--c) 45%,transparent)}
.inst.active .ab{color:#fff;background:color-mix(in srgb,var(--c) 34%,transparent)}
.brand .sp{flex:1}

/* ============ 右侧悬浮刻度栏（SAO 式） ============ */
.rail{
  position:fixed;right:16px;top:50%;transform:translateY(-50%);z-index:60;
  width:104px;padding:14px 6px 16px;border-radius:24px;
  max-height:calc(100vh - 32px);overflow-y:auto;overflow-x:hidden;
  scrollbar-width:none;
  background:linear-gradient(180deg,rgba(26,21,52,.74),rgba(11,9,24,.88));
  border:1px solid rgba(150,128,255,.24);
  box-shadow:0 22px 60px rgba(4,2,16,.62),inset 0 1px 0 rgba(255,255,255,.07);
  backdrop-filter:blur(16px) saturate(1.25);
  display:flex;flex-direction:column;gap:1px;
}
.rail::-webkit-scrollbar{width:0;height:0}
.rail .sep{height:1px;background:var(--line2);margin:7px 10px 7px 22px;flex:none}
/* 刻度条：细密刻度 + 一条冷色底光，罩在按钮下层 */
.rail::before{
  content:'';position:absolute;left:12px;top:18px;bottom:18px;width:7px;border-radius:4px;
  background:
    repeating-linear-gradient(180deg,rgba(255,255,255,.26) 0 1px,transparent 1px 9px),
    linear-gradient(180deg,rgba(167,139,250,.30),rgba(34,211,238,.18) 55%,rgba(244,114,182,.24));
  -webkit-mask-image:linear-gradient(180deg,transparent,#000 7%,#000 93%,transparent);
  mask-image:linear-gradient(180deg,transparent,#000 7%,#000 93%,transparent);
  pointer-events:none;
}
/* 跟着选中项走的发光滑块 */
.rail .rk{
  position:absolute;left:10px;width:11px;height:11px;border-radius:50%;opacity:0;
  background:var(--acc);box-shadow:0 0 0 3px rgba(167,139,250,.22),0 0 20px 2px currentColor;
  transition:top .3s cubic-bezier(.2,.8,.2,1),background .3s,opacity .2s;
  pointer-events:none;
}
.rail .r{
  position:relative;display:flex;align-items:center;gap:9px;padding:7px 8px 7px 24px;
  border:none;background:none;color:var(--dim);cursor:pointer;border-radius:13px;
  font-size:12.5px;white-space:nowrap;text-align:left;
  transform-origin:right center;
  transition:transform .2s cubic-bezier(.2,.8,.2,1),color .18s,background .18s;
}
.rail .r .ic{font-size:15px;width:18px;text-align:center;color:var(--c);opacity:.62;transition:.18s}
.rail .r .lb{opacity:.8}
.rail .r:hover{color:var(--text);transform:scale(1.07) translateX(-4px)}
.rail .r:hover .ic{opacity:1;text-shadow:0 0 14px var(--c)}
.rail .r.on{
  color:#fff;transform:scale(1.17) translateX(-9px);
  background:linear-gradient(90deg,transparent,rgba(255,255,255,.07));
}
.rail .r.on::before{
  content:'';position:absolute;left:0;top:7px;bottom:7px;width:3px;border-radius:3px;
  background:var(--c);box-shadow:0 0 16px var(--c);
}
.rail .r.on .ic{opacity:1;text-shadow:0 0 20px var(--c)}
.rail .r.on .lb{opacity:1;font-weight:600;text-shadow:0 0 18px var(--c)}
/* 右侧栏要占位，不然会盖住内容 */
@media (min-width:1100px){
  .body{padding-right:126px}
  .tabs{display:none}          /* 宽屏用右侧悬浮栏，顶栏页签只在窄屏兜底 */
}
@media (max-width:1099px){ .rail{display:none} }

/* ============ 主题选择 ============ */
.themes{display:grid;grid-template-columns:repeat(auto-fill,minmax(176px,1fr));gap:12px}
.th{border:1px solid var(--line2);border-radius:14px;padding:11px;cursor:pointer;
  background:var(--panel2);transition:.16s;text-align:left}
.th:hover{border-color:var(--acc);transform:translateY(-2px)}
.th.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc),0 12px 28px color-mix(in srgb,var(--acc) 26%,transparent)}
.th .sw{height:44px;border-radius:10px;margin-bottom:9px;border:1px solid rgba(255,255,255,.10)}
.th .nm{font-size:13px;font-weight:600}
.th .hint{font-size:11px;color:var(--dim2);margin-top:3px;line-height:1.4}

/* 公网页：方式选择 + 方案卡 */
.mode{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
@media (max-width:1280px){.mode{grid-template-columns:1fr 1fr}}
.mcard{border:1px solid var(--line2);border-radius:16px;padding:16px;cursor:pointer;
  background:var(--panel2);transition:.18s;position:relative;overflow:hidden}
.mcard:hover{border-color:var(--acc2)}
.mcard.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc),0 14px 34px color-mix(in srgb,var(--acc) 22%,transparent)}
.mcard .mh{display:flex;align-items:center;gap:9px;font-size:14px;font-weight:650}
.mcard .md{font-size:11.8px;color:var(--dim2);margin-top:7px;line-height:1.55}
.md b{display:inline-block;min-width:74px;color:var(--dim);font-weight:400}
.md i{font-style:normal;color:var(--text)}
.mcard .badge{position:absolute;top:12px;right:12px}
.provs{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}
.prov{border:1px solid var(--line2);border-radius:16px;padding:15px;background:var(--panel2);
  display:flex;flex-direction:column;gap:9px;transition:.18s}
.prov:hover{border-color:color-mix(in srgb,var(--c,var(--acc)) 60%,transparent)}
.prov.on{border-color:var(--c,var(--acc));box-shadow:0 0 0 1px var(--c,var(--acc))}
.prov .pn{display:flex;align-items:center;gap:8px;font-size:13.5px;font-weight:650}
.prov .pd{font-size:11.8px;color:var(--dim2);line-height:1.55}
.prov .plist{display:flex;flex-direction:column;gap:4px;font-size:11.5px;color:var(--dim)}
.prov .plist b{color:var(--text);font-weight:500}
/* 表格 */
.tbl{width:100%;border-collapse:collapse;font-size:12.5px}
.tbl th{text-align:left;color:var(--dim2);font-weight:500;padding:7px 8px;
  border-bottom:1px solid var(--line);white-space:nowrap}
.tbl td{padding:8px;border-bottom:1px solid rgba(255,255,255,.04);vertical-align:middle}
.tbl tr:last-child td{border-bottom:0}
.tbl tr:hover td{background:rgba(139,92,246,.05)}
.tbl .mono{font-family:var(--mono);font-size:11.5px;color:var(--dim2)}
.tbl .act{text-align:right;white-space:nowrap}
/* 滚动进入动画：由 IntersectionObserver 加 .in */
.reveal{opacity:0;transform:translateY(14px);
  transition:opacity .5s ease,transform .5s cubic-bezier(.2,.8,.2,1)}
.reveal.in{opacity:1;transform:none}
/* 整合包大横幅随滚动轻微收缩 */
.hero{transition:transform .35s ease,box-shadow .35s ease}
.hero.shrunk{transform:scale(.986);box-shadow:0 10px 26px rgba(0,0,0,.5)}
/* 性能大图 */
.perf canvas{width:100%;height:184px;display:block;border-radius:12px;
  border:1px solid var(--line);
  background:radial-gradient(120% 120% at 0% 0%,rgba(139,92,246,.10),transparent 60%),#0b0f16}
.perf .legend{display:flex;flex-wrap:wrap;gap:14px;font-size:11.5px;color:var(--dim2);margin-bottom:8px}
.perf .legend i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:5px}
/* 世界卡片 */
.wgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.wcard{background:#0d121a;border:1px solid var(--line);border-radius:12px;padding:12px}
.wcard .wn{font-weight:600;font-size:13.5px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.wcard .wm{font-size:11.5px;color:var(--dim2);margin-top:5px;font-family:var(--mono)}
.wcard .wa{display:flex;gap:6px;margin-top:10px;flex-wrap:wrap}

/* ===== 落地页：视差大图 / 随滚动放大 / 读条（参考二游官网的叙事节奏） =====
   取舍：所有动效只碰 transform 与 opacity，滚动回调进 rAF 合并，
   动画元素不参与布局重算（不加 height/top 过渡），4 核 VPS 上也不卡。 */
#scrollbar{position:fixed;left:0;top:0;height:2px;width:100%;z-index:60;pointer-events:none}
#scrollbar i{display:block;height:100%;width:0;border-radius:0 2px 2px 0;
  background:linear-gradient(90deg,var(--acc),var(--acc2),var(--acc3));
  box-shadow:0 0 14px rgba(139,92,246,.75);transition:width .12s linear}

#boot{position:fixed;inset:0;z-index:80;display:grid;place-items:center;transition:opacity .55s ease}
#boot{background:
  radial-gradient(900px 520px at 50% 18%, rgba(124,58,237,.34), transparent 66%),
  radial-gradient(720px 500px at 16% 92%, rgba(34,211,238,.18), transparent 62%),
  radial-gradient(680px 460px at 86% 88%, rgba(244,114,182,.16), transparent 62%),
  #09081a}
#boot.gone{opacity:0;pointer-events:none}
#boot .bwrap{width:min(470px,84vw);text-align:center}
#boot .blogo{width:66px;height:66px;margin:0 auto 18px;border-radius:20px;display:grid;place-items:center;
  font-size:29px;background:linear-gradient(140deg,var(--acc),var(--acc2));
  box-shadow:0 18px 44px rgba(139,92,246,.55)}
#boot h4{margin:0 0 6px;font-size:20px;letter-spacing:.04em}
#boot .bstat{min-height:19px;font-size:12.5px;color:#b3b7d8}
#boot .btrack{position:relative;height:8px;border-radius:999px;background:rgba(255,255,255,.09);
  overflow:hidden;margin:18px 0 9px;box-shadow:inset 0 1px 2px rgba(0,0,0,.4)}
#boot .btrack i{position:absolute;inset:0 auto 0 0;width:0;border-radius:999px;
  background:linear-gradient(90deg,#8b5cf6,#22d3ee,#f472b6);transition:width .38s cubic-bezier(.2,.8,.2,1)}
#boot .btrack::after{content:'';position:absolute;inset:0;transform:translateX(-100%);
  background:linear-gradient(90deg,transparent,rgba(255,255,255,.30),transparent);
  animation:sheen 1.5s linear infinite}
@keyframes sheen{to{transform:translateX(100%)}}
#boot .bpct{font:12px var(--mono);color:#8d92b8}

.act{position:relative}
.hwrap{max-width:1180px;margin:0 auto;padding:64px 34px}
.hero{position:relative;min-height:calc(100vh - 104px);display:grid;place-items:center;
  overflow:hidden;padding:0 34px}
.layers{position:absolute;inset:-12% -6%;pointer-events:none;will-change:transform}
.orb{position:absolute;border-radius:50%;filter:blur(46px);opacity:.62}
/* 极光三团跟着主题走：写死色值的话换肤只换了按钮，首屏还是一张紫脸 */
.o1{width:540px;height:540px;left:-7%;top:6%;
  background:radial-gradient(circle at 36% 32%,var(--acc),color-mix(in srgb,var(--acc) 46%,#0d0820) 58%,transparent 72%)}
.o2{width:470px;height:470px;right:-5%;top:0;
  background:radial-gradient(circle at 60% 40%,var(--acc2),color-mix(in srgb,var(--acc2) 40%,#071c26) 56%,transparent 70%)}
.o3{width:640px;height:640px;left:24%;bottom:-30%;
  background:radial-gradient(circle at 50% 50%,var(--acc3),color-mix(in srgb,var(--acc3) 38%,#250d1c) 54%,transparent 68%)}
.gridveil{position:absolute;inset:0;background-image:
  linear-gradient(rgba(255,255,255,.055) 1px,transparent 1px),
  linear-gradient(90deg,rgba(255,255,255,.055) 1px,transparent 1px);
  background-size:64px 64px;
  -webkit-mask-image:radial-gradient(circle at 50% 42%,#000 22%,transparent 76%);
  mask-image:radial-gradient(circle at 50% 42%,#000 22%,transparent 76%)}
.hero-in{position:relative;text-align:center;max-width:940px}
.kicker{display:inline-flex;align-items:center;gap:8px;padding:6px 14px;border-radius:999px;
  background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.13);
  font-size:12px;color:#cfd3ea;backdrop-filter:blur(10px)}
.hero h2{margin:20px 0 12px;font-size:clamp(38px,6.4vw,78px);line-height:1.02;letter-spacing:-.025em;
  background:linear-gradient(100deg,#fff 6%,color-mix(in srgb,var(--acc3) 62%,#fff) 34%,var(--acc2) 62%,var(--acc3) 94%);
  -webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{margin:0 auto;max-width:580px;color:#b9bcd8;font-size:14.5px}
.hero-acts{display:flex;gap:12px;justify-content:center;margin-top:28px;flex-wrap:wrap}
.btn.big{padding:13px 26px;border-radius:14px;font-size:14px;font-weight:600}
.btn.glow{background:linear-gradient(120deg,var(--acc),var(--acc3));border:0;color:#fff;
  box-shadow:0 14px 34px rgba(139,92,246,.45)}
.btn.glow:hover{filter:brightness(1.08)}
.scrollhint{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);
  font-size:11px;color:#8d92b8;display:grid;justify-items:center;gap:6px}
.scrollhint i{display:block;width:1px;height:26px;
  background:linear-gradient(#8b5cf6,transparent);animation:drop 1.7s ease-in-out infinite}
@keyframes drop{0%{opacity:0;transform:scaleY(.3)}40%{opacity:1}100%{opacity:0;transform:scaleY(1)}}

.h2row{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:18px}
.h2row h3{margin:0;font-size:22px;letter-spacing:-.01em}
.h2row small{color:var(--dim2);font-size:12px}
.glass{background:var(--glass);border:1px solid rgba(255,255,255,.09);border-radius:20px;
  padding:18px;backdrop-filter:blur(10px);box-shadow:0 18px 44px rgba(5,3,16,.4)}
.g3{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(258px,1fr))}
.zoom{will-change:transform}
.reveal{opacity:0;transform:translateY(16px);transition:opacity .6s ease,transform .6s cubic-bezier(.2,.8,.2,1)}
.reveal.in{opacity:1;transform:none}
.hcards{display:grid;gap:16px}
.srvcard{--c:#8b5cf6;position:relative;overflow:hidden;cursor:pointer;transition:border-color .3s,box-shadow .35s}
.srvcard:hover{border-color:color-mix(in srgb,var(--c) 60%,transparent);box-shadow:0 26px 62px color-mix(in srgb,var(--c) 38%,transparent)}
.srvcard .glow{position:absolute;top:-46%;right:-12%;width:250px;height:250px;border-radius:50%;
  background:radial-gradient(circle,color-mix(in srgb,var(--c) 48%,transparent),transparent 62%);filter:blur(22px);pointer-events:none}
.srvcard .s-top{display:flex;align-items:center;gap:12px;position:relative}
.srvcard .s-ico{width:44px;height:44px;border-radius:12px;flex:none;object-fit:cover;
  background:#0e0c22;border:1px solid rgba(255,255,255,.12)}
.srvcard .s-nm{font-weight:650;font-size:15px;letter-spacing:-.01em}
.srvcard .s-meta{font-size:11.5px;color:var(--dim2);margin-top:3px;font-family:var(--mono)}
.srvcard .s-row{display:flex;gap:18px;margin-top:14px;position:relative}
.srvcard .s-kv{font-size:11px;color:var(--dim2)}
.srvcard .s-kv b{display:block;font-size:15px;color:var(--text);font-weight:600;letter-spacing:-.01em;margin-top:2px}
.srvcard .s-go{position:absolute;right:0;bottom:0;font-size:11.5px;color:#c4b5fd}
.tiles{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.tile{cursor:pointer;transition:border-color .3s,box-shadow .3s}
.tile:hover{border-color:rgba(34,211,238,.45);box-shadow:0 20px 46px rgba(14,80,110,.34)}
.tile .ic{width:42px;height:42px;border-radius:12px;display:grid;place-items:center;font-size:20px;
  background:linear-gradient(140deg,rgba(139,92,246,.38),rgba(34,211,238,.22));
  border:1px solid rgba(255,255,255,.13)}
.tile .tn{font-weight:600;font-size:13.5px;margin-top:12px}
.tile .td{font-size:11.5px;color:var(--dim2);line-height:1.5;margin-top:5px}
.readbar{position:relative;height:6px;border-radius:999px;background:rgba(255,255,255,.085);
  overflow:hidden;margin-top:12px}
.readbar i{position:absolute;inset:0 auto 0 0;border-radius:999px;width:0;
  background:linear-gradient(90deg,var(--acc),var(--acc2),var(--acc3));
  transition:width .7s cubic-bezier(.2,.8,.2,1)}
.hfoot{text-align:center;color:var(--dim2);font-size:11.5px;padding:26px 0 40px}
.hfoot b{color:#c4b5fd;font-weight:600}

@media (max-width:900px){
  #app{grid-template-columns:1fr}
  .side{display:none}
  .hwrap{padding:44px 18px}
}

/* ---- 新建服务器向导 ---- */
/* 三步：选怎么建 → 填信息（每格都有单位/示例）→ 确认。 */
/* 为什么不用一次性长表单：字段之间的依赖（装整合包就不用填 MC 版本）靠步骤表达最清楚 */
.wizbar{display:flex;gap:6px;margin:2px 0 16px}
.wizbar span{flex:1;height:3px;border-radius:999px;background:rgba(255,255,255,.09)}
.wizbar span.on{background:linear-gradient(90deg,var(--acc),var(--acc2))}
.wizbar span.done{background:rgba(139,92,246,.55)}
.ways{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(232px,1fr))}
.way{cursor:pointer;border:1px solid var(--line);border-radius:14px;padding:14px 15px;
  background:rgba(255,255,255,.022);transition:border-color .2s,background .2s,transform .2s}
.way:hover{border-color:rgba(139,92,246,.5);transform:translateY(-1px)}
.way.on{border-color:rgba(139,92,246,.75);background:rgba(139,92,246,.10)}
.way .wt{font-weight:640;font-size:13.5px;display:flex;align-items:center;gap:8px}
.way .wd{font-size:11.5px;color:var(--dim2);line-height:1.6;margin-top:7px}
.way .wl{margin-top:9px;font-size:11px;color:var(--dim2);font-family:var(--mono)}
.way .wl b{color:#c4b5fd;font-weight:600}
.unit{display:inline-block;padding:1px 6px;border-radius:6px;background:rgba(34,211,238,.12);
  color:#8fe6f6;font-size:10.5px;font-family:var(--mono)}
.live{font-size:11px;font-family:var(--mono);color:var(--dim2)}
.live.ok{color:#7ff0cf}
.live.bad{color:#ffb0b6}
.sum{display:grid;gap:8px;font-size:12.5px}
.sum .sr{display:flex;gap:10px;justify-content:space-between;border-bottom:1px dashed var(--line);padding-bottom:7px}
.sum .sr b{font-family:var(--mono);font-weight:600}

/* ---- 启动失败卡片 ---- */
.crashcard{border:1px solid rgba(255,95,109,.34);background:rgba(255,95,109,.07);
  border-radius:14px;padding:14px 16px;margin-bottom:12px}
.crashcard h4{margin:0 0 6px;font-size:13.5px;color:#ffb0b6;display:flex;align-items:center;gap:8px}
.crashcard .why{font-size:12px;color:#e7c9cc;line-height:1.65;white-space:pre-wrap}
.crashcard ol{margin:10px 0 0 18px;padding:0;font-size:12px;color:var(--text);line-height:1.75}
.crashcard .fixes{display:flex;gap:8px;flex-wrap:wrap;margin-top:11px}
.crashcard details{margin-top:10px}
.crashcard summary{cursor:pointer;font-size:11.5px;color:var(--dim2)}
.crashcard pre{margin:8px 0 0;max-height:220px;overflow:auto;font-size:11px;line-height:1.6;
  color:#9aa0bd;white-space:pre-wrap;word-break:break-all}

/* ---- 发现页：横向分类行 ---- */
.catrow{margin-bottom:16px}
.catrow .ch{display:flex;align-items:baseline;gap:10px;margin-bottom:9px}
.catrow .ch b{font-size:13px;font-weight:640}
.catrow .ch small{color:var(--dim2);font-size:11.5px}
.catrow .ch .more{margin-left:auto;font-size:11.5px;color:#c4b5fd;cursor:pointer}
.hscroll{display:grid;grid-auto-flow:column;grid-auto-columns:266px;gap:11px;
  overflow-x:auto;padding-bottom:8px;scroll-snap-type:x proximity}
.hscroll::-webkit-scrollbar{height:8px}
.hscroll .pack{scroll-snap-align:start}

/* ===== 统一层：把 H5 的变量指向原生客户端的配色 ===== */
/* 放在 CSS 末尾，这样无论上面的主题怎么写，最终以客户端同源的 --p-* 为准。 */
body{
  --accent: var(--p-accent);
  --accent2: var(--p-accent2);
  --bg0: var(--p-bg-top);
  --bg1: var(--p-bg-bottom);
  --side-w: var(--p-sidebar-w);
  --rail-w: var(--p-rail-w);
  --content-pad: var(--p-content-pad);
}
/* 右侧刻度栏与左侧栏改用与客户端一致的收起宽度（22px 抓手） */
body.side-off .side, body.rail-off .rail { width: var(--p-sidebar-strip); }

/* ===== 客户端同款抽屉层 ===== */
/* 主内容铺满；左右两条侧边改成"盖"上来的抽屉，22px 抓手常驻边缘。 */
#app{position:relative;grid-template-columns:1fr !important}
#app .side{position:absolute;left:0;top:0;bottom:0;width:var(--p-sidebar-w,268px);
  transform:translateX(-100%);transition:transform .22s ease;z-index:41;
  box-shadow:18px 0 40px rgba(0,0,0,.45)}
#app.open-l .side{transform:none}
#app .rail{position:absolute;right:0;top:0;bottom:0;transform:translateX(100%);
  transition:transform .22s ease;z-index:41}
#app.open-r .rail{transform:none}
.edge{position:absolute;top:50%;transform:translateY(-50%);width:22px;height:56px;
  display:grid;place-items:center;color:rgba(255,255,255,.88);font-size:22px;font-weight:700;
  background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.16);border-radius:11px;
  cursor:pointer;z-index:42;backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px)}
.edge:hover{background:rgba(255,255,255,.18)}
.edge-l{left:0}
.edge-r{right:0}
#app.open-l .edge-l,#app.open-r .edge-r{opacity:0;pointer-events:none}

/* ================================================================
   与原生客户端对齐的最后一层
   客户端是 Rune 写的：13px 正文、236px 侧栏、12px 圆角、1px 白色 7%
   描边的卡片、带小圆点的卡片标题、28px 高的胶囊按钮。网页这边一律
   照这套尺寸走，不再另起一套"网页感"的排版。
   ================================================================ */
body{font-size:13.5px}
#app{grid-template-columns:var(--p-sidebar-w) 1fr}
.side{padding:14px 12px;gap:10px}
.brand{padding:2px 4px 6px}
.brand h1{font-size:14.5px;letter-spacing:.2px}
.brand small{font-size:10.5px}
.topbar{min-height:58px;padding:10px var(--p-content-pad)}
.topbar .title{font-size:15.5px;font-weight:640}
.body{padding:14px var(--p-content-pad) 26px}
.card{padding:14px 16px}
.card h3{
  text-transform:none;letter-spacing:0;font-size:13px;font-weight:620;color:var(--text);
  gap:7px;margin:0 0 11px;
}
.card h3::before{
  content:'';width:6px;height:6px;border-radius:50%;background:var(--acc);flex:none;
  box-shadow:0 0 0 3px color-mix(in srgb,var(--acc) 13%,transparent);
}
.card h3 .hint{font-size:11.5px}
.btn{
  padding:6px 12px;border-radius:10px;font-size:12.5px;font-weight:560;
  background:var(--panel2);border-color:var(--line2);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.05);
}
.btn:hover{background:var(--raise);border-color:var(--line3)}
.btn.primary{
  background:color-mix(in srgb,var(--acc) 16%,transparent);
  border-color:color-mix(in srgb,var(--acc) 42%,transparent);
  color:var(--acc);font-weight:600;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.10);
}
.btn.primary:hover{background:color-mix(in srgb,var(--acc) 24%,transparent);filter:none;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.14)}
.btn.sm{padding:4px 9px;border-radius:8px;font-size:12px}
.btn.xs{padding:2px 7px;border-radius:6px;font-size:11px}
.stat{border-radius:var(--radius)}
.stat .val{font-size:21px}
.term{background:color-mix(in srgb,#000 32%,var(--p-bg-bottom))}
.inst{--c:var(--acc)}
.inst:hover{background:var(--panel2)}
.inst.active{background:color-mix(in srgb,var(--acc) 10%,transparent)}
.ring:before{background:var(--p-bg-bottom)}
.pill{border-radius:999px}
.tab.active{text-shadow:none;border-bottom-color:var(--acc);color:var(--acc)}
input:not([type=checkbox]):not([type=radio]),select,textarea{
  padding:7px 10px;border-radius:9px;font-size:13px;
}
/* 弹层/抽屉也换成客户端的玻璃质感，而不是纯黑面板 */
.modal,.sheet{background:color-mix(in srgb,var(--p-bg-top) 92%,#fff);border:1px solid var(--line2);border-radius:var(--radius)}

/* ---- 首页从"官网落地页"改成客户端那样的仪表盘 ----
   客户端首页是「一排指标 + 服务器卡 + 快捷入口」，没有大标题、没有极光球、
   没有滚动缩放。这里把网页首屏对齐过去，顺便把 .glass 收成和 .card 一样的
   描边卡片（20px 圆角 + 大面积投影是网页感的来源）。 */
.glass{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
  box-shadow:none;padding:14px 16px;backdrop-filter:none}
.orb{opacity:.26}
.hero{min-height:auto;padding:0}
.hwrap{max-width:1400px;padding:14px var(--p-content-pad) 28px}
.h2row{margin:16px 0 10px;align-items:center}
.h2row h3{font-size:15px;letter-spacing:0}
.h2row small{font-size:11.5px}
.tiles{grid-template-columns:repeat(auto-fit,minmax(212px,1fr));gap:10px}
.tile .ic{width:30px;height:30px;border-radius:8px;font-size:15px;background:var(--panel2);border:1px solid var(--line2)}
.tile .tn{font-size:12.5px;margin-top:8px}
.tile .td{font-size:11px;margin-top:3px}
.tile:hover{border-color:var(--line3);box-shadow:none}
.srvcard .s-ico{width:34px;height:34px;border-radius:9px}
.srvcard .s-nm{font-size:13.5px}
.srvcard .s-row{margin-top:10px}
.srvcard .s-kv b{font-size:13.5px}
.readbar{height:5px;margin-top:9px}
.hfoot{text-align:left;padding:14px 2px 6px}
.home{display:grid;gap:12px}
.homestat{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(196px,1fr))}
.homestat .hv{font-size:19px;font-weight:650;font-variant-numeric:tabular-nums}

/* ---- 宽屏：左右两条侧栏改成常驻列，和客户端一模一样 ----
   H5 原来把两边都做成"盖上来"的抽屉（22px 抓手常驻边缘），手机上是合理的，
   但在 1440 宽的桌面上等于默认看不见服务器列表，和客户端的 236px + 134px 完全对不上。 */
@media (min-width:1000px){
  #app{grid-template-columns:var(--p-sidebar-w) minmax(0,1fr) var(--p-rail-w) !important}
  #app .side{position:static;transform:none;width:auto;box-shadow:none;border-right:1px solid var(--line)}
  #app .rail{position:static;transform:none;width:auto;display:flex;border-radius:0;border:0;
    border-left:1px solid var(--line);background:color-mix(in srgb,var(--p-bg-top) 86%,#fff);
    box-shadow:none;backdrop-filter:none;max-height:none;padding:10px 6px;overflow-y:auto}
  #app .rail::before,#app .rail .rk{display:none}
  #app .rail .r{padding:6px 8px;border-radius:8px}
  #app .rail .r:hover{transform:none;background:var(--panel2)}
  #app .rail .r.on{transform:none;background:color-mix(in srgb,var(--acc) 15%,transparent);
    color:var(--acc);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--acc) 32%,transparent)}
  .edge-l,.edge-r{display:none}
  .body{padding-right:var(--p-content-pad)}
  .tabs{display:none}
}

/* 服务器卡不再往外吐彩色光斑：客户端是描边卡片，靠 1px 边和色点区分 */
.srvcard .glow{display:none}
.srvcard:hover{border-color:var(--line3);box-shadow:none}
.h2row h3{display:flex;align-items:center;gap:7px}
.h2row h3::before{content:'';width:6px;height:6px;border-radius:50%;background:var(--acc);flex:none;
  box-shadow:0 0 0 3px color-mix(in srgb,var(--acc) 13%,transparent)}

/* ===== 右栏：垂直居中 + 悬停才放大，平时只留图标 ===== */
@media (min-width:1000px){
  #app .rail{justify-content:center;align-items:center;gap:2px;padding:0 12px;overflow:visible}
  #app .rail .sep{width:24px;margin:8px 0}
  #app .rail .r{position:relative;width:38px;height:34px;margin:0 auto;display:flex;align-items:center;
    justify-content:center;padding:0;background:transparent;
    transition:transform .26s cubic-bezier(.22,.9,.24,1),background .18s,color .18s}
  #app .rail .r .lb{display:none}
  #app .rail .r .ic{font-size:15px;width:20px;text-align:center;opacity:.5;transition:opacity .18s}
  #app .rail .r:hover{transform:scale(1.14);background:transparent;color:var(--text)}
  #app .rail .r:hover .ic{opacity:1}
  #app .rail .r.on{transform:none;background:color-mix(in srgb,var(--acc) 14%,transparent);
    box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--acc) 28%,transparent);color:var(--acc)}
  #app .rail .r.on .ic{opacity:1}
  /* 悬停时从右往左浮出标签，不改动布局 */
  #app .rail .r::after{content:attr(data-l);position:absolute;right:calc(100% + 10px);
    padding:4px 9px;border-radius:8px;font-size:11.5px;font-weight:550;letter-spacing:0;
    color:var(--text);background:color-mix(in srgb,var(--p-bg-top) 88%,#fff);
    border:1px solid var(--line2);box-shadow:0 8px 24px rgba(0,0,0,.45);
    white-space:nowrap;opacity:0;transform:translateX(6px) scale(.94);
    pointer-events:none;transition:opacity .18s,transform .22s cubic-bezier(.22,.9,.24,1);z-index:8}
  #app .rail .r:hover::after{opacity:1;transform:none}
}

/* ===== 苹果式排版细节：字距更紧、层级更大、留白更多 ===== */
body{letter-spacing:-.01em}
h1,h2,h3,h4,.h1,.h2,.h2row h3{letter-spacing:-.022em}
.brand b{letter-spacing:-.02em}
.homestat b{letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.srvcard .nm b{letter-spacing:-.015em}
.btn,.chip{letter-spacing:0}
.card{padding:18px 18px 16px}
.h2{padding:6px 0 12px}

/* ===== 滚动驱动：进视口时轻微放大+上浮（Chromium 的 view() 时间线） ===== */
.reveal{opacity:1}
@supports (animation-timeline: view()){
  .reveal{
    animation: reveal-in linear both;
    animation-timeline: view();
    animation-range: entry 24% cover 22%;
  }
  @keyframes reveal-in{
    from{opacity:.94;transform:translateY(10px) scale(.978)}
    to{opacity:1;transform:none}
  }
  /* 页面顶部那块随滚动轻微放大后淡出，模仿苹果产品页 */
  .homestat{animation: zoom-out linear both;animation-timeline: view();animation-range: exit 0% exit 70%}
  @keyframes zoom-out{to{opacity:.55;transform:scale(.97)}}
}
@media (prefers-reduced-motion: reduce){
  .reveal,.homestat{animation:none!important}
}

/* --- 右栏：居中、平时只有图标，悬停才放大并浮出文字 --- */
#app .rail{justify-content:center;align-items:center;gap:2px;padding:0 12px;overflow:visible}
#app .rail .r{
  width:38px;height:34px;margin:0 auto;border-radius:10px;
  transition:transform .34s cubic-bezier(.22,.61,.36,1),background .22s ease,
             color .22s ease,box-shadow .34s ease;
}
#app .rail .r .lb{display:none}
#app .rail .r:hover{
  transform:scale(1.18);
  background:color-mix(in srgb,var(--acc) 12%,transparent);
  color:var(--text);
  box-shadow:0 10px 26px rgba(0,0,0,.46);
}
#app .rail .r::after{
  content:attr(data-l);position:absolute;right:calc(100% + 12px);top:50%;
  transform:translate(6px,-50%) scale(.96);transform-origin:100% 50%;
  font-size:12px;line-height:1;letter-spacing:-.01em;white-space:nowrap;
  padding:7px 11px;border-radius:9px;
  background:rgba(22,24,30,.94);border:1px solid var(--line2);color:var(--text);
  box-shadow:0 12px 34px rgba(0,0,0,.5);backdrop-filter:blur(14px);
  opacity:0;pointer-events:none;transition:opacity .2s ease,transform .26s cubic-bezier(.22,.61,.36,1);
}
#app .rail .r:hover::after,#app .rail .r:focus-visible::after{opacity:1;transform:translate(0,-50%) scale(1)}

/* --- 滚动进入视口时轻微放大上浮 --- */
@supports (animation-timeline: view()){
  .reveal{
    animation:reveal-in linear both;
    animation-timeline:view();
    animation-range:entry 18% cover 20%;
  }
  @keyframes reveal-in{
    from{transform:translateY(12px) scale(.945)}
    to{opacity:1;transform:translateY(0) scale(1)}
  }
  .homestat{
    animation:stat-out linear both;
    animation-timeline:view();
    animation-range:exit 0% exit 72%;
  }
  @keyframes stat-out{
    to{transform:scale(.96)}
  }
  .subhead{
    animation:head-in linear both;
    animation-timeline:view();
    animation-range:entry 6% cover 14%;
  }
  @keyframes head-in{
    from{opacity:.55;transform:translateX(-6px)}
    to{opacity:1;transform:translateX(0)}
  }
}
"""

HTML = r"""
<div id="scrollbar"><i id="scrollfill"></i></div>
<div id="boot">
  <div class="bwrap">
    <div class="blogo">⛏</div>
    <h4>mcauto</h4>
    <div class="bstat" id="bootstat">正在唤醒守护进程…</div>
    <div class="btrack"><i id="bootbar"></i></div>
    <div class="bpct" id="bootpct">0%</div>
  </div>
</div>
<div id="app">
  <aside class="side">
    <div class="brand">
      <div class="logo">⛏</div>
      <div class="sp"><h1>mcauto</h1><small>Minecraft 服务端自动化</small></div>
      <button id="collapseBtn" title="收起服务器列表" onclick="toggleSide()">⟨</button>
    </div>
    <button class="btn primary block" onclick="openInstaller()">＋ 新建服务器</button>
    <div class="instlist" id="instlist"></div>
    <div class="sysbar">
      <div class="rings" id="sysrings"></div>
      <div class="host" id="syshost"></div>
    </div>
  </aside>

  <main>
    <header class="topbar">
      <div class="grow">
        <div class="title" id="ttl">未选择服务器</div>
        <div class="meta" id="tmeta"></div>
      </div>
      <div id="tacts" style="display:flex;gap:8px;align-items:center"></div>
    </header>

    <nav class="tabs" id="tabs"></nav>
    <div class="body" id="body">
      <div class="empty" style="padding:60px 20px">
        左边选一个服务器，或点「新建服务器」装一个整合包。
      </div>
    </div>
  </main>

  <!-- 右侧悬浮刻度栏：宽屏用它替代顶栏页签，选中项放大 + 发光刻度滑块 -->
  <nav class="rail" id="rail"></nav>
</div>

<div class="mask" id="mask" onclick="if(event.target===this)closeModal()">
  <div class="modal" id="modal"></div>
</div>
<div id="toasts"></div>
"""
