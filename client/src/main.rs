//! mcauto 的原生客户端：左边服务器列表，右边控制台。
//!
//! 界面走 Rune 官方示例那套语言（`tok::theme` 的系统配色 + `type_` 的字号层级 +
//! 4/8/12 的间距刻度 + 6-10 圆角 + 1px 半透明描边），不自己发明颜色，所以明暗两套
//! 主题都是"系统感"的，而不是某个手调出来的紫。
//!
//! 数据全部来自本地面板的 HTTP API（`http://127.0.0.1:8413`）：
//! `GET /api/instances`、`GET /api/instances/{name}`、`GET /api/instances/{name}/logs?tail=N`、
//! `GET /api/system`，以及 `POST .../{start,stop,restart}`。
//!
//! 两个坑写在这里免得再踩：
//! 1. `--snap` / `--frames` 这类无头模式不会建窗，也不能靠真实轮询——那会把握手拖成
//!    "数据还在路上"的空白图。所以无头时用 `scene` 直接灌假数据，只有真正跑窗口时才起
//!    轮询线程。
//! 2. 无头渲染里 `Waker` 不会被调用，轮询线程必须能安静地失败（服务没开也是这样），
//!    否则一次 `--snap` 会把 stderr 刷满。

#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use rune::tok::{self, type_};
use rune::{App, AppSpec, Color, Cx, El, Shadow, TextStyle, Waker, col, el, row, spacer, text};
use serde_json::Value;

// ---------------------------------------------------------------- 常量

const API: &str = "http://127.0.0.1:8413";
const POLL_LIST: Duration = Duration::from_secs(2);
const POLL_LOGS: Duration = Duration::from_secs(2);
const TAIL_LINES: usize = 400;
const POLL_PAGES: Duration = Duration::from_millis(1500);
const SHOWN_LINES: usize = 34;

/// 侧栏宽度、顶栏高度这些"手感数字"集中放一处，免得散落。
const VERSION: &str = "1.16.0";

const SIDEBAR_W: f32 = 236.0;
const RAIL_W: f32 = 92.0;

const TOPBAR_H: f32 = 56.0;
const TABS_H: f32 = 38.0;
const ROW_H: f32 = 44.0;

const TABS: [(&str, &str); 10] = [
    ("console", "控制台"),
    ("pack", "整合包"),
    ("players", "玩家"),
    ("plugins", "插件"),
    ("tools", "工具"),
    ("host", "托管"),
    ("settings", "设置"),
    ("discover", "发现"),
    ("tasks", "任务"),
    ("info", "信息"),
];

// ---------------------------------------------------------------- 数据

#[derive(Clone, Default)]
struct Server {
    name: String,
    loaders: String,
    minecraft: String,
    memory: String,
    port: u16,
    running: bool,
    pid: Option<u32>,
}

#[derive(Clone, Default)]
struct System {
    cpu_percent: Option<f64>,
    cpu_count: u32,
    mem_used_mb: f64,
    mem_total_mb: f64,
    disk_free_gb: f64,
    disk_total_gb: f64,
    host: String,
}

#[derive(Default)]
struct Shared {
    servers: Vec<Server>,
    logs: Vec<String>,
    system: System,
    /// 上一次拉取的错误（面板没起来时显示一句人话，而不是空白）
    error: Option<String>,
    /// 递增的东西：轮询线程每次灌新数据就 +1，界面对比它判断"要不要重画"
    stamp: u64,
    /// 待执行的按钮动作，由界面写入、后台线程取走
    pending: Option<(String, Action)>,
    /// 动作结果（成功/失败一句话）
    notice: Option<String>,
    /// 当前页签要用到的 JSON（键见 tab_fetches 的第一列）。
    /// 界面只读快照，所以这里也得跟着 stamp 一起复制。
    pages: HashMap<String, Value>,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Action {
    Start,
    Stop,
    Restart,
}

impl Action {
    fn path(self) -> &'static str {
        match self {
            Action::Start => "start",
            Action::Stop => "stop",
            Action::Restart => "restart",
        }
    }
    fn verb(self) -> &'static str {
        match self {
            Action::Start => "启动",
            Action::Stop => "停止",
            Action::Restart => "重启",
        }
    }
}

struct State {
    shared: Arc<Mutex<Shared>>,
    /// 轮询线程按它决定"日志要看哪个服务器"；界面上换选中项时同步写它。
    cursor: Arc<Mutex<usize>>,
    /// 页签轮询线程看这个：(页签下标, 实例下标)。换页签/换实例都会写一次，
    /// 后台看到变化就立刻重拉，而不是干等下一个 1.5 秒。
    focus: Arc<Mutex<(usize, usize)>>,
    selected: usize,
    tab: usize,
    seen_stamp: u64,
    seen_selected: usize,
    seen_tab: usize,
    static_mode: bool,
}


// ---------------------------------------------------------------- 页签数据

/// 每个页签要拉哪些 JSON：(键, 路径模板)。`{name}` 会被换成实例名。
fn tab_fetches(tab: usize) -> &'static [(&'static str, &'static str)] {
    match tab {
        1 => &[
            ("pack", "/api/instances/{name}/pack"),
            ("mods", "/api/instances/{name}/mods"),
        ],
        2 => &[
            ("players", "/api/instances/{name}/players"),
            ("whitelist", "/api/instances/{name}/whitelist"),
            ("ops", "/api/instances/{name}/ops"),
        ],
        3 => &[
            ("plugins", "/api/instances/{name}/plugins"),
            ("recommend", "/api/instances/{name}/recommend"),
        ],
        4 => &[
            ("tools", "/api/instances/{name}/tools"),
            ("memory", "/api/instances/{name}/memory"),
        ],
        5 => &[
            ("host", "/api/host"),
            ("backups", "/api/instances/{name}/backups"),
            ("policy", "/api/instances/{name}/policy"),
        ],
        6 => &[
            ("detail", "/api/instances/{name}"),
            ("props", "/api/instances/{name}/properties"),
            ("update", "/api/update"),
        ],
        7 => &[("search", "/api/search?q=optimized&limit=12&sort=downloads")],
        8 => &[("tasks", "/api/tasks")],
        9 => &[
            ("detail", "/api/instances/{name}"),
            ("stats", "/api/instances/{name}/stats"),
            ("worlds", "/api/instances/{name}/worlds"),
        ],
        _ => &[],
    }
}

/// 页签数据线程：窗口模式下每 1.5 秒拉一次「当前页签 + 当前实例」，
/// 换页签/换实例时立刻重拉（因为界面已经把那两个写进 focus 了）。
fn spawn_page_poller(state: Arc<Mutex<Shared>>, waker: Waker, focus: Arc<Mutex<(usize, usize)>>) {
    let _ = thread::Builder::new().name("mcauto-page".into()).spawn(move || {
        let mut last: Option<(usize, usize)> = None;
        loop {
            let (tab, sel) = {
                let f = focus.lock().unwrap_or_else(|e| e.into_inner());
                *f
            };
            if tab == 0 {
                last = Some((tab, sel));
                thread::sleep(POLL_PAGES);
                continue;
            }
            let name = {
                let g = state.lock().unwrap_or_else(|e| e.into_inner());
                g.servers.get(sel).map(|s| s.name.clone())
            };
            if let Some(name) = name {
                let mut got: HashMap<String, Value> = HashMap::new();
                for (key, path) in tab_fetches(tab) {
                    let path = path.replace("{name}", &name);
                    if let Ok((200, body)) = http_get(&path) {
                        if let Ok(v) = serde_json::from_str::<Value>(&body) {
                            got.insert((*key).to_string(), v);
                        }
                    }
                }
                if !got.is_empty() {
                    let mut g = state.lock().unwrap_or_else(|e| e.into_inner());
                    g.pages.extend(got);
                    g.stamp += 1;
                    drop(g);
                    waker();
                }
            }
            thread::sleep(if last == Some((tab, sel)) { POLL_PAGES } else { Duration::from_millis(150) });
            last = Some((tab, sel));
        }
    });
}

// ---------------------------------------------------------------- 取值小工具

/// 按 `a.b.c` 取一层层字段。缺了就返回 None，绝不 panic。
fn walk<'a>(v: &'a Value, path: &str) -> Option<&'a Value> {
    let mut cur = v;
    for part in path.split('.') {
        if part.is_empty() {
            continue;
        }
        cur = cur.get(part)?;
    }
    Some(cur)
}

fn s_of(v: &Value, path: &str) -> String {
    match walk(v, path) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Bool(b)) => {
            if *b {
                "是".to_string()
            } else {
                "否".to_string()
            }
        }
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Null) | None => String::new(),
        Some(other) => other.to_string(),
    }
}

fn n_of(v: &Value, path: &str) -> f64 {
    walk(v, path).and_then(|x| x.as_f64()).unwrap_or(0.0)
}

fn arr_of<'a>(v: &'a Value, path: &str) -> &'a [Value] {
    walk(v, path)
        .and_then(|x| x.as_array())
        .map(|a| a.as_slice())
        .unwrap_or(&[])
}

/// 字节数 → 人类可读（面板里所有体积都是字节）
fn hb(bytes: f64) -> String {
    if bytes >= 1073741824.0 {
        format!("{:.1} GB", bytes / 1073741824.0)
    } else if bytes >= 1048576.0 {
        format!("{:.0} MB", bytes / 1048576.0)
    } else if bytes >= 1024.0 {
        format!("{:.0} KB", bytes / 1024.0)
    } else {
        format!("{bytes:.0} B")
    }
}

/// 毫字节（面板里内存/磁盘常用 MB）→ 人类可读
fn hm(mb: f64) -> String {
    if mb >= 1024.0 {
        format!("{:.1} GB", mb / 1024.0)
    } else {
        format!("{mb:.0} MB")
    }
}

fn page_of<'a>(snap: &'a Shared, key: &str) -> Option<&'a Value> {
    snap.pages.get(key)
}

// ---------------------------------------------------------------- 通用组件

fn h3(t: &tok::Theme, s: &str, accent: Color) -> El {
    row()
        .w_full()
        .gap(8.0)
        .center_y()
        .child(el().size(6.0, 6.0).radius(3.0).fill(accent))
        .child(text(s.to_string()).font(type_::TITLE).color(t.text))
        .child(spacer())
}

