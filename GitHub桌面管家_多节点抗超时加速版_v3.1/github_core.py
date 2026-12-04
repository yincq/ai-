# -*- coding: utf-8 -*-
"""
GitHub 桌面管家 v3.1 - 核心网络、长连接复用、自动重试与 Playwright 登录模块
"""

import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional, Tuple

import requests

from github_accelerator import LocalGitHubAccelerator, build_and_start_accelerator

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"
DOWNLOAD_DIR = BASE_DIR / "downloads"
BROWSER_PROFILE_DIR = BASE_DIR / "browser_profile"
GITHUB_API = "https://api.github.com"

ACCELERATOR = LocalGitHubAccelerator()

COMMON_PROXY_PORTS = [7890, 7897, 10808, 10809, 1080, 33210, 20171, 8080, 1081]

DEFAULT_DOWNLOAD_MIRRORS = [
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
    "https://mirror.ghproxy.com/",
]


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"token": "", "proxy": "", "custom_mirror": ""}


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def normalize_proxy(proxy: str) -> str:
    p = (proxy or "").strip()
    if not p:
        return ""
    if "://" not in p:
        p = "http://" + p
    return p


def is_port_open(host: str, port: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_system_proxy() -> str:
    proxies = urllib.request.getproxies()
    for key in ("https", "http", "all"):
        val = proxies.get(key)
        if val:
            return normalize_proxy(val)
    return ""


def test_github_connectivity(proxy: str = "", timeout: float = 4.5) -> Tuple[bool, str]:
    p = normalize_proxy(proxy)
    proxies = {"http": p, "https": p} if p else None
    try:
        r1 = requests.get(
            f"{GITHUB_API}/zen",
            proxies=proxies,
            timeout=timeout,
            headers={"User-Agent": "GitHub-Desktop-CN/3.1"},
        )
        r2 = requests.get(
            "https://github.com/login",
            proxies=proxies,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        if r1.status_code in (200, 403) and r2.status_code == 200:
            return True, "连接正常"
        return False, f"状态码 {r1.status_code}/{r2.status_code}"
    except Exception as e:
        return False, str(e)


def auto_detect_network(
    saved_proxy: str = "",
    status_cb: Optional[Callable[[str], None]] = None,
) -> dict:
    if saved_proxy:
        p_saved = normalize_proxy(saved_proxy)
        ok, _ = test_github_connectivity(p_saved, timeout=3.5)
        if ok:
            return {
                "ok": True,
                "proxy": p_saved,
                "mode": "custom_proxy",
                "message": f"通道已打通（自定义通道 {p_saved}）",
            }

    accel_res = build_and_start_accelerator(ACCELERATOR, status_cb=status_cb)
    if accel_res["ok"]:
        return accel_res

    candidates = []
    sys_proxy = get_system_proxy()
    if sys_proxy:
        candidates.append((sys_proxy, f"系统通道 {sys_proxy}"))
    for port in COMMON_PROXY_PORTS:
        if is_port_open("127.0.0.1", port):
            p_url = f"http://127.0.0.1:{port}"
            if all(c[0] != p_url for c in candidates):
                candidates.append((p_url, f"本机端口 127.0.0.1:{port}"))

    for p_url, label in candidates:
        ok, _ = test_github_connectivity(p_url, timeout=3.5)
        if ok:
            return {
                "ok": True,
                "proxy": p_url,
                "mode": "proxy",
                "message": f"通道已打通（{label}）",
            }

    return accel_res


def parse_github_url(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    s = (text or "").strip()
    if not s:
        return None, None, None
    s = re.sub(r"\.git$", "", s)
    m = re.match(
        r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)(?:/tree/([^/\s?#]+))?",
        s,
        re.IGNORECASE,
    )
    if m:
        return m.group(1), m.group(2), m.group(3)
    m2 = re.match(r"^([^/\s]+)/([^/\s]+)$", s)
    if m2:
        return m2.group(1), m2.group(2), None
    return None, None, None


def open_folder_in_os(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


class GitHubClient:
    """
    采用持久 Keep-Alive Session + 自动重试 + 新文件单次直传（请求数减半），
    大幅提升国内批量上传稳定性。
    """

    def __init__(self, token: str = "", proxy: str = "", custom_mirror: str = ""):
        self.token = (token or "").strip()
        self.proxy = normalize_proxy(proxy)
        self.custom_mirror = (custom_mirror or "").strip()
        self.session = requests.Session()

    def _reset_session(self):
        try:
            self.session.close()
        except Exception:
            pass
        self.session = requests.Session()

    def _proxies(self):
        if self.proxy:
            return {"http": self.proxy, "https": self.proxy}
        return None

    def _headers(self):
        h = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "GitHub-Desktop-CN/3.1",
            "X-GitHub-Api-Version": "2022-11-28",
            "Connection": "keep-alive",
        }
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _request(
        self,
        method: str,
        endpoint: str,
        json_data: dict | None = None,
        timeout: int = 45,
        max_retries: int = 4,
    ):
        url = f"{GITHUB_API}{endpoint}"
        last_exc = None
        resp = None

        for attempt in range(1, max_retries + 1):
            try:
                resp = self.session.request(
                    method,
                    url,
                    headers=self._headers(),
                    json=json_data,
                    proxies=self._proxies(),
                    timeout=(12, timeout),
                )
                # 遇到临时网关/限流错误自动退避重试
                if resp.status_code in (502, 503, 504) and attempt < max_retries:
                    self._reset_session()
                    time.sleep(0.8 * attempt)
                    continue
                break
            except requests.exceptions.RequestException as e:
                last_exc = e
                self._reset_session()
                if attempt < max_retries:
                    time.sleep(0.8 * attempt)
                    continue
                raise RuntimeError(
                    f"网络波动导致重试 {max_retries} 次仍超时，请点击顶部「🚀 加速引擎设置」重新测速或一键优化系统 Hosts。\n详情：{e}"
                )

        if resp is None:
            raise RuntimeError(f"请求未获响应：{last_exc}")

        if resp.status_code in (200, 201, 204):
            return resp.json() if resp.content else {}

        try:
            err = resp.json()
            msg = err.get("message", resp.text)
        except Exception:
            msg = resp.text

        if resp.status_code == 404 and "empty" in msg.lower():
            return []

        zh_map = {
            401: "登录状态已失效，请重新点击「一键登录 GitHub」。",
            403: "权限不足或访问频率过高，请稍后重试。",
            404: "找不到对应项目或目录（私密项目需先登录）。",
            409: "文件版本冲突，请刷新后重试。",
            422: "提交参数有误（例如同名项目已存在或名称不合法）。",
        }
        hint = zh_map.get(resp.status_code, f"GitHub 返回错误 ({resp.status_code})")
        raise RuntimeError(f"{hint}\n详情：{msg}")

    def get_user(self) -> dict:
        return self._request("GET", "/user")

    def list_repos(self) -> list:
        return self._request(
            "GET", "/user/repos?per_page=100&sort=updated&affiliation=owner"
        )

    def create_repo(self, name: str, description: str = "", private: bool = True) -> dict:
        return self._request(
            "POST",
            "/user/repos",
            json_data={
                "name": name.strip(),
                "description": description.strip(),
                "private": bool(private),
                "auto_init": True,
            },
        )

    def set_visibility(self, full_name: str, private: bool) -> dict:
        return self._request(
            "PATCH",
            f"/repos/{full_name}",
            json_data={"private": bool(private)},
        )

    def list_contents(self, full_name: str, path: str = "") -> list:
        clean = path.strip("/")
        quoted = urllib.parse.quote(clean, safe="/")
        ep = f"/repos/{full_name}/contents/{quoted}" if quoted else f"/repos/{full_name}/contents"
        data = self._request("GET", ep)
        if isinstance(data, list):
            return data
        return [data] if data else []

    def get_file(self, full_name: str, path: str) -> dict:
        clean = path.strip("/")
        quoted = urllib.parse.quote(clean, safe="/")
        return self._request("GET", f"/repos/{full_name}/contents/{quoted}")

    def upload_bytes(
        self,
        full_name: str,
        path: str,
        raw_bytes: bytes,
        message: str = "",
        known_sha: str = "",
    ) -> dict:
        """
        智能单次直传：
        - 新文件直接 1 次 PUT 完成（不再先发多余 GET，上传速度翻倍、丢包概率减半）
        - 若遇到同名文件（GitHub 返回 422 提示需要 sha），自动查一次 sha 后覆盖上传
        """
        clean = path.strip("/")
        quoted = urllib.parse.quote(clean, safe="/")
        ep = f"/repos/{full_name}/contents/{quoted}"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        payload = {
            "message": message or f"上传 {clean}",
            "content": b64,
        }
        if known_sha:
            payload["sha"] = known_sha

        try:
            return self._request("PUT", ep, json_data=payload, timeout=90, max_retries=4)
        except RuntimeError as e:
            err_s = str(e)
            if "422" in err_s or "sha" in err_s.lower():
                info = self._request("GET", ep, timeout=30, max_retries=4)
                if isinstance(info, dict) and info.get("sha"):
                    payload["sha"] = info["sha"]
                    return self._request("PUT", ep, json_data=payload, timeout=90, max_retries=4)
            raise

    def delete_file(self, full_name: str, path: str, sha: str, message: str = "") -> dict:
        clean = path.strip("/")
        quoted = urllib.parse.quote(clean, safe="/")
        return self._request(
            "DELETE",
            f"/repos/{full_name}/contents/{quoted}",
            json_data={
                "message": message or f"删除 {clean}",
                "sha": sha,
            },
        )

    def download_repo_zip(
        self,
        url_or_slug: str,
        branch: str = "",
        unzip: bool = True,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Path:
        owner, repo, url_branch = parse_github_url(url_or_slug)
        if not owner or not repo:
            raise RuntimeError("无法识别这个地址，请粘贴类似 https://github.com/用户名/项目名 的链接。")

        ref = (branch or url_branch or "").strip()
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        zip_path = DOWNLOAD_DIR / f"{repo}_{ts}.zip"

        api_ep = (
            f"{GITHUB_API}/repos/{owner}/{repo}/zipball/{urllib.parse.quote(ref)}"
            if ref
            else f"{GITHUB_API}/repos/{owner}/{repo}/zipball"
        )
        downloaded = False
        last_err = ""

        if progress_cb:
            progress_cb("正在通过内置加速通道下载项目...")
        try:
            r = self.session.get(
                api_ep,
                headers=self._headers(),
                proxies=self._proxies(),
                timeout=(12, 35),
                stream=True,
            )
            if r.status_code == 200:
                with open(zip_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                downloaded = True
            else:
                last_err = f"官方接口返回 {r.status_code}"
        except Exception as e:
            last_err = str(e)

        if not downloaded:
            mirrors = []
            if self.custom_mirror:
                m = self.custom_mirror
                if not m.endswith("/"):
                    m += "/"
                mirrors.append(m)
            mirrors.extend(DEFAULT_DOWNLOAD_MIRRORS)

            branches_to_try = [ref] if ref else ["main", "master"]
            for mirror in mirrors:
                for br in branches_to_try:
                    raw_zip_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{br}.zip"
                    mirror_url = f"{mirror}{raw_zip_url}"
                    if progress_cb:
                        progress_cb(f"正在通过国内加速镜像下载（{br}）...")
                    try:
                        r = requests.get(
                            mirror_url,
                            timeout=25,
                            stream=True,
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        if r.status_code == 200 and int(r.headers.get("Content-Length", "1000") or "1000") > 100:
                            with open(zip_path, "wb") as f:
                                for chunk in r.iter_content(chunk_size=65536):
                                    if chunk:
                                        f.write(chunk)
                            if zipfile.is_zipfile(zip_path):
                                downloaded = True
                                break
                    except Exception as e:
                        last_err = str(e)
                if downloaded:
                    break

        if not downloaded:
            if zip_path.exists():
                zip_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"下载失败，请先点击顶部「🚀 加速引擎设置」重新测速后重试。\n详情：{last_err}"
            )

        target = zip_path
        if unzip:
            if progress_cb:
                progress_cb("下载完成，正在自动解压...")
            extract_dir = DOWNLOAD_DIR / f"{repo}_{ts}"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)
            zip_path.unlink(missing_ok=True)
            target = extract_dir
            open_folder_in_os(extract_dir)
        else:
            open_folder_in_os(DOWNLOAD_DIR)

        return target


def playwright_auto_login(
    proxy: str = "",
    status_cb: Optional[Callable[[str], None]] = None,
) -> str:
    from playwright.sync_api import sync_playwright

    def emit(msg: str):
        if status_cb:
            status_cb(msg)

    emit("正在通过内置加速通道启动登录窗口...")
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    launch_kwargs = {
        "headless": False,
        "viewport": {"width": 1120, "height": 760},
        "locale": "zh-CN",
    }
    p_norm = normalize_proxy(proxy)
    if p_norm:
        launch_kwargs["proxy"] = {"server": p_norm}

    with sync_playwright() as p:
        context = None
        last_err = None
        for ch in ("msedge", "chrome", None):
            try:
                kw = dict(launch_kwargs)
                if ch:
                    kw["channel"] = ch
                context = p.chromium.launch_persistent_context(
                    str(BROWSER_PROFILE_DIR), **kw
                )
                break
            except Exception as e:
                last_err = e
                continue

        if context is None:
            raise RuntimeError(
                f"无法启动浏览器，请确认电脑已安装 Edge 或 Chrome。\n详情：{last_err}"
            )

        try:
            page = context.pages[0] if context.pages else context.new_page()
            emit("正在打开 GitHub 登录页，请直接输入账号密码登录...")
            try:
                page.goto("https://github.com/login", wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                raise RuntimeError(
                    f"打开 GitHub 登录页超时，请先点顶部「🚀 加速引擎设置」重新测速后再试。\n详情：{e}"
                )

            logged_user = ""
            deadline = time.time() + 300
            while time.time() < deadline:
                if page.is_closed():
                    raise RuntimeError("你关闭了登录窗口，已取消登录。")
                try:
                    logged_user = page.evaluate(
                        "() => { const m = document.querySelector('meta[name=\"user-login\"]'); return m ? (m.content || '').trim() : ''; }"
                    )
                except Exception:
                    logged_user = ""
                if logged_user:
                    break
                time.sleep(0.8)

            if not logged_user:
                raise RuntimeError("等待登录超时，请重试。")

            emit(f"已登录账号【{logged_user}】，正在自动完成桌面端授权，请稍候...")
            token_url = (
                "https://github.com/settings/tokens/new"
                "?description=GitHubDesktopCN&scopes=repo"
            )
            page.goto(token_url, wait_until="domcontentloaded", timeout=45000)

            clicked_generate = False
            token_deadline = time.time() + 120
            while time.time() < token_deadline:
                if page.is_closed():
                    raise RuntimeError("授权未完成前关闭了窗口，请重新点击登录。")

                try:
                    found_token = page.evaluate(
                        """() => {
                            const el = document.querySelector('#new-oauth-token');
                            if (el && el.textContent && el.textContent.trim().startsWith('ghp_')) {
                                return el.textContent.trim();
                            }
                            const txt = document.body ? document.body.innerText : '';
                            const m = txt.match(/ghp_[A-Za-z0-9_]{20,}/);
                            return m ? m[0] : '';
                        }"""
                    )
                except Exception:
                    found_token = ""

                if found_token:
                    emit("授权完成！正在加载你的项目...")
                    return found_token

                cur_url = page.url or ""
                if "/sudo" in cur_url or "/sessions/" in cur_url:
                    emit("GitHub 安全校验：请在窗口中输入一次密码或验证码，确认后会自动继续...")
                    time.sleep(1.0)
                    continue

                if "/settings/tokens/new" in cur_url and not clicked_generate:
                    try:
                        repo_cb = page.locator("input[name='oauth_access[scopes][]'][value='repo']")
                        if repo_cb.count() > 0 and not repo_cb.first.is_checked():
                            repo_cb.first.check()
                        exp_sel = page.locator("#oauth_access_default_expires_at")
                        if exp_sel.count() > 0:
                            try:
                                exp_sel.select_option("none")
                            except Exception:
                                pass
                        desc_input = page.locator("#oauth_access_description")
                        if desc_input.count() > 0:
                            desc_input.fill(f"GitHubDesktopCN_{int(time.time())}")
                        submit_btn = page.locator("button[type='submit']:has-text('Generate token')")
                        if submit_btn.count() > 0:
                            emit("正在自动确认授权...")
                            submit_btn.first.click()
                            clicked_generate = True
                    except Exception:
                        pass

                time.sleep(0.8)

            raise RuntimeError("自动授权超时，请重新点击登录。")
        finally:
            try:
                context.close()
            except Exception:
                pass
