# -*- coding: utf-8 -*-
"""
内置纯 Python GitHub 加速引擎 v3.1
升级特性：
1. 多节点实时测速池（保留全部可用官方 IP 按延迟排序，不再单点绑定）
2. 隧道内毫秒级自动故障切换（主节点抖动丢包时自动切备用 IP，根治 502 Bad Gateway）
3. 支持一键将优选节点安全写入 Windows 系统 Hosts（带一键恢复与 DNS 刷新）
4. 支持 TLS ClientHello 首包分段抗干扰模式，全程保持 GitHub 官方原生 HTTPS 加密
"""

import concurrent.futures
import ctypes
import os
import re
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

BUILTIN_IP_POOL: Dict[str, List[str]] = {
    "github.com": [
        "20.205.243.166",
        "20.27.177.113",
        "20.200.245.247",
        "20.207.73.82",
        "20.87.245.0",
        "4.237.22.38",
        "140.82.112.3",
        "140.82.112.4",
        "140.82.113.3",
        "140.82.113.4",
        "140.82.114.3",
        "140.82.114.4",
        "140.82.121.3",
        "140.82.121.4",
    ],
    "api.github.com": [
        "20.205.243.168",
        "20.27.177.116",
        "20.200.245.245",
        "20.207.73.85",
        "140.82.112.5",
        "140.82.112.6",
        "140.82.113.5",
        "140.82.113.6",
        "140.82.114.5",
        "140.82.114.6",
        "140.82.121.5",
        "140.82.121.6",
    ],
    "codeload.github.com": [
        "20.205.243.165",
        "20.6.7.16",
        "20.27.177.114",
        "20.200.245.246",
        "140.82.112.9",
        "140.82.112.10",
        "140.82.113.9",
        "140.82.113.10",
        "140.82.114.9",
        "140.82.114.10",
    ],
    "github.githubassets.com": [
        "185.199.108.154",
        "185.199.109.154",
        "185.199.110.154",
        "185.199.111.154",
        "185.199.109.215",
    ],
    "avatars.githubusercontent.com": [
        "185.199.108.133",
        "185.199.109.133",
        "185.199.110.133",
        "185.199.111.133",
    ],
    "raw.githubusercontent.com": [
        "185.199.108.133",
        "185.199.109.133",
        "185.199.110.133",
        "185.199.111.133",
    ],
    "objects.githubusercontent.com": [
        "185.199.108.133",
        "185.199.109.133",
        "185.199.110.133",
        "185.199.111.133",
    ],
}

HOSTS_START_MARK = "# >>> GitHubDesktopCN Start >>>"
HOSTS_END_MARK = "# <<< GitHubDesktopCN End <<<"


def split_tls_client_hello(data: bytes, chunk_size: int = 16) -> List[bytes]:
    if len(data) <= 5 or data[0] != 0x16:
        return [data]
    ver = data[1:3]
    rec_len = int.from_bytes(data[3:5], "big")
    if rec_len <= chunk_size or 5 + rec_len > len(data):
        return [data]

    payload = data[5 : 5 + rec_len]
    trailing = data[5 + rec_len :]
    records: List[bytes] = []

    first_cut = min(2, len(payload))
    p0 = payload[:first_cut]
    records.append(b"\x16" + ver + len(p0).to_bytes(2, "big") + p0)

    pos = first_cut
    while pos < len(payload):
        part = payload[pos : pos + chunk_size]
        records.append(b"\x16" + ver + len(part).to_bytes(2, "big") + part)
        pos += chunk_size

    if trailing:
        records.append(trailing)
    return records


def fetch_github520_hosts(timeout: float = 4.0) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    try:
        r = requests.get(
            "https://raw.hellogithub.com/hosts.json",
            timeout=timeout,
            headers={"User-Agent": "GitHub-Desktop-CN/3.1"},
        )
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list):
                for pair in data:
                    if isinstance(pair, list) and len(pair) >= 2:
                        ip, host = str(pair[0]).strip(), str(pair[1]).strip().lower()
                        if ip and host:
                            mapping[host] = ip
    except Exception:
        pass
    return mapping