fn card(key: &str, t: &tok::Theme, title: &str, sub: &str, accent: Color, width: f32, rows: Vec<El>) -> El {
    let mut head = row().w_full().gap(8.0).center_y();
    head = head.child(el().size(6.0, 6.0).radius(3.0).fill(accent));
    head = head.child(text(title.to_string()).font(type_::TITLE).color(t.text));
    head = head.child(spacer());
    if !sub.is_empty() {
        head = head.child(
            text(sub.to_string())
                .font(type_::LABEL)
                .color(t.text_secondary.alpha(0.8)),
        );
    }
    let mut c = col()
        .w(width)
        .padding(tok::space::S3)
        .gap(8.0)
        .radius(tok::radius::LG)
        .continuous_corners()
        .fill(Color::WHITE.alpha(0.035))
        .border(1.0, Color::WHITE.alpha(0.07))
        .child(head);
    for r in rows {
        c = c.child(r);
    }
    c
}

/// 一行「标签 …… 值」
fn kv(t: &tok::Theme, label: &str, value: String) -> El {
    row()
        .w_full()
        .gap(10.0)
        .center_y()
        .child(
            text(label.to_string())
                .font(type_::LABEL)
                .color(t.text_secondary.alpha(0.9))
                .w(88.0),
        )
        .child(
            text(value)
                .font(type_::BODY)
                .color(t.text)
                .truncate(),
        )
        .child(spacer())
}

/// 一行「名字 …… 右侧次要信息」（列表项）
fn item(t: &tok::Theme, key: String, name: String, meta: String, dot: Option<bool>) -> El {
    let mut r = row()
        .key(key)
        .w_full()
        .h(28.0)
        .gap(8.0)
        .center_y()
        .child(
            text(name)
                .font(TextStyle::new(13.0, 500.0))
                .color(t.text)
                .truncate(),
        )
        .child(spacer());
    if let Some(on) = dot {
        r = r.child(
            el()
                .size(6.0, 6.0)
                .radius(3.0)
                .fill(if on { c(0x34, 0xd3, 0x99, 1.0) } else { Color::WHITE.alpha(0.2) }),
        );
    }
    if !meta.is_empty() {
        r = r.child(
            text(meta)
                .font(type_::MONO_CAPTION.mono())
                .color(t.text_secondary.alpha(0.85)),
        );
    }
    r
}

fn note(t: &tok::Theme, s: &str) -> El {
    text(s.to_string())
        .font(TextStyle::new(12.0, 400.0))
        .color(t.text_secondary.alpha(0.75))
        .truncate()
}

/// 下载量：11,600,000 → "1160 万"；不到一万就原样
fn wan(n: f64) -> String {
    if n >= 10000.0 {
        let v = n / 10000.0;
        if v >= 100.0 {
            format!("{v:.0} 万")
        } else {
            format!("{v:.1} 万")
        }
    } else {
        format!("{n:.0}")
    }
}

fn empty(t: &tok::Theme, s: &str) -> El {
    text(s.to_string())
        .font(type_::BODY)
        .color(t.text_secondary.alpha(0.6))
}

/// 一根横向占比条（磁盘去向、堆占用都用它）
fn bar(t: &tok::Theme, label: &str, frac: f32, meta: String, accent: Color) -> El {
    let w = 220.0f32;
    row()
        .w_full()
        .h(22.0)
        .gap(10.0)
        .center_y()
        .child(
            text(label.to_string())
                .font(type_::LABEL)
                .color(t.text_secondary.alpha(0.9))
                .w(96.0),
        )
        .child(
            el()
                .w(w)
                .h(6.0)
                .radius(3.0)
                .fill(t.control_track)
                .child(
                    el()
                        .w(w * frac.clamp(0.02, 1.0))
                        .h(6.0)
                        .radius(3.0)
                        .linear_gradient(1.5708, [(0.0, accent), (1.0, accent.alpha(0.45))]),
                ),
        )
        .child(spacer())
        .child(
            text(meta)
                .font(type_::MONO_CAPTION.mono())
                .color(t.text_secondary.alpha(0.85)),
        )
}

fn page_root(children: Vec<El>) -> El {
    let mut c = col().w_full().h_full().padding(16.0).gap(12.0);
    for x in children {
        c = c.child(x);
    }
    c
}

fn need_server(t: &tok::Theme) -> El {
    page_root(vec![card(
        "no-server",
        t,
        "先在左边选一台服务器",
        "",
        Color::WHITE.alpha(0.3),
        560.0,
        vec![note(t, "左边列表里点一下服务器名字，这一页才有内容。")],
    )])
}

// ---------------------------------------------------------------- 各页签

fn page_pack(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let Some(pack) = page_of(snap, "pack") else {
        return page_root(vec![card("p-loading", t, "整合包", "", accent, 560.0, vec![empty(t, "正在读整合包信息…")])]);
    };
    let name = s_of(pack, "name");
    let loader = s_of(pack, "loader");
    let mc = s_of(pack, "minecraft");
    let lv = s_of(pack, "loader_version");
    let installed = s_of(pack, "installed_version");
    let latest = s_of(pack, "latest_version");
    let update = walk(pack, "update_available").and_then(|v| v.as_bool()).unwrap_or(false);
    let mut rows = vec![
        kv(t, "整合包", if name.is_empty() { "（没有装整合包）".into() } else { name }),
        kv(t, "版本", format!("{installed}{}", if update { format!("   →   {latest} 可更新") } else { String::new() })),
        kv(t, "运行环境", format!("{loader} {lv} · Minecraft {mc}")),
        kv(t, "下载/关注", format!("{} · {} 关注", wan(n_of(pack, "downloads")), n_of(pack, "follows"))),
    ];
    let desc = s_of(pack, "description");
    if !desc.is_empty() {
        rows.push(note(t, &desc.chars().take(160).collect::<String>()));
    }
    let mut mods_rows = Vec::new();
    if let Some(mods) = page_of(snap, "mods") {
        let list = arr_of(mods, "mods");
        mods_rows.push(kv(
            t,
            "已装",
            format!("{} 个 · 共 {}", n_of(mods, "count"), hb(n_of(mods, "total_bytes"))),
        ));
        if list.is_empty() {
            mods_rows.push(empty(t, "mods/ 里还没有 jar。"));
        }
        for (i, m) in list.iter().take(10).enumerate() {
            mods_rows.push(item(
                t,
                format!("mod-{i}"),
                s_of(m, "name"),
                format!("{} · {}", s_of(m, "version"), hb(n_of(m, "size"))),
                Some(walk(m, "enabled").and_then(|v| v.as_bool()).unwrap_or(true)),
            ));
        }
        if list.len() > 10 {
            mods_rows.push(note(t, &format!("还有 {} 个没显示（面板的整合包页可以看全）", list.len() - 10)));
        }
    }
    page_root(vec![
        card("pack-card", t, "整合包", &s_of(pack, "slug"), accent, 820.0, rows),
        card("pack-mods", t, "模组清单", &format!("{} 个", n_of(mods_count(snap), "count")), accent, 820.0, mods_rows),
    ])
}

fn mods_count(snap: &Shared) -> &Value {
    page_of(snap, "mods").unwrap_or(&Value::Null)
}

fn page_players(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let Some(p) = page_of(snap, "players") else {
        return page_root(vec![card("pl-loading", t, "玩家", "", accent, 560.0, vec![empty(t, "正在读在线玩家…")])]);
    };
    let online = n_of(p, "online");
    let max = n_of(p, "max");
    let names = arr_of(p, "names");
    let mut left = vec![kv(t, "在线", format!("{online:.0} / {max:.0}"))];
    if names.is_empty() {
        left.push(empty(t, "现在没有人在线。"));
    } else {
        for (i, n) in names.iter().take(14).enumerate() {
            let who = n.as_str().unwrap_or("").to_string();
            left.push(item(t, format!("pl-{i}"), who, String::new(), Some(true)));
        }
    }
    let mut right = vec![];
    let wl = page_of(snap, "whitelist").map(|v| arr_of(v, "names").len()).unwrap_or(0);
    let ops = page_of(snap, "ops").map(|v| arr_of(v, "names").len()).unwrap_or(0);
    right.push(kv(t, "白名单", format!("{wl} 人")));
    for (i, n) in page_of(snap, "whitelist").map(|v| arr_of(v, "names")).unwrap_or(&[]).iter().take(8).enumerate() {
        right.push(item(t, format!("wl-{i}"), n.as_str().unwrap_or("").to_string(), String::new(), None));
    }
    right.push(kv(t, "管理员", format!("{ops} 人")));
    for (i, n) in page_of(snap, "ops").map(|v| arr_of(v, "names")).unwrap_or(&[]).iter().take(8).enumerate() {
        right.push(item(t, format!("op-{i}"), n.as_str().unwrap_or("").to_string(), String::new(), None));
    }
    page_root(vec![row()
        .w_full()
        .gap(12.0)
        .child(card("pl-online", t, "在线玩家", "", accent, 404.0, left))
        .child(card("pl-lists", t, "白名单 / 管理员", "", accent, 404.0, right))])
}

fn page_plugins(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let mut left = vec![];
    if let Some(pl) = page_of(snap, "plugins") {
        left.push(kv(t, "已装", format!("{} 个 · {}", n_of(pl, "count"), hb(n_of(pl, "total_bytes")))));
        if walk(pl, "can_install").and_then(|v| v.as_bool()) == Some(false) {
            left.push(note(t, "这个服务端是 Fabric，装不了 Bukkit 系插件（插件只能装在 Paper/Purpur/Spigot 上）。"));
        }
        let list = arr_of(pl, "plugins");
        if list.is_empty() {
            left.push(empty(t, "plugins/ 是空的。"));
        }
        for (i, x) in list.iter().take(9).enumerate() {
            left.push(item(
                t,
                format!("plugin-{i}"),
                s_of(x, "name"),
                format!("{} · {}", s_of(x, "version"), hb(n_of(x, "size"))),
                Some(walk(x, "enabled").and_then(|v| v.as_bool()).unwrap_or(true)),
            ));
        }
    } else {
        left.push(empty(t, "正在读插件…"));
    }
    let mut right = vec![];
    if let Some(rec) = page_of(snap, "recommend") {
        right.push(kv(t, "推荐组", format!("{} · 已装 {}/{}", s_of(rec, "group"), n_of(rec, "installed_count"), n_of(rec, "total"))));
        for (i, x) in arr_of(rec, "items").iter().take(8).enumerate() {
            right.push(item(
                t,
                format!("rec-{i}"),
                s_of(x, "title"),
                if walk(x, "installed").and_then(|v| v.as_bool()).unwrap_or(false) { "已装".into() } else { s_of(x, "downloads") },
                None,
            ));
        }
    } else {
        right.push(empty(t, "正在读推荐…"));
    }
    page_root(vec![row()
        .w_full()
        .gap(12.0)
        .child(card("plg-installed", t, "已装插件", "", accent, 404.0, left))
        .child(card("plg-recommend", t, "推荐", "", accent, 404.0, right))])
}

