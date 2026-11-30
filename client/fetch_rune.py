#!/usr/bin/env python3
"""把 Rune 的源码按一个固定 rev 抓下来（只要 crates/ 与 vendor/）。

为什么不下载 GitHub 的 tar.gz / zip：这条网络下 `codeload.github.com` 会回
`Content-Length: 0`，或者读到一半 `http.client.IncompleteRead`（194 MB 的仓库，
每次都在同一个位置断）。逐文件从 `raw.githubusercontent.com` 取反而又快又稳，
代价是请求多——所以这里开 32 个线程，并且用 **git blob sha1** 校验每个文件，
避免半截文件混进源码树（那种损坏要等到 `cargo build` 里才炸，非常难查）。

用法：

    python fetch_rune.py                     # 用内置的钉死 rev
    python fetch_rune.py --out D:\src\rune   # 指定落地目录
    python fetch_rune.py --rev <sha>         # 换版本（会重新比对）

抓完的目录结构与 GitHub 一致，所以 `mcauto/client/Cargo.toml` 里的
`path = "../../rune/crates/rune"` 直接可用（把 rune 放在 mcauto 的同级）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

REPO = "anomalyco/rune"
# dev 分支在 2026-11-30 的提交。钉死它，因为 Rune 还在预发布，接口经常改。
DEFAULT_REV = "17d203e4f5263766a4231e181676bd3ada90186e"

# 只要这两棵子树 + 几个根文件；changelog/ 有近两千个文件，纯浪费时间。
ROOT_FILES = ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "LICENSE", "THIRD_PARTY_NOTICES.md")
WANTED_DIRS = ("crates/", "vendor/", "examples/hello/")

BLOB = "blob {}"
_print_lock = threading.Lock()


def api(path: str):
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        headers={"User-Agent": "mcauto-fetch-rune", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def raw(rev: str, path: str, want: str) -> tuple[str, str | None]:
    """下载一个文件并校验 sha1。返回 (path, 错误说明或 None)。"""
    url = f"https://raw.githubusercontent.com/{REPO}/{rev}/{path}"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "mcauto-fetch-rune"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
            got = hashlib.sha1(BLOB.format(len(body)).encode() + body).hexdigest()
            if got != want:
                raise ValueError(f"sha1 不符（要 {want[:8]}，得 {got[:8]}）")
            return path, None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            if attempt == 2:
                return path, str(exc)
            time.sleep(1.5 * (attempt + 1))
    return path, "unreachable"


def main() -> int:
    ap = argparse.ArgumentParser(description="抓 Rune 源码（钉死 rev）")
    ap.add_argument("--rev", default=DEFAULT_REV)
    ap.add_argument("--out", default=os.path.join("..", "rune"))
    ap.add_argument("--jobs", type=int, default=32)
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    print(f"Rune {REPO} @ {args.rev[:12]}  ->  {out}")
    tree = api(f"/repos/{REPO}/git/trees/{args.rev}?recursive=1")
    if tree.get("truncated"):
        print("! GitHub 返回的树被截断了，结果会不全", file=sys.stderr)

    wanted = []
    for item in tree.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = item["path"]
        if path in ROOT_FILES or path.startswith(WANTED_DIRS):
            wanted.append((path, item["sha"], item.get("size", 0)))

    total = sum(size for _, _, size in wanted)
    print(f"要抓 {len(wanted)} 个文件，约 {total / 1048576:.1f} MB")

    done = 0
    failed: list[tuple[str, str]] = []
    started = time.time()

    def work(item):
        nonlocal done
        path, sha, _size = item
        dest = os.path.join(out, path.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest) or out, exist_ok=True)
        if os.path.isfile(dest):
            with open(dest, "rb") as fh:
                body = fh.read()
            if hashlib.sha1(BLOB.format(len(body)).encode() + body).hexdigest() == sha:
                with _print_lock:
                    done += 1
                return
        got, err = raw(args.rev, path, sha)
        if err:
            failed.append((got, err))
            return
        with _print_lock:
            done += 1
            if done % 400 == 0:
                print(f"  … {done}/{len(wanted)}  {time.time() - started:.0f}s")

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(work, wanted))

    print(f"完成 {done - len(failed)}/{len(wanted)}，用时 {time.time() - started:.0f}s")
    if failed:
        print(f"! {len(failed)} 个失败，重跑一次通常就好（会跳过已完成的）", file=sys.stderr)
        for path, err in failed[:10]:
            print(f"  {path}: {err}", file=sys.stderr)
        return 1
    print(f"可以编译了：cargo build --release --manifest-path {os.path.join('mcauto', 'client', 'Cargo.toml')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