def query_doh_ips(domain: str, timeout: float = 3.0) -> List[str]:
    ips: List[str] = []
    endpoints = [
        f"https://dns.alidns.com/resolve?name={domain}&type=1",
        f"https://doh.pub/resolve?name={domain}&type=1",
    ]
    for url in endpoints:
        try:
            r = requests.get(url, timeout=timeout, headers={"Accept": "application/dns-json"})
            if r.status_code == 200:
                ans = r.json().get("Answer", [])
                for item in ans:
                    if item.get("type") == 1 and item.get("data"):
                        ip = str(item["data"]).strip()
                        if ip not in ips:
                            ips.append(ip)
        except Exception:
            continue
    return ips


def _probe_ip_direct_tls(host: str, ip: str, timeout: float = 3.0) -> Optional[float]:
    t0 = time.perf_counter()
    raw_sock = None
    try:
        raw_sock = socket.create_connection((ip, 443), timeout=timeout)
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(raw_sock, server_hostname=host) as tls_sock:
            tls_sock.settimeout(timeout)
            return (time.perf_counter() - t0) * 1000.0
    except Exception:
        return None
    finally:
        if raw_sock:
            try:
                raw_sock.close()
            except Exception:
                pass


class LocalGitHubAccelerator:
    """
    内置纯 Python 多节点容灾 HTTP CONNECT 加速代理：
    - 为每个 GitHub 域名维护按延迟排序的 IP 池
    - 单次建连超时/抖动时自动在隧道内秒切下一个备用 IP，大幅消除 502 Bad Gateway
    - 自动将成功连上的 IP 提升到队列首位
    """

    def __init__(self):
        self.host_ip_pool: Dict[str, List[str]] = {}
        self.use_tls_fragment: bool = False
        self.port: int = 0
        self._server_sock: Optional[socket.socket] = None
        self._running: bool = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    @property
    def proxy_url(self) -> str:
        return f"http://127.0.0.1:{self.port}" if self.port else ""

    def get_primary_ip(self, host: str) -> str:
        with self._lock:
            ips = self.host_ip_pool.get(host.lower(), [])
            return ips[0] if ips else ""

    def get_best_hosts_map(self) -> Dict[str, str]:
        with self._lock:
            return {h: ips[0] for h, ips in self.host_ip_pool.items() if ips}

    def start(self) -> str:
        if self._running and self.port:
            return self.proxy_url
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(128)
        srv.settimeout(1.0)
        self._server_sock = srv
        self.port = srv.getsockname()[1]
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self.proxy_url

    def stop(self) -> None:
        self._running = False
        if self._server_sock:
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None

    def _accept_loop(self):
        while self._running and self._server_sock:
            try:
                client_sock, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_client, args=(client_sock,), daemon=True
            ).start()

    def _resolve_candidates(self, host: str) -> Tuple[List[str], bool]:
        h = host.lower().strip()
        with self._lock:
            if h in self.host_ip_pool and self.host_ip_pool[h]:
                return list(self.host_ip_pool[h]), True
            if h.endswith(".githubusercontent.com") and self.host_ip_pool.get("avatars.githubusercontent.com"):
                return list(self.host_ip_pool["avatars.githubusercontent.com"]), True
            if h.endswith(".githubassets.com") and self.host_ip_pool.get("github.githubassets.com"):
                return list(self.host_ip_pool["github.githubassets.com"]), True
        return [host], False

    def _promote_ip(self, host: str, good_ip: str):
        h = host.lower().strip()
        with self._lock:
            ips = self.host_ip_pool.get(h)
            if ips and good_ip in ips and ips[0] != good_ip:
                ips.remove(good_ip)
                ips.insert(0, good_ip)

    def _connect_with_failover(self, host: str, port: int) -> Tuple[socket.socket, bool]:
        candidates, is_gh = self._resolve_candidates(host)
        last_err = None
        # 最多尝试前 5 个候选 IP，单个连接 3.5 秒超时，快速切换不卡死
        for idx, target_ip in enumerate(candidates[:5]):
            try:
                sock = socket.create_connection((target_ip, port), timeout=3.5 if len(candidates) > 1 else 10.0)
                if is_gh and idx > 0:
                    self._promote_ip(host, target_ip)
                return sock, is_gh
            except OSError as e:
                last_err = e
                continue
        raise last_err or OSError(f"无法连接到 {host}:{port}")

    def _handle_client(self, client_sock: socket.socket):
        remote_sock = None
        try:
            client_sock.settimeout(20.0)
            req_data = b""
            while b"\r\n\r\n" not in req_data and len(req_data) < 16384:
                chunk = client_sock.recv(4096)
                if not chunk:
                    return
                req_data += chunk

            first_line = req_data.split(b"\r\n", 1)[0].decode("latin-1", errors="ignore")
            parts = first_line.split()
            if len(parts) < 2:
                return
            method, target = parts[0].upper(), parts[1]

            if method == "CONNECT":
                if ":" in target:
                    host, port_s = target.rsplit(":", 1)
                    port = int(port_s)
                else:
                    host, port = target, 443

                remote_sock, is_gh = self._connect_with_failover(host, port)
                try:
                    remote_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    remote_sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                    client_sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                except OSError:
                    pass

                client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")

                if is_gh and port == 443 and self.use_tls_fragment:
                    client_sock.settimeout(12.0)
                    first_tls = client_sock.recv(16384)
                    if not first_tls:
                        return
                    for seg in split_tls_client_hello(first_tls, chunk_size=16):
                        remote_sock.sendall(seg)
                        time.sleep(0.004)

                self._relay(client_sock, remote_sock)
            else:
                client_sock.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
        except Exception:
            try:
                client_sock.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            except Exception:
                pass
        finally:
            for s in (client_sock, remote_sock):
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass

    @staticmethod
    def _relay(s1: socket.socket, s2: socket.socket):
        s1.setblocking(False)
        s2.setblocking(False)
        sockets = [s1, s2]
        while True:
            try:
                rlist, _, xlist = select.select(sockets, [], sockets, 90.0)
            except Exception:
                break
            if xlist or not rlist:
                break
            for src in rlist:
                dst = s2 if src is s1 else s1
                try:
                    data = src.recv(65536)
                    if not data:
                        return
                    dst.setblocking(True)
                    dst.sendall(data)
                    dst.setblocking(False)
                except Exception:
                    return