fn page_tools(snap: &Shared, t: &tok::Theme, accent: Color, server: Option<&Server>) -> El {
    let Some(_srv) = server else { return need_server(t) };
    let Some(tools) = page_of(snap, "tools") else {
        return page_root(vec![card("tl-loading", t, "工具", "", accent, 560.0, vec![empty(t, "正在统计磁盘/端口…")])]);
    };
    let mut disk = vec![kv(t, "目录", hb(n_of(tools, "disk.used")))];
    let sizes = walk(tools, "sizes").and_then(|v| v.as_object());
    if let Some(map) = sizes {
        // 面板给的 sizes 单位是 MB（不是字节），别拿 hb() 去格式化
        let total: f64 = map.values().filter_map(|v| v.as_f64()).sum::<f64>().max(1.0);
        let mut items: Vec<(&String, f64)> = map.iter().map(|(k, v)| (k, v.as_f64().unwrap_or(0.0))).collect();
        items.sort_by(|a, b| b.1.total_cmp(&a.1));
        for (k, v) in items.iter().take(8) {
            disk.push(bar(t, k, (v / total) as f32, hm(*v), accent));
        }
    }
    let mut ports = vec![];
    if let Some(p) = walk(tools, "ports") {
        for k in ["game", "rcon"] {
            if let Some(x) = p.get(k) {
                ports.push(kv(
                    t,
                    if k == "game" { "游戏端口" } else { "RCON" },
                    format!("{}  {}", s_of(x, "port"), if walk(x, "in_use").and_then(|v| v.as_bool()).unwrap_or(false) { "占用中" } else { "空闲" }),
                ));
            }
        }
    }
    ports.push(kv(t, "崩溃报告", format!("{} 份", arr_of(tools, "crashes").len())));
    ports.push(kv(t, "日志文件", format!("{} 个", arr_of(tools, "logs").len())));
    let mut mem = vec![];
    if let Some(m) = page_of(snap, "memory") {
        mem.push(kv(t, "已用堆", hm(n_of(m, "live.heap_used_mb"))));
        mem.push(kv(t, "堆上限", hm(n_of(m, "live.heap_max_mb"))));
        mem.push(kv(t, "进程 RSS", hm(n_of(m, "live.rss_mb"))));
        mem.push(kv(t, "堆模式", s_of(m, "live.mode")));
        for a in arr_of(m, "advice").iter().take(3) {
            mem.push(note(t, &format!("· {}", s_of(a, "title"))));
        }
    } else {
        mem.push(empty(t, "服务没在跑时读不到堆用量。"));
    }
    page_root(vec![
        row()
            .w_full()
            .gap(12.0)
            .child(card("tl-disk", t, "磁盘都去哪了", &hb(n_of(tools, "disk.total")), accent, 404.0, disk))
            .child(card("tl-ports", t, "端口 / 日志", "", accent, 404.0, ports)),
        card("tl-mem", t, "内存怎么用的", "", accent, 820.0, mem),
    ])
}

fn page_host(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let mut left = vec![];
    if let Some(h) = page_of(snap, "host") {
        left.push(kv(t, "守护进程", if walk(h, "alive").and_then(|v| v.as_bool()).unwrap_or(false) { "在跑".into() } else { "没跑".into() }));
        left.push(kv(t, "已运行", format!("{} 秒", n_of(h, "uptime_s"))));
        left.push(kv(t, "巡检间隔", format!("{} 秒", n_of(h, "tick_s"))));
        for inst in arr_of(h, "instances").iter().take(4) {
            left.push(item(
                t,
                format!("h-{}", s_of(inst, "name")),
                s_of(inst, "name"),
                format!("{} · 下次重启 {}", if walk(inst, "auto_start").and_then(|v| v.as_bool()).unwrap_or(false) { "自启" } else { "手动" }, s_of(inst, "next_restart")),
                Some(walk(inst, "running").and_then(|v| v.as_bool()).unwrap_or(false)),
            ));
        }
    } else {
        left.push(empty(t, "面板没在跑守护进程。"));
    }
    let mut right = vec![];
    if let Some(b) = page_of(snap, "backups") {
        right.push(kv(t, "备份", format!("{} 份 · {}", n_of(b, "count"), hb(n_of(b, "bytes")))));
        for (i, x) in arr_of(b, "backups").iter().take(6).enumerate() {
            right.push(item(t, format!("bk-{i}"), s_of(x, "name"), hb(n_of(x, "size")), None));
        }
    }
    if let Some(p) = page_of(snap, "policy").and_then(|v| walk(v, "policy")) {
        right.push(kv(t, "开机自启", s_of(p, "auto_start")));
        right.push(kv(t, "崩溃重启", s_of(p, "auto_restart")));
        right.push(kv(t, "每小时上限", s_of(p, "restart_burst")));
        right.push(kv(t, "保留备份", s_of(p, "keep_backups")));
    }
    page_root(vec![row()
        .w_full()
        .gap(12.0)
        .child(card("h-state", t, "托管状态", "", accent, 404.0, left))
        .child(card("h-backup", t, "备份与策略", "", accent, 404.0, right))])
}

fn page_settings(snap: &Shared, t: &tok::Theme, accent: Color, server: Option<&Server>) -> El {
    let Some(srv) = server else { return need_server(t) };
    let mut inst = vec![
        kv(t, "实例", srv.name.clone()),
        kv(t, "堆内存", srv.memory.clone()),
        kv(t, "端口", srv.port.to_string()),
        kv(t, "Java", s_of(page_of(snap, "detail").unwrap_or(&Value::Null), "java")),
        kv(t, "目录", s_of(page_of(snap, "detail").unwrap_or(&Value::Null), "path")),
    ];
    inst.push(note(t, "改了要重启才生效"));
    inst.push(note(t, "堆内存写法：6G / 6144 / 5120M（裸数字按 MB）"));
    let mut props = vec![];
    if let Some(p) = page_of(snap, "props") {
        for (label, key) in [
            ("MOTD", "motd"),
            ("最大玩家", "max-players"),
            ("正版验证", "online-mode"),
            ("端口", "server-port"),
            ("难度", "difficulty"),
            ("视距", "view-distance"),
        ] {
            props.push(kv(t, label, s_of(p, &format!("properties.{key}"))));
        }
    } else {
        props.push(empty(t, "读不到 server.properties。"));
    }
    let mut upd = vec![];
    if let Some(u) = page_of(snap, "update") {
        let newer = walk(u, "newer").and_then(|v| v.as_bool()).unwrap_or(false);
        upd.push(kv(t, "当前", s_of(u, "current")));
        upd.push(kv(t, "最新", s_of(u, "latest")));
        upd.push(kv(t, "状态", if newer { "有新版本，可以更新".into() } else { "已经是最新".into() }));
        let notes = s_of(u, "notes");
        if !notes.is_empty() {
            let brief: String = notes.lines().filter(|l| !l.trim().is_empty()).take(4).collect::<Vec<_>>().join("  ");
            upd.push(note(t, &brief.chars().take(220).collect::<String>()));
        }
        upd.push(note(t, "更新要看命令行：mcauto upgrade（默认只提示不自动换包）"));
    } else {
        upd.push(empty(t, "还没查过更新。"));
    }
    page_root(vec![
        row()
            .w_full()
            .gap(12.0)
            .child(card("st-inst", t, "实例设置", "", accent, 404.0, inst))
            .child(card("st-props", t, "服务器属性", "只读", accent, 404.0, props)),
        card("st-upd", t, "关于与更新", &format!("v{VERSION}"), accent, 820.0, upd),
    ])
}

fn page_discover(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let Some(s) = page_of(snap, "search") else {
        return page_root(vec![card("dc-loading", t, "发现", "", accent, 560.0, vec![empty(t, "正在搜整合包…")])]);
    };
    let packs = arr_of(s, "packs");
    let mut rows = vec![kv(t, "共", format!("{} 个服务端整合包（按下载量）", n_of(s, "total")))];
    if packs.is_empty() {
        rows.push(empty(t, "没搜到。"));
    }
    for (i, p) in packs.iter().take(10).enumerate() {
        rows.push(item(
            t,
            format!("dc-{i}"),
            s_of(p, "title"),
            format!("{} · {}", wan(n_of(p, "downloads")), s_of(p, "loaders")),
            walk(p, "server_ok").and_then(|v| v.as_bool()),
        ));
    }
    rows.push(note(t, "在面板的「发现」页可以直接装；这里先只看。"));
    page_root(vec![card("dc-list", t, "发现 · 优化向整合包", "Modrinth", accent, 820.0, rows)])
}

fn page_tasks(snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let mut rows = vec![];
    match page_of(snap, "tasks") {
        Some(Value::Array(list)) if !list.is_empty() => {
            for (i, x) in list.iter().take(10).enumerate() {
                let frac = n_of(x, "percent") / 100.0;
                rows.push(item(
                    t,
                    format!("tk-{i}"),
                    s_of(x, "title"),
                    format!("{} · {:.0}%", s_of(x, "state"), frac * 100.0),
                    Some(s_of(x, "state") == "done"),
                ));
            }
        }
        _ => rows.push(empty(t, "没有正在跑的任务。装整合包、换版本、跑分都会在这里排队。")),
    }
    page_root(vec![card("tk-list", t, "任务", "", accent, 820.0, rows)])
}

