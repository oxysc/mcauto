//! 本地 shim：替换 crates.io 上的 `stacker`。
//!
//! 为什么需要它：`stacker` 的 build.rs 走 cc-rs 编 `psm` 的汇编，要求机器上有 MSVC
//! 的 `cl.exe`。这台机器刻意没装 MSVC 工具链（Rust 侧用 xwin 的 import lib + rust-lld
//! 链接就够了），于是它是唯一挡住 `cargo build` 的依赖。
//!
//! 上游 `stacker` 的语义是"栈快不够时把闭包挪到一块新分配的栈上跑"（靠 `psm` 的汇编
//! 做栈切换）。这里不做栈切换，直接原地调用闭包：
//!
//! - `remaining_stack()` 返回 `None`，含义是"查不到栈余量"。调用方
//!   （`rune-taffy::stack`）的写法是 `remaining_stack().is_none_or(|rem| rem >= RED_ZONE)`
//!   → 查不到就当余量充足、直接递归，正是我们要的行为。
//! - `grow()` / `maybe_grow()` 退化成普通函数调用。
//!
//! 代价：极深递归不再有自动扩栈兜底，理论上可能栈溢出。布局树的深度由 UI 本身决定，
//! 本工程（以及 Rune 自带的 examples）远达不到 8 MB 主线程栈的极限；真遇到问题时的
//! 正确修法是给线程加 `std::thread::Builder::stack_size`，而不是恢复 C 依赖。
#![forbid(unsafe_code)]

/// 上游用来查询"当前线程还剩多少栈"。
///
/// 这里恒为 `None`（查不到），调用方据此认为余量充足、不再请求扩栈。
pub fn remaining_stack() -> Option<usize> {
    None
}

/// 上游：在可能的新栈段上执行闭包。这里直接执行。
pub fn grow<R>(_red_zone: usize, f: impl FnOnce() -> R) -> R {
    f()
}

/// 上游：仅当 `remaining_stack()` 低于 `red_zone` 时才 `grow`。这里直接执行。
pub fn maybe_grow<R>(_red_zone: usize, _stack_size: usize, f: impl FnOnce() -> R) -> R {
    f()
}