def _test_via_local_accel(accel: LocalGitHubAccelerator, timeout: float = 5.0) -> Tuple[bool, float]:
    proxies = {"http": accel.proxy_url, "https": accel.proxy_url}
    t0 = time.perf_counter()
    try:
        r1 = requests.get(
            "https://api.github.com/zen",
            proxies=proxies,
            timeout=timeout,
            headers={"User-Agent": "GitHub-Desktop-CN/3.1"},
        )
        if r1.status_code not in (200, 403):
            return False, 9999.0
        r2 = requests.get(
            "https://github.com/login",
            proxies=proxies,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        if r2.status_code == 200:
            return True, (time.perf_counter() - t0) * 1000.0
    except Exception:
        pass
    return False, 9999.0


def build_and_start_accelerator(
    accel: LocalGitHubAccelerator,
    status_cb=None,
) -> dict:
    def emit(m: str):
        if status_cb:
            status_cb(m)

    emit("正在拉取 GitHub 全球优选节点（GitHub520 + 阿里/腾讯加密 DNS）...")
    gh520 = fetch_github520_hosts(timeout=4.0)

    candidates: Dict[str, List[str]] = {}
    for dom in ("github.com", "api.github.com", "codeload.github.com"):
        pool: List[str] = []
        if dom in gh520:
            pool.append(gh520[dom])
        for ip in query_doh_ips(dom, timeout=2.5):
            if ip not in pool:
                pool.append(ip)
        for ip in BUILTIN_IP_POOL.get(dom, []):
            if ip not in pool:
                pool.append(ip)
        candidates[dom] = pool

    # 初始化全部域名的候选池
    pool_map: Dict[str, List[str]] = {}
    for host, ip in gh520.items():
        pool_map[host] = [ip]
    for dom, ips in BUILTIN_IP_POOL.items():
        cur = pool_map.setdefault(dom, [])
        for ip in ips:
            if ip not in cur:
                cur.append(ip)

    emit("正在并行测速多个 GitHub 官方节点，构建多节点容灾加速池...")

    def rank_ips_for(dom: str) -> List[str]:
        ips = candidates.get(dom, [])
        if not ips:
            return []
        ok_list: List[Tuple[float, str]] = []
        fail_list: List[str] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(14, len(ips))) as ex:
            fut_map = {ex.submit(_probe_ip_direct_tls, dom, ip, 3.0): ip for ip in ips}
            for fut in concurrent.futures.as_completed(fut_map):
                ip = fut_map[fut]
                ms = fut.result()
                if ms is not None:
                    ok_list.append((ms, ip))
                else:
                    fail_list.append(ip)
        ok_list.sort(key=lambda x: x[0])
        return [ip for _, ip in ok_list] + fail_list

    for dom in ("github.com", "api.github.com", "codeload.github.com"):
        ranked = rank_ips_for(dom)
        if ranked:
            pool_map[dom] = ranked

    with accel._lock:
        accel.host_ip_pool = pool_map
    accel.start()

    # 模式 A：优选多节点直连
    accel.use_tls_fragment = False
    ok_a, ms_a = _test_via_local_accel(accel, timeout=5.0)
    if ok_a:
        gh_ip = accel.get_primary_ip("github.com")
        api_ip = accel.get_primary_ip("api.github.com")
        return {
            "ok": True,
            "proxy": accel.proxy_url,
            "mode": "accel_direct",
            "message": f"内置多节点加速已打通（网页 {gh_ip} / 上传 {api_ip}，延迟 {int(ms_a)}ms，断线自动容灾切换）",
        }

    # 模式 B：TLS 首包分段抗干扰模式
    emit("直连存在线路干扰，正在自动切换内置抗干扰加速模式...")
    accel.use_tls_fragment = True
    ok_b, ms_b = _test_via_local_accel(accel, timeout=6.0)
    if ok_b:
        gh_ip = accel.get_primary_ip("github.com")
        api_ip = accel.get_primary_ip("api.github.com")
        return {
            "ok": True,
            "proxy": accel.proxy_url,
            "mode": "accel_fragment",
            "message": f"内置抗干扰加速已打通（网页 {gh_ip} / 上传 {api_ip}，延迟 {int(ms_b)}ms，自动容灾切换）",
        }

    return {
        "ok": False,
        "proxy": accel.proxy_url,
        "mode": "blocked",
        "message": "当前线路波动较大，请点击顶部「🚀 加速引擎设置」重新测速或一键优化系统 Hosts",
    }