fn page_info(snap: &Shared, t: &tok::Theme, accent: Color, server: Option<&Server>) -> El {
    let Some(srv) = server else { return need_server(t) };
    let detail = page_of(snap, "detail").cloned().unwrap_or(Value::Null);
    let left = vec![
        kv(t, "名称", srv.name.clone()),
        kv(t, "运行中", if srv.running { "是".into() } else { "否".into() }),
        kv(t, "PID", walk(&detail, "pid").map(|v| v.to_string()).unwrap_or_default()),
        kv(t, "加载器", srv.loaders.clone()),
        kv(t, "MC", srv.minecraft.clone()),
        kv(t, "堆", srv.memory.clone()),
        kv(t, "端口", srv.port.to_string()),
        kv(t, "RCON", s_of(&detail, "rcon_port")),
        kv(t, "创建", s_of(&detail, "created")),
        kv(t, "目录", s_of(&detail, "path")),
    ];
    let mut right = vec![];
    if let Some(st) = page_of(snap, "stats") {
        right.push(kv(t, "CPU", format!("{:.0}%", n_of(st, "cpu_percent"))));
        right.push(kv(t, "内存", hm(n_of(st, "rss_mb"))));
        right.push(kv(t, "线程", format!("{:.0}", n_of(st, "threads"))));
        right.push(kv(t, "运行时长", s_of(st, "uptime_text")));
        right.push(kv(t, "TPS", s_of(st, "tps")));
        right.push(kv(t, "在线", s_of(st, "players")));
    } else {
        right.push(empty(t, "服务没在跑时读不到实时指标。"));
    }
    if let Some(w) = page_of(snap, "worlds") {
        right.push(kv(t, "主世界", s_of(w, "level_name")));
        for (i, x) in arr_of(w, "worlds").iter().take(4).enumerate() {
            right.push(item(
                t,
                format!("wd-{i}"),
                s_of(x, "name"),
                format!("{} · {} 个文件", hb(n_of(x, "bytes")), n_of(x, "files")),
                None,
            ));
        }
    }
    page_root(vec![row()
        .w_full()
        .gap(12.0)
        .child(card("inf-detail", t, "实例", "", accent, 404.0, left))
        .child(card("inf-stat", t, "实时 / 世界", "", accent, 404.0, right))])
}

// ---------------------------------------------------------------- 无头场景的演示数据

fn demo_pages() -> HashMap<String, Value> {
    use serde_json::json;
    let mut m: HashMap<String, Value> = HashMap::new();
    m.insert(
        "pack".into(),
        json!({"name": "Cobblemon Official Modpack [Fabric]", "slug": "cobblemon-fabric",
               "installed_version": "1.8.4", "latest_version": "1.8.6", "update_available": true,
               "minecraft": "1.21.1", "loader": "fabric", "loader_version": "0.20.1",
               "downloads": 11600000.0, "follows": 512,
               "description": "The official modpack of the Cobblemon mod, for Fabric! 宝可梦世界，服务端只要装它的那一部分模组。"}),
    );
    m.insert(
        "mods".into(),
        json!({"count": 34, "total_bytes": 189349877.0, "mods": [
            {"name": "Cobblemon", "version": "1.8.4+1.21.1", "size": 139460608.0, "enabled": true},
            {"name": "Fabric API", "version": "0.116.19+1.21.1", "size": 2146304.0, "enabled": true},
            {"name": "Lithium", "version": "0.15.4+mc1.21.1", "size": 1048576.0, "enabled": true},
            {"name": "Krypton", "version": "0.2.8", "size": 412672.0, "enabled": true},
            {"name": "FerriteCore", "version": "7.0.3", "size": 232448.0, "enabled": true},
            {"name": "Clumps", "version": "19.0.0.1", "size": 20480.0, "enabled": true},
            {"name": "ModernFix", "version": "5.24.3+mc1.21.1", "size": 1073152.0, "enabled": true},
            {"name": "Just Enough Items", "version": "19.78.0.460", "size": 5242880.0, "enabled": true}
        ]}),
    );
    m.insert(
        "players".into(),
        json!({"online": 3, "max": 30, "names": ["Steve", "Alex", "Notch"]}),
    );
    m.insert("whitelist".into(), json!({"names": ["Steve", "Alex", "Notch", "Jeb"], "source": "rcon"}));
    m.insert("ops".into(), json!({"names": ["Steve"], "levels": {"Steve": 4}}));
    m.insert(
        "plugins".into(),
        json!({"count": 0, "total_bytes": 0.0, "loader": "fabric", "can_install": false, "plugins": []}),
    );
    m.insert(
        "recommend".into(),
        json!({"group": "整合包", "kind": "mods", "installed_count": 5, "total": 10, "items": [
            {"title": "Concurrent Chunk Management Engine", "installed": false, "downloads": "1200 万"},
            {"title": "ServerCore", "installed": false, "downloads": "640 万"},
            {"title": "FerriteCore", "installed": true, "downloads": "980 万"},
            {"title": "Krypton", "installed": true, "downloads": "760 万"},
            {"title": "Clumps", "installed": true, "downloads": "1400 万"}
        ]}),
    );
    m.insert(
        "tools".into(),
        json!({"dir": "C:/mcauto/servers/cobblemon-fabric", "disk": {"used": 189349877.0, "total": 512110190592.0},
               "sizes": {"mods": 181.0, "backups": 292.0, "libraries": 42.0, "config": 106.0, ".fabric": 143.0,
                          "world": 4.3, "versions": 17.0, "resourcepacks": 1.9, "logs": 0.5},
               "ports": {"game": {"port": 25565, "in_use": true}, "rcon": {"port": 25575, "in_use": true}},
               "crashes": [], "logs": [{"name": "latest.log"}, {"name": "2026-11-30-1.log.gz"}]}),
    );
    m.insert(
        "memory".into(),
        json!({"live": {"heap_used_mb": 518.0, "heap_max_mb": 5120.0, "rss_mb": 5693.0, "mode": "pinned"},
               "advice": [
                   {"title": "堆被钉在 5120 MB（-Xms == -Xmx），内存不会还回系统"},
                   {"title": "堆只用到 10%，配得偏大"}
               ], "balloon": {"present": false, "driver": "", "note": ""}}),
    );
    m.insert(
        "host".into(),
        json!({"alive": true, "uptime_s": 2588, "tick_s": 3.0, "instances": [
            {"name": "cobblemon-fabric", "running": true, "auto_start": true, "next_restart": "2026-12-01 04:00"},
            {"name": "paper-test", "running": true, "auto_start": true, "next_restart": "2026-12-01 04:00"}
        ], "events": []}),
    );
    m.insert(
        "backups".into(),
        json!({"count": 3, "bytes": 306184192.0, "backups": [
            {"name": "cobblemon-fabric-20261130-0540.zip", "size": 101711872.0, "reason": "定时重启 05:40"},
            {"name": "cobblemon-fabric-20261130-0539.zip", "size": 101711872.0, "reason": "自动备份"},
            {"name": "cobblemon-fabric-20261130-0538.zip", "size": 101711872.0, "reason": "自动备份"}
        ]}),
    );
    m.insert(
        "policy".into(),
        json!({"policy": {"auto_start": true, "auto_restart": true, "restart_burst": 3,
                           "keep_backups": 14, "backup_every_hours": 6, "restart_at": ["04:00"]}}),
    );
    m.insert(
        "detail".into(),
        json!({"name": "cobblemon-fabric", "running": true, "pid": 15648, "java": "jdk-21.0.13.1+2",
               "rcon_port": 25575, "created": "2026-11-30 08:37", "updated": "2026-11-30 20:07",
               "path": "C:/Users/Administrator/.mcauto/servers/cobblemon-fabric"}),
    );
    m.insert(
        "props".into(),
        json!({"running": true, "properties": {"motd": "我的世界 · 中文 MOTD ✓", "max-players": "30",
               "online-mode": "true", "server-port": "25565", "difficulty": "easy", "view-distance": "10"}}),
    );
    m.insert(
        "update".into(),
        json!({"current": VERSION, "latest": VERSION, "newer": false,
               "notes": "# mcauto 1.15.0 — 面板有了原生窗口，一键开服用 Rune 重画",
               "url": "https://github.com/woduofen-cloud/mcauto/releases/tag/v1.15.0"}),
    );
    m.insert(
        "search".into(),
        json!({"total": 128, "packs": [
            {"title": "COBBLEVERSE - Pokemon Adventure", "downloads": 1740000.0, "loaders": "fabric", "server_ok": true},
            {"title": "Create+", "downloads": 1550000.0, "loaders": "forge neoforge", "server_ok": true},
            {"title": "Cobblemon Brasil [Mobile]", "downloads": 892600.0, "loaders": "fabric", "server_ok": true},
            {"title": "Optimized fps", "downloads": 750200.0, "loaders": "forge neoforge", "server_ok": true},
            {"title": "Better MC [FABRIC] - BMC2", "downloads": 3800000.0, "loaders": "fabric", "server_ok": true},
            {"title": "Vanilla Perfected", "downloads": 2700000.0, "loaders": "fabric", "server_ok": true}
        ]}),
    );
    m.insert("tasks".into(), json!([]));
    m.insert(
        "stats".into(),
        json!({"running": true, "cpu_percent": 12.0, "rss_mb": 5693.0, "threads": 51.0,
               "uptime_text": "14分27秒", "tps": "20.0", "players": "3 / 30"}),
    );
    m.insert(
        "worlds".into(),
        json!({"level_name": "world", "worlds": [
            {"name": "world", "bytes": 4521984.0, "files": 26},
            {"name": "world_nether", "bytes": 1032192.0, "files": 8},
            {"name": "world_the_end", "bytes": 819200.0, "files": 6}
        ]}),
    );
    m
}

impl State {
    fn snapshot(&self) -> Shared {
        let guard = self.shared.lock().unwrap_or_else(|e| e.into_inner());
        Shared {
            servers: guard.servers.clone(),
            logs: guard.logs.clone(),
            system: guard.system.clone(),
            error: guard.error.clone(),
            stamp: guard.stamp,
            pending: guard.pending.clone(),
            notice: guard.notice.clone(),
            pages: guard.pages.clone(),
        }
    }

    /// 把"我现在在看第几页、哪个实例"写给后台线程。
    /// 视图里只有 on_press 闭包能拿到 &mut State，所以每次点击都顺手同步一次。
    fn sync_focus(&self) {
        if let Ok(mut f) = self.focus.lock() {
            *f = (self.tab, self.selected);
        }
    }

    fn current(&self) -> Option<Server> {
        let guard = self.shared.lock().unwrap_or_else(|e| e.into_inner());
        guard.servers.get(self.selected).cloned()
    }
}

// ---------------------------------------------------------------- HTTP

/// 极简 GET：只够打本地面板。返回 (状态码, body)。
///
/// 不用 reqwest/ureq 是刻意的——这个 exe 要能在断网的 Server 上编译，
/// 少一个依赖就少一份 C 工具链的麻烦。
fn http_get(path: &str) -> Result<(u16, String), String> {
    let mut stream = TcpStream::connect("127.0.0.1:8413").map_err(|e| format!("连不上面板：{e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(6)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(6)));
    let req = format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1:8413\r\nConnection: close\r\n\r\n");
    stream.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).map_err(|e| e.to_string())?;
    parse_response(&raw)
}

fn http_post(path: &str) -> Result<(u16, String), String> {
    let mut stream = TcpStream::connect("127.0.0.1:8413").map_err(|e| format!("连不上面板：{e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(6)));
    let req = format!(
        "POST {path} HTTP/1.1\r\nHost: 127.0.0.1:8413\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).map_err(|e| e.to_string())?;
    parse_response(&raw)
}

fn parse_response(raw: &[u8]) -> Result<(u16, String), String> {
    let split = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or_else(|| "响应头没读完".to_string())?;
    let head = String::from_utf8_lossy(&raw[..split]).to_string();
    let body = raw[split + 4..].to_vec();
    let code = head
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse::<u16>().ok())
        .ok_or_else(|| "响应状态行看不懂".to_string())?;
    let chunked = head.to_ascii_lowercase().contains("transfer-encoding: chunked");
    let body = if chunked { dechunk(&body) } else { body };
    Ok((code, String::from_utf8_lossy(&body).to_string()))
}

fn dechunk(body: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut rest = body;
    while let Some(pos) = rest.windows(2).position(|w| w == b"\r\n") {
        let size_line = String::from_utf8_lossy(&rest[..pos]).to_string();
        let size = usize::from_str_radix(size_line.trim().split(';').next().unwrap_or("0"), 16)
            .unwrap_or(0);
        if size == 0 {
            break;
        }
        let start = pos + 2;
        let end = (start + size).min(rest.len());
        out.extend_from_slice(&rest[start..end]);
        rest = &rest[(end + 2).min(rest.len())..];
    }
    out
}

// ---------------------------------------------------------------- 轮询

fn spawn_pollers(state: Arc<Mutex<Shared>>, waker: Waker, initial_selected: Arc<Mutex<usize>>) {
    // 列表 + 系统指标
    {
        let shared = Arc::clone(&state);
        let waker = waker.clone();
        thread::spawn(move || {
            let mut last_system = Instant::now() - Duration::from_secs(60);
            loop {
                let mut changed = false;
                match http_get("/api/instances") {
                    Ok((200, body)) => match serde_json::from_str::<serde_json::Value>(&body) {
                        Ok(v) => {
                            let list = parse_servers(&v);
                            trace(&format!("instances: {} 个", list.len()));
                            let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                            guard.servers = list;
                            guard.error = None;
                            guard.stamp += 1;
                            changed = true;
                        }
                        Err(err) => {
                            let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                            guard.error = Some(format!("面板返回的数据看不懂：{err}"));
                            guard.stamp += 1;
                        }
                    },
                    Ok((code, _)) => {
                        let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                        guard.error = Some(format!("面板回了 HTTP {code}"));
                        guard.stamp += 1;
                    }
                    Err(err) => {
                        let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                        guard.error = Some(err);
                        guard.stamp += 1;
                    }
                }
                if last_system.elapsed() > Duration::from_secs(3) {
                    last_system = Instant::now();
                    if let Ok((200, body)) = http_get("/api/system")
                        && let Ok(v) = serde_json::from_str::<serde_json::Value>(&body)
                    {
                        let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                        guard.system = parse_system(&v);
                        changed = true;
                    }
                }
                if changed {
                    waker();
                }
                thread::sleep(POLL_LIST);
            }
        });
    }
    // 日志尾巴（跟着当前选中的服务器走）
    {
        let shared = Arc::clone(&state);
        let waker = waker.clone();
        thread::spawn(move || loop {
            let name = {
                let guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.servers.get(*initial_selected.lock().unwrap_or_else(|e| e.into_inner())).map(|s| s.name.clone())
            };
            if let Some(name) = name {
                let path = format!("/api/instances/{name}/logs?tail={TAIL_LINES}");
                if let Ok((200, body)) = http_get(&path)
                    && let Ok(v) = serde_json::from_str::<serde_json::Value>(&body)
                {
                    let new_logs = v
                        .get("lines")
                        .and_then(|l| l.as_array())
                        .map(|arr| arr.iter().filter_map(|x| x.as_str().map(str::to_string)).collect::<Vec<_>>())
                        .unwrap_or_default();
                    let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                    trace(&format!("logs: {} 行", new_logs.len()));
                    if guard.logs != new_logs {
                        guard.logs = new_logs;
                        guard.stamp += 1;
                        drop(guard);
                        waker.clone()();
                    }
                }
            }
            thread::sleep(POLL_LOGS);
        });
    }
    // 待执行动作
    {
        let shared = Arc::clone(&state);
        let waker = waker.clone();
        thread::spawn(move || loop {
            let job = {
                let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.pending.take()
            };
            if let Some((name, action)) = job {
                let path = format!("/api/instances/{name}/{}", action.path());
                let message = match http_post(&path) {
                    Ok((200 | 202, _)) => format!("{} · {} 已发出", name, action.verb()),
                    Ok((code, body)) => {
                        let detail = serde_json::from_str::<serde_json::Value>(&body)
                            .ok()
                            .and_then(|v| v.get("detail").and_then(|d| d.as_str()).map(str::to_string))
                            .unwrap_or_else(|| format!("HTTP {code}"));
                        format!("{} {} 失败：{}", name, action.verb(), detail)
                    }
                    Err(err) => format!("{} {} 失败：{}", name, action.verb(), err),
                };
                let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.notice = Some(message);
                guard.stamp += 1;
                drop(guard);
                waker();
            }
            thread::sleep(Duration::from_millis(120));
        });
    }
}

fn parse_servers(v: &serde_json::Value) -> Vec<Server> {
    let mut out = Vec::new();
    if let Some(items) = v.as_array() {
        for item in items {
            out.push(Server {
                name: str_of(item, "name"),
                loaders: str_of(item, "loaders"),
                minecraft: str_of(item, "minecraft"),
                memory: str_of(item, "memory"),
                port: item.get("port").and_then(|p| p.as_u64()).unwrap_or(0) as u16,
                running: item.get("running").and_then(|r| r.as_bool()).unwrap_or(false),
                pid: item.get("pid").and_then(|p| p.as_u64()).map(|p| p as u32),
            });
        }
    }
    out
}

fn parse_system(v: &serde_json::Value) -> System {
    let disk = v.get("disk");
    System {
        cpu_percent: v.get("cpu_percent").and_then(|c| c.as_f64()),
        cpu_count: v.get("cpu_count").and_then(|c| c.as_u64()).unwrap_or(0) as u32,
        mem_used_mb: v.get("mem_used_mb").and_then(|c| c.as_f64()).unwrap_or(0.0),
        mem_total_mb: v.get("mem_total_mb").and_then(|c| c.as_f64()).unwrap_or(0.0),
        disk_free_gb: disk
            .and_then(|d| d.get("free"))
            .and_then(|f| f.as_f64())
            .map(|f| f / 1024.0 / 1024.0 / 1024.0)
            .unwrap_or(0.0),
        disk_total_gb: disk
            .and_then(|d| d.get("total"))
            .and_then(|f| f.as_f64())
            .map(|f| f / 1024.0 / 1024.0 / 1024.0)
            .unwrap_or(0.0),
        host: str_of(v, "host"),
    }
}

/// 排查用：MCAUTO_CLIENT_TRACE=1 时把每次轮询的结果打到 stderr。
/// 界面被 Rune 接管以后，光看窗口分不清"没数据"和"没连上"。
fn trace(message: &str) {
    if std::env::var_os("MCAUTO_CLIENT_TRACE").is_some() {
        eprintln!("[client] {message}");
    }
}

fn str_of(v: &serde_json::Value, key: &str) -> String {
    v.get(key).and_then(|x| x.as_str()).unwrap_or("").to_string()
}

// ---------------------------------------------------------------- 绘制

fn chip(label: &'static str, primary: bool, t: &tok::Theme, accent: Color) -> El {
    // 苹果那种按键：底是半透明白（0.06 / 0.16），1px 极淡描边，连续圆角，
    // 一层几乎看不见的接触阴影；强调色只染文字，不铺满整块——
    // 一整块高饱和会把页面的视觉重心全抢走。
    row()
        .role("button")
        .label(label)
        .focusable(true)
        .h(28.0)
        .px(13.0)
        .radius(10.0)
        .continuous_corners()
        .center()
        // 苹果那种按键不是纯色块：上面亮、下面暗，一层极淡的"糖衣"高光。
        // 用竖向渐变做这个，比加内阴影便宜，而且在暗色底上很自然。
        .linear_gradient(
            1.5708,
            [
                (0.0, Color::WHITE.alpha(if primary { 0.20 } else { 0.10 })),
                (1.0, Color::WHITE.alpha(if primary { 0.10 } else { 0.04 })),
            ],
        )
        .border(
            1.0,
            if primary {
                accent.alpha(0.45)
            } else {
                Color::WHITE.alpha(0.10)
            },
        )
        .shadow(0.0, 6.0, Color::BLACK.alpha(0.28))
        .child(
            text(label)
                .font(TextStyle::new(12.5, 560.0))
                .color(if primary { accent } else { t.text.alpha(0.9) }),
        )
}

fn status_dot(running: bool, t: &tok::Theme) -> El {
    let colour = if running { Color { r: 0.20, g: 0.78, b: 0.45, a: 1.0 } } else { t.text_secondary.alpha(0.5) };
    el().size(7.0, 7.0).radius(3.5).fill(colour)
}


// ---------------------------------------------------------------- 配色

/// 一套配色。刻意把"底色 / 玻璃 / 金属 / 强调"分开：高级感不靠高饱和，
/// 靠层次——底色很暗、玻璃很淡、金属只出现在一两条细线上。
#[derive(Clone, Copy)]
struct Pal {
    name: &'static str,
    bg_top: Color,
    bg_bottom: Color,
    glass: Color,
    accent: Color,
    accent2: Color,
    /// 金属渐变的三段：暗端 → 高光 → 亮端
    metal: [Color; 3],
}

/// Rune 的 `Color` 是**线性** sRGB（`rune-core/src/color.rs` 第一行就写着
/// "Colour in linear sRGB"），所以设计稿上的 `#0C0D10` 不能直接 `/255` 丢进去——
/// 0.047 会被当成线性值，显示时再编码一次，整块界面就漂白成中灰。
/// 这里做一次 sRGB→线性 的精确解码。
fn srgb_to_linear(v: u8) -> f32 {
    let s = v as f32 / 255.0;
    if s <= 0.04045 {
        s / 12.92
    } else {
        ((s + 0.055) / 1.055).powf(2.4)
    }
}

fn c(r: u8, g: u8, b: u8, a: f32) -> Color {
    Color {
        r: srgb_to_linear(r),
        g: srgb_to_linear(g),
        b: srgb_to_linear(b),
        a,
    }
}

/// 六套配色。名字可以在 `MCAUTO_CLIENT_PALETTE` 里选，也可以截图时用 `--scene` 前缀指定。
fn palettes() -> [Pal; 6] {
    [
        Pal {
            name: "镜面",
            bg_top: c(0x0C, 0x0D, 0x10, 1.0),
            bg_bottom: c(0x05, 0x06, 0x0A, 1.0),
            glass: Color::WHITE.alpha(0.045),
            accent: c(0xC9, 0xD3, 0xE0, 1.0),
            accent2: c(0x7E, 0x8C, 0xA3, 1.0),
            metal: [
                c(0x5A, 0x64, 0x72, 1.0),
                c(0xED, 0xF2, 0xF8, 1.0),
                c(0x80, 0x8C, 0x9E, 1.0),
            ],
        },
        Pal {
            name: "极光",
            bg_top: c(0x0A, 0x0B, 0x14, 1.0),
            bg_bottom: c(0x06, 0x07, 0x10, 1.0),
            glass: Color::WHITE.alpha(0.045),
            accent: c(0xA7, 0x8B, 0xFA, 1.0),
            accent2: c(0x22, 0xD3, 0xEE, 1.0),
            metal: [
                c(0x7C, 0x5C, 0xFF, 1.0),
                c(0xC4, 0xB5, 0xFD, 1.0),
                c(0x22, 0xD3, 0xEE, 1.0),
            ],
        },
        Pal {
            name: "樱雾",
            bg_top: c(0x12, 0x0B, 0x12, 1.0),
            bg_bottom: c(0x0A, 0x07, 0x0C, 1.0),
            glass: Color::WHITE.alpha(0.05),
            accent: c(0xF9, 0xA8, 0xD4, 1.0),
            accent2: c(0xFD, 0xBA, 0x74, 1.0),
            metal: [
                c(0xB0, 0x6A, 0x8E, 1.0),
                c(0xFF, 0xD9, 0xEC, 1.0),
                c(0xF4, 0xA7, 0xC3, 1.0),
            ],
        },
        Pal {
            name: "森野",
            bg_top: c(0x08, 0x12, 0x0E, 1.0),
            bg_bottom: c(0x05, 0x0A, 0x08, 1.0),
            glass: Color::WHITE.alpha(0.045),
            accent: c(0x6E, 0xE7, 0xB7, 1.0),
            accent2: c(0xA3, 0xE6, 0x35, 1.0),
            metal: [
                c(0x2F, 0x7D, 0x5C, 1.0),
                c(0xC7, 0xF9, 0xDC, 1.0),
                c(0x7B, 0xC4, 0x7F, 1.0),
            ],
        },
        Pal {
            name: "琥珀",
            bg_top: c(0x12, 0x0D, 0x07, 1.0),
            bg_bottom: c(0x0A, 0x07, 0x04, 1.0),
            glass: Color::WHITE.alpha(0.05),
            accent: c(0xF5, 0xB0, 0x4B, 1.0),
            accent2: c(0xF9, 0x73, 0x16, 1.0),
            metal: [
                c(0x8A, 0x5A, 0x22, 1.0),
                c(0xFF, 0xE0, 0xA3, 1.0),
                c(0xE0, 0x8B, 0x2E, 1.0),
            ],
        },
        Pal {
            name: "石墨",
            bg_top: c(0x0E, 0x0E, 0x11, 1.0),
            bg_bottom: c(0x08, 0x08, 0x0A, 1.0),
            glass: Color::WHITE.alpha(0.04),
            accent: c(0x94, 0xA3, 0xB8, 1.0),
            accent2: c(0x64, 0x74, 0x8B, 1.0),
            metal: [
                c(0x3F, 0x46, 0x50, 1.0),
                c(0xB9, 0xC2, 0xCE, 1.0),
                c(0x6B, 0x74, 0x80, 1.0),
            ],
        },
    ]
}

fn pal() -> Pal {
    let want = std::env::var("MCAUTO_CLIENT_PALETTE").unwrap_or_default();
    let all = palettes();
    for p in all.iter() {
        if !want.is_empty() && (p.name == want || want.contains(p.name)) {
            return *p;
        }
    }
    // 默认"极光"：紫青对比最稳，也是面板的默认配色
    all[1]
}

/// 金属渐变：暗 → 高光 → 亮。角度 0 = 从上到下，`std::f32::consts::PI / 2` = 从左到右。
fn metal_h(pal: &Pal) -> [(f32, Color); 3] {
    [(0.0, pal.metal[0]), (0.5, pal.metal[1]), (1.0, pal.metal[2])]
}

#[allow(dead_code)]
/// 一块"镜面玻璃"：半透明底 + 1px 极淡描边 + 连续圆角 + 真模糊 + 分层投影。
fn glass_sheet(pal: &Pal, radius: f32, blur: f32) -> El {
    el()
        .radius(radius)
        .continuous_corners()
        .clip_rounded(radius)
        .fill(pal.glass)
        .border(1.0, Color::WHITE.alpha(0.07))
        .backdrop_blur(blur)
        .box_shadow(Shadow::core_animation(0.0, 1.0, 2.0, Color::BLACK.alpha(0.35)))
        .box_shadow(Shadow::core_animation(0.0, 12.0, 24.0, Color::BLACK.alpha(0.30)))
}

fn sidebar(s: &State, snap: &Shared, t: &tok::Theme, accent: Color, pal: &Pal) -> El {
    let mut list = col().key("servers").w_full().gap(2.0);
    for (index, server) in snap.servers.iter().enumerate() {
        let on = index == s.selected;
        let initial = server.name.chars().next().unwrap_or('?').to_uppercase().to_string();
        let meta = if server.loaders.is_empty() {
            server.minecraft.clone()
        } else {
            format!("{} · {}", server.loaders, server.minecraft)
        };
        list = list.child(
            row()
                .key(format!("server-{index}"))
                .role("button")
                .label(server.name.clone())
                .focusable(true)
                .w_full()
                .h(ROW_H)
                .px(tok::radius::MD)
                .gap(tok::radius::MD)
                .radius(tok::radius::SM)
                .center_y()
                .fill(if on { accent.alpha(0.16) } else { Color::TRANSPARENT })
                .child(
                    el()
                        .size(26.0, 26.0)
                        .radius(tok::radius::SM)
                        .center()
                        .fill(if on { accent.alpha(0.9) } else { t.control_off })
                        .child(
                            text(initial)
                                .font(type_::LABEL)
                                .color(if on { Color::WHITE } else { t.text_secondary }),
                        ),
                )
                .child(
                    col()
                        .grow(1.0)
                        .gap(1.0)
                        .child(
                            text(server.name.clone())
                                .font(type_::TITLE)
                                .color(if on { t.text } else { t.text })
                                .truncate(),
                        )
                        .child(
                            text(format!("{meta} · {}", server.memory))
                                .font(type_::LABEL)
                                .color(t.text_secondary)
                                .truncate(),
                        ),
                )
                .child(status_dot(server.running, t))
                .on_press(move |st: &mut State| {
                    st.selected = index;
                    if let Ok(mut sel) = st.selected_shared().lock() {
                        *sel = index;
                    }
                    st.sync_focus();
                }),
        );
    }

    let sys = &snap.system;
    let cpu = match sys.cpu_percent {
        Some(p) => format!("{p:.0}%"),
        None => "—".to_string(),
    };
    let mem = if sys.mem_total_mb > 0.0 {
        format!("{:.1} / {:.0} GB", sys.mem_used_mb / 1024.0, sys.mem_total_mb / 1024.0)
    } else {
        "—".to_string()
    };
    let disk = if sys.disk_total_gb > 0.0 {
        format!("{:.0} / {:.0} GB", sys.disk_free_gb, sys.disk_total_gb)
    } else {
        "—".to_string()
    };

    col()
        .key("sidebar")
        .w(SIDEBAR_W)
        .h_full()
        .padding(tok::space::S3)
        .gap(tok::space::S3)
        .fill(pal.glass)
        .backdrop_blur(14.0)
        .child(
            row()
                .w_full()
                .gap(tok::radius::MD)
                .center_y()
                .child(el().size(22.0, 22.0).radius(6.0).fill(accent).center().child(
                    text("m").font(type_::TITLE).color(Color::WHITE),
                ))
                .child(
                    col()
                        .gap(0.0)
                        .child(text("mcauto").font(TextStyle::new(13.0, 700.0)).color(t.text))
                        .child(
                            text("Minecraft 服务端自动化")
                                .font(type_::LABEL)
                                .color(t.text_secondary),
                        ),
                ),
        )
        .child(
            // 参考 Rune 官方示例：主操作也不该是一块高饱和色块，用"图标染一点色 + 文字正常色"
            // 就够了，否则整页的视觉重心会被一个次要按钮抢走。
            row()
                .key("new-server")
                .role("button")
                .label("新建服务器")
                .focusable(true)
                .w_full()
                .h(34.0)
                .px(tok::radius::MD)
                .gap(tok::radius::MD)
                .center_y()
                .radius(tok::radius::SM)
                .on_press(|_s: &mut State| {})
                .child(
                    el()
                        .size(20.0, 20.0)
                        .radius(6.0)
                        .center()
                        .fill(accent.alpha(0.18))
                        .child(text("+").font(type_::LABEL).color(accent)),
                )
                .child(text("新建服务器").font(type_::LABEL).color(t.text)),
        )
        .child(el().h(1.0).w_full().fill(t.separator))
        .child(
            row()
                .w_full()
                .px(tok::radius::MD)
                .center_y()
                .child(
                    text(format!("服务器 · {}", snap.servers.len()))
                        .font(type_::SECTION)
                        .color(t.text_secondary.alpha(0.85)),
                ),
        )
        .child(if snap.servers.is_empty() { empty_servers(t) } else { list })
        .child(spacer())
        .child(el().h(1.0).w_full().fill(t.separator))
        .child(
            col()
                .w_full()
                .gap(3.0)
                .child(meta_line("CPU", &cpu, sys.cpu_count, t))
                .child(meta_line("内存", &mem, 0, t))
                .child(meta_line("磁盘", &disk, 0, t)),
        )
        .child(
            text(format!("v{VERSION} · {}", if sys.host.is_empty() { "本机" } else { &sys.host }))
                .font(type_::LABEL)
                .color(t.text_secondary.alpha(0.7)),
        )
}

fn meta_line(label: &'static str, value: &str, cores: u32, t: &tok::Theme) -> El {
    let mut right = value.to_string();
    if cores > 0 {
        right = format!("{value} · {cores} 线程");
    }
    row()
        .w_full()
        .gap(tok::radius::SM)
        .center_y()
        .child(text(label).font(type_::LABEL).color(t.text_secondary))
        .child(spacer())
        .child(text(right).font(type_::MONO_CAPTION.mono()).color(t.text_secondary))
}

fn empty_servers(t: &tok::Theme) -> El {
    col()
        .w_full()
        .padding(tok::space::S3)
        .gap(4.0)
        .child(text("还没有服务器").font(type_::BODY).color(t.text_secondary))
        .child(
            text("点上面的「新建服务器」，可以装整合包，也可以开纯净端。")
                .font(type_::LABEL)
                .color(t.text_secondary.alpha(0.8))
                .wrap(),
        )
}

fn topbar(server: Option<&Server>, snap: &Shared, t: &tok::Theme, accent: Color) -> El {
    let (name, pill, pill_color) = match server {
        Some(s) if s.running => (
            s.name.clone(),
            "运行中".to_string(),
            Color { r: 0.20, g: 0.78, b: 0.45, a: 1.0 },
        ),
        Some(s) => (s.name.clone(), "已停止".to_string(), t.text_secondary),
        None => ("未选择服务器".to_string(), "—".to_string(), t.text_secondary),
    };
    let meta = match server {
        Some(s) => format!(
            "{} · MC {} · {} · PID {}",
            s.loaders,
            s.minecraft,
            s.memory,
            s.pid.map(|p| p.to_string()).unwrap_or_else(|| "—".into())
        ),
        None => "从左边选一个服务器，或者新建一个".to_string(),
    };
    let running = server.map(|s| s.running).unwrap_or(false);
    let has = server.is_some();

    let mut right = row().gap(tok::radius::MD).center_y();
    if has {
        right = right.child(
            chip(if running { "停止" } else { "启动" }, !running, t, accent).on_press(move |st: &mut State| {
                st.queue_action(if running { Action::Stop } else { Action::Start });
            }),
        );
        right = right
            .child(chip("重启", false, t, accent).on_press(|st: &mut State| st.queue_action(Action::Restart)));
    }

    row()
        .key("topbar")
        .w_full()
        .h(TOPBAR_H)
        .px(tok::space::S3)
        .gap(tok::space::S3)
        .center_y()
        .child(
            col()
                .grow(1.0)
                .gap(2.0)
                .child(
                    row()
                        .gap(tok::radius::MD)
                        .center_y()
                        .child(text(name).font(TextStyle::new(15.0, 700.0)).color(t.text))
                        .child(
                            row()
                                .h(20.0)
                                .px(8.0)
                                .radius(10.0)
                                .center()
                                .gap(5.0)
                                .fill(pill_color.alpha(0.14))
                                .child(status_dot(running, t))
                                .child(text(pill).font(type_::LABEL).color(pill_color)),
                        ),
                )
                .child(text(meta).font(type_::LABEL).color(t.text_secondary).truncate()),
        )
        .child(right)
        .child(
            if let Some(note) = &snap.notice {
                text(note.clone()).font(type_::LABEL).color(t.text_secondary)
            } else {
                text("").font(type_::LABEL)
            },
        )
}

#[allow(dead_code)]
fn tabs(s: &State, t: &tok::Theme, accent: Color) -> El {
    let mut bar = row().key("tabs").w_full().h(TABS_H).px(tok::space::S3).gap(tok::space::S6).center_y();
    for (index, (_, label)) in TABS.iter().enumerate() {
        let on = index == s.tab;
        bar = bar.child(
            col()
                .key(format!("tab-{index}"))
                .role("tab")
                .label(*label)
                .focusable(true)
                .gap(0.0)
                .h(TABS_H)
                .center()
                .child(
                    text(*label)
                        .font(if on { type_::TITLE } else { type_::BODY })
                        .color(if on { t.text } else { t.text_secondary }),
                )
                .child(if on { el().h(2.0).w_full().fill(accent) } else { el().h(2.0) })
                .on_press(move |st: &mut State| {
                    st.tab = index;
                    st.sync_focus();
                }),
        );
    }
    bar
}

fn log_line_text(raw: &str) -> (&str, String, bool) {
    // `[20:14:17] [Server thread/INFO]: xxx` —— 把时间戳和级别拆出来，正文单独上色，
    // 这样一眼能扫到 WARN/ERROR，而不用逐字读。
    let mut level = "INFO";
    let mut body = raw;
    let mut time = "";
    if let Some(close) = raw.find(']') {
        if raw.starts_with('[') {
            time = &raw[1..close];
            let rest = raw[close + 1..].trim_start();
            if let Some(after) = rest.strip_prefix('[')
                && let Some(end) = after.find(']')
            {
                let tag = &after[..end];
                if let Some(slash) = tag.rfind('/') {
                    level = tag[slash + 1..].trim();
                }
                // 原文是 [Server thread/INFO]: xxx，冒号要摘掉，否则每行都多一个冒号
                body = after[end + 1..].trim_start().trim_start_matches(':').trim_start();
            } else {
                body = rest;
            }
        }
    }
    (level, format!("{time}  {body}"), time.is_empty())
}

fn console(snap: &Shared, t: &tok::Theme) -> El {
    let mut box_ = col().key("console").w_full().grow(1.0).gap(0.0).padding(tok::space::S3).min_h(0.0);
    if snap.logs.is_empty() {
        box_ = box_.child(
            text(if snap.error.is_some() {
                "面板还没起来，或者这个服务器还没有日志。"
            } else {
                "这个服务器还没有输出。启动之后这里会实时滚。"
            })
            .font(type_::BODY)
            .color(t.text_secondary),
        );
        return box_;
    }
    let start = snap.logs.len().saturating_sub(SHOWN_LINES);
    for raw in &snap.logs[start..] {
        let (level, line, _) = log_line_text(raw);
        let colour = match level {
            "WARN" => Color { r: 0.95, g: 0.72, b: 0.30, a: 1.0 },
            "ERROR" | "FATAL" => Color { r: 0.96, g: 0.42, b: 0.42, a: 1.0 },
            _ => t.text_secondary,
        };
        box_ = box_.child(
            text(line)
                .font(type_::MONO_CAPTION.mono())
                .color(colour)
                .truncate()
                .h(17.0),
        );
    }
    box_
}

fn placeholder(name: &str, t: &tok::Theme) -> El {
    col()
        .key(format!("todo-{name}"))
        .grow(1.0)
        .w_full()
        .center()
        .gap(tok::radius::MD)
        .child(text(name).font(TextStyle::new(15.0, 600.0)).color(t.text))
        .child(
            text("这一页还在搬。控制台先通了，其余页签按「控制台 → 服务器列表 → 设置/工具」的顺序逐页移。")
                .font(type_::BODY)
                .color(t.text_secondary),
        )
}

fn statusbar(server: Option<&Server>, snap: &Shared, t: &tok::Theme) -> El {
    let port = server.map(|s| s.port.to_string()).unwrap_or_else(|| "—".into());
    let pid = server
        .and_then(|s| s.pid)
        .map(|p| p.to_string())
        .unwrap_or_else(|| "—".into());
    let mem = server.map(|s| s.memory.clone()).unwrap_or_else(|| "—".into());
    let err = snap.error.clone().unwrap_or_default();
    row()
        .key("statusbar")
        .w_full()
        .h(30.0)
        .px(tok::space::S3)
        .gap(tok::space::S6)
        .center_y()
        .fill(t.card)
        .child(text(format!("端口 {port}")).font(type_::LABEL).color(t.text_secondary))
        .child(text(format!("PID {pid}")).font(type_::LABEL).color(t.text_secondary))
        .child(text(format!("堆 {mem}")).font(type_::LABEL).color(t.text_secondary))
        .child(spacer())
        .child(
            text(if err.is_empty() { format!("{} 行日志", snap.logs.len()) } else { err })
                .font(type_::LABEL)
                .color(if snap.error.is_some() { Color { r: 0.96, g: 0.42, b: 0.42, a: 1.0 } } else { t.text_secondary }),
        )
}


/// 右侧刻度栏。每一行左边一根"刻度"：选中是强调色、未选中是很淡的白线，
/// 选中的行后面再加一层 6% 的白——这就是那种"仪表盘刻度"的感觉，不靠图标。
fn rail(s: &State, t: &tok::Theme, pal: &Pal) -> El {
    let mut items = col().w_full().gap(2.0);
    for (index, (_, label)) in TABS.iter().enumerate() {
        let on = index == s.tab;
        items = items.child(
            row()
                .key(format!("rail-{index}"))
                .role("tab")
                .label(*label)
                .focusable(true)
                .w_full()
                .h(32.0)
                .padding(6.0)
                .gap(8.0)
                .center_y()
                .radius(8.0)
                .continuous_corners()
                .fill(if on { Color::WHITE.alpha(0.07) } else { Color::TRANSPARENT })
                .child(
                    el()
                        .size(2.0, if on { 15.0 } else { 9.0 })
                        .radius(1.0)
                        .fill(if on { pal.accent } else { Color::WHITE.alpha(0.16) }),
                )
                .child(
                    text(*label)
                        .font(TextStyle::new(11.5, if on { 600.0 } else { 450.0 }))
                        .color(if on { pal.accent } else { t.text_secondary.alpha(0.85) })
                        .truncate(),
                )
                .on_press(move |st: &mut State| st.tab = index),
        );
    }

    col()
        .key("rail")
        .w(RAIL_W)
        .h_full()
        .padding(tok::space::S3)
        .gap(tok::space::S3)
        .fill(Color::WHITE.alpha(0.025))
        .backdrop_blur(10.0)
        .child(items)
        .child(spacer())
        .child(el().h(1.0).w_full().fill(Color::WHITE.alpha(0.07)))
        .child(
            text(format!("v{VERSION}"))
                .font(TextStyle::new(10.0, 500.0))
                .color(t.text_secondary.alpha(0.5)),
        )
        .child(
            el()
                .w_full()
                .h(3.0)
                .radius(2.0)
                .linear_gradient(1.5708, metal_h(pal)),
        )
}

fn view(s: &State, _: &mut Cx<State>) -> El {
    let snap = s.snapshot();
    let t = tok::theme(true);
    let pal = pal();
    let accent = pal.accent;
    let server = snap.servers.get(s.selected).cloned();
    let page = match s.tab {
        1 => page_pack(&snap, &t, accent),
        2 => page_players(&snap, &t, accent),
        3 => page_plugins(&snap, &t, accent),
        4 => page_tools(&snap, &t, accent, server.as_ref()),
        5 => page_host(&snap, &t, accent),
        6 => page_settings(&snap, &t, accent, server.as_ref()),
        7 => page_discover(&snap, &t, accent),
        8 => page_tasks(&snap, &t, accent),
        9 => page_info(&snap, &t, accent, server.as_ref()),
        _ => console(&snap, &t),
    };
    // 三层叠出来的"底色"：底色 → 自上而下的渐变 → 顶部一条金属细线。
    // 有这层渐变，上面那些半透明玻璃才有东西可以"糊"，否则 blur 出来是一片纯黑。
    el()
        .key("root")
        .w_full()
        .h_full()
        .fill(pal.bg_bottom)
        .child(
            el()
                .key("wash")
                .absolute(0.0, 0.0)
                .w_full()
                .h_full()
                .linear_gradient(1.5708, [(0.0, pal.bg_top), (1.0, pal.bg_bottom)]),
        )
        .child(
            el()
                .key("sheen")
                .absolute(0.0, 0.0)
                .w_full()
                .h(2.0)
                .linear_gradient(0.0, metal_h(&pal)),
        )
        .child(
            row()
                .key("frame")
                .w_full()
                .h_full()
                .child(sidebar(s, &snap, &t, accent, &pal))
                .child(el().w(1.0).h_full().fill(Color::WHITE.alpha(0.06)))
                .child(
                    col()
                        .grow(1.0)
                        .h_full()
                        .min_w(0.0)
                        .child(topbar(server.as_ref(), &snap, &t, accent))
                        .child(el().h(1.0).w_full().fill(Color::WHITE.alpha(0.06)))
                        .child(page)
                        .child(statusbar(server.as_ref(), &snap, &t)),
                )
                .child(el().w(1.0).h_full().fill(Color::WHITE.alpha(0.06)))
                .child(rail(s, &t, &pal)),
        )
}

impl State {
    fn queue_action(&mut self, action: Action) {
        let Some(server) = self.current() else { return };
        let mut guard = self.shared.lock().unwrap_or_else(|e| e.into_inner());
        guard.pending = Some((server.name, action));
        guard.notice = Some(format!("正在{}…", action.verb()));
        guard.stamp += 1;
    }

    fn selected_shared(&self) -> Arc<Mutex<usize>> {
        Arc::clone(&self.cursor)
    }
}

// ---------------------------------------------------------------- 入口

fn static_mode() -> bool {
    std::env::args().any(|a| {
        matches!(
            a.as_str(),
            "--snap" | "--frames" | "--video" | "--tree" | "--script" | "--at" | "--settle"
        )
    })
}

fn demo_servers() -> Vec<Server> {
    vec![
        Server {
            name: "cobblemon-fabric".into(),
            loaders: "fabric 0.20.1".into(),
            minecraft: "1.21.1".into(),
            memory: "5G".into(),
            port: 25565,
            running: true,
            pid: Some(15648),
        },
        Server {
            name: "paper-test".into(),
            loaders: "paper 1.21.11-132".into(),
            minecraft: "1.21.11".into(),
            memory: "5G".into(),
            port: 25566,
            running: true,
            pid: Some(3860),
        },
        Server {
            name: "vanilla-smp".into(),
            loaders: "vanilla".into(),
            minecraft: "1.21.4".into(),
            memory: "4G".into(),
            port: 25567,
            running: false,
            pid: None,
        },
    ]
}

fn demo_logs() -> Vec<String> {
    [
        "[20:14:02] [Server thread/INFO]: Starting minecraft server version 1.21.1",
        "[20:14:03] [Server thread/INFO]: Loading properties",
        "[20:14:03] [Server thread/INFO]: Default game type: SURVIVAL",
        "[20:14:06] [Server thread/INFO]: Preparing level \"world\"",
        "[20:14:09] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2140ms behind",
        "[20:14:12] [Server thread/INFO]: Done (8.412s)! For help, type \"help\"",
        "[20:14:12] [Server thread/INFO]: Starting remote control listener",
        "[20:14:12] [Thread RCON Listener #1/INFO]: RCON running on 0.0.0.0:25575",
        "[20:15:41] [Server thread/INFO]: Cobblemon: Loaded 1.8.4 (1024 species)",
        "[20:16:02] [Server thread/INFO]: Saving chunks for level 'ServerLevel[world]'/minecraft:overworld",
        "[20:16:19] [RCON Client /127.0.0.1 #4/INFO]: Thread RCON Client shutting down",
        "[20:16:22] [Server thread/ERROR]: Failed to load advancement data for player Steve",
        "[20:16:22] [Server thread/INFO]: Steve joined the game",
        "[20:17:04] [Server thread/INFO]: <Steve> 有人吗",
        "[20:17:31] [Server thread/INFO]: [Not Secure] <Alex> 来了来了",
    ]
    .iter()
    .map(|s| s.to_string())
    .collect()
}

fn demo_system() -> System {
    System {
        cpu_percent: Some(12.0),
        cpu_count: 16,
        mem_used_mb: 19_400.0,
        mem_total_mb: 23_700.0,
        disk_free_gb: 105.0,
        disk_total_gb: 476.0,
        host: "demo-server".into(),
    }
}

fn main() {
    let shared = Arc::new(Mutex::new(Shared {
        system: System {
            cpu_count: std::thread::available_parallelism().map(|n| n.get() as u32).unwrap_or(0),
            ..System::default()
        },
        ..Shared::default()
    }));
    let cursor = Arc::new(Mutex::new(0usize));
    let focus = Arc::new(Mutex::new((0usize, 0usize)));
    let static_mode = static_mode();

    if static_mode {
        // 无头：不连面板，灌一份稳定的演示数据，出图才可复现。
        let mut guard = shared.lock().unwrap_or_else(|e| e.into_inner());
        guard.servers = demo_servers();
        guard.logs = demo_logs();
        guard.system = demo_system();
        // 无头出图时每个页签都要有数据可看，否则截出来全是"正在读…"
        guard.pages.extend(demo_pages());
        guard.stamp = 1;
    }

    let shared_for_state = Arc::clone(&shared);
    let cursor_for_state = Arc::clone(&cursor);
    let focus_for_state = Arc::clone(&focus);
    let spec = AppSpec::<State> {
        setup: Some(move |s: &mut State, waker: Waker| {
            if s.static_mode {
                return;
            }
            spawn_pollers(Arc::clone(&s.shared), waker.clone(), Arc::clone(&s.cursor));
            spawn_page_poller(Arc::clone(&s.shared), waker, Arc::clone(&s.focus));
        }),
        scenes: &[
            ("demo", |s| {
                let mut guard = s.shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.servers = demo_servers();
                guard.logs = demo_logs();
                guard.system = demo_system();
                guard.stamp += 1;
            }),
            ("empty", |s| {
                let mut guard = s.shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.servers.clear();
                guard.logs.clear();
                guard.system = demo_system();
                guard.stamp += 1;
            }),
            ("stopped", |s| {
                s.selected = 2;
                let mut guard = s.shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.servers = demo_servers();
                guard.logs = demo_logs();
                guard.system = demo_system();
                guard.stamp += 1;
            }),
            ("tabs", |s| {
                s.tab = 4;
                s.shared
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .pages
                    .extend(demo_pages());
                let mut guard = s.shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.servers = demo_servers();
                guard.logs = demo_logs();
                guard.system = demo_system();
                guard.stamp += 1;
            }),
            ("offline", |s| {
                let mut guard = s.shared.lock().unwrap_or_else(|e| e.into_inner());
                guard.error = Some("连不上面板：请先跑一次 Setup-Offline.cmd".into());
                guard.stamp += 1;
            }),
        ],
        // AppSpec::new 的 init 是 **fn 指针**（不能捕获环境），真正带环境的初始化
        // 要在 App::init 里给——这也是官方 launcher 示例的做法。
        ..AppSpec::new("mcauto", (1180.0, 760.0), || unreachable!("init 在 App::init 里给"), view)
    };
    App::new(spec)
        .init(move || State {
            shared: Arc::clone(&shared_for_state),
            cursor: Arc::clone(&cursor_for_state),
            focus: Arc::clone(&focus_for_state),
            selected: 0,
            // 出图/自测时可以用 MCAUTO_CLIENT_TAB=1..9 直接落到某个页签
            tab: std::env::var("MCAUTO_CLIENT_TAB")
                .ok()
                .and_then(|v| v.parse::<usize>().ok())
                .unwrap_or(0),
            seen_stamp: 0,
            seen_selected: usize::MAX,
            seen_tab: usize::MAX,
            static_mode,
        })
        .run();
}