def apply_windows_hosts(hosts_map: Dict[str, str], restore_only: bool = False) -> Tuple[bool, str]:
    """
    安全写入或清理 Windows 系统 Hosts 中的 GitHub 优选节点并刷新 DNS 缓存。
    会自动弹出 Windows 管理员授权确认框（UAC），不会破坏用户原有 Hosts 内容。
    """
    if not sys.platform.startswith("win"):
        return False, "仅 Windows 系统支持一键写入系统 Hosts。"

    hosts_file = Path(r"C:\Windows\System32\drivers\etc\hosts")
    try:
        orig = hosts_file.read_text(encoding="utf-8", errors="ignore") if hosts_file.exists() else ""
    except Exception as e:
        return False, f"读取系统 Hosts 失败：{e}"

    pattern = re.compile(
        rf"\r?\n?{re.escape(HOSTS_START_MARK)}.*?{re.escape(HOSTS_END_MARK)}\r?\n?",
        re.DOTALL,
    )
    cleaned = re.sub(pattern, "\n", orig).rstrip()

    if restore_only:
        new_content = cleaned + "\n"
    else:
        lines = [HOSTS_START_MARK]
        for host, ip in sorted(hosts_map.items()):
            lines.append(f"{ip} {host}")
        lines.append(HOSTS_END_MARK)
        new_content = cleaned + "\n\n" + "\n".join(lines) + "\n"

    # 写入临时脚本并通过 UAC 提权执行复制 + ipconfig /flushdns
    tmp_hosts = Path(tempfile.gettempdir()) / "gh_desktop_hosts.tmp"
    tmp_bat = Path(tempfile.gettempdir()) / "gh_desktop_apply_hosts.bat"
    tmp_hosts.write_text(new_content, encoding="utf-8")
    bat_body = (
        "@echo off\r\n"
        f'copy /Y "{tmp_hosts}" "{hosts_file}" >nul\r\n'
        "ipconfig /flushdns >nul\r\n"
    )
    tmp_bat.write_bytes(bat_body.encode("utf-8"))

    try:
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "cmd.exe", f'/c "{tmp_bat}"', None, 0
        )
        if ret <= 32:
            return False, "未获得管理员授权，已取消修改系统 Hosts。"
        time.sleep(1.2)
        return True, (
            "已清理本软件写入的系统 Hosts 并刷新 DNS 缓存。"
            if restore_only
            else f"已将 {len(hosts_map)} 条 GitHub 优选节点写入系统 Hosts 并刷新 DNS 缓存！（现在你本机浏览器也能更快打开 GitHub）"
        )
    except Exception as e:
        return False, f"调用管理员权限失败：{e}"
