#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GitHub 桌面管家 v3.1 (多节点容灾加速 + 长连接复用 + 一键系统 Hosts 优化)
"""

import base64
import os
import sys
from pathlib import Path
from typing import List, Tuple

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from github_accelerator import apply_windows_hosts
from github_core import (
    ACCELERATOR,
    GitHubClient,
    auto_detect_network,
    load_config,
    playwright_auto_login,
    save_config,
    test_github_connectivity,
)

SKIP_NAMES = {".git", "__pycache__", ".DS_Store", "Thumbs.db"}


class WorkerThread(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)
    progress_text = Signal(str)
    progress_pct = Signal(int)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            res = self.fn(self, *self.args, **self.kwargs)
            self.finished_ok.emit(res)
        except Exception as e:
            self.failed.emit(str(e))


class DropFileTable(QTableWidget):
    paths_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._base_style = ""

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet(
                "QTableWidget { border: 2px dashed #2563eb; background: #eff6ff; }"
            )
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.setStyleSheet(self._base_style)

    def dropEvent(self, event):
        self.setStyleSheet(self._base_style)
        if event.mimeData().hasUrls():
            paths = []
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local:
                    paths.append(local)
            if paths:
                self.paths_dropped.emit(paths)
            event.acceptProposedAction()


class CreateRepoDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目（仓库）")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("建议用英文、数字或短横线，如 my-backup-2026")
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("选填，支持中文说明")
        form.addRow("项目名称：", self.name_edit)
        form.addRow("项目说明：", self.desc_edit)
        layout.addLayout(form)

        vis_box = QHBoxLayout()
        self.rb_private = QRadioButton("🔒 私密（仅自己可见，推荐）")
        self.rb_private.setChecked(True)
        self.rb_public = QRadioButton("🌐 公开（所有人可见）")
        vis_box.addWidget(self.rb_private)
        vis_box.addWidget(self.rb_public)
        layout.addLayout(vis_box)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("立即创建")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class DownloadDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("粘贴链接下载任意 GitHub 项目")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)

        tip = QLabel(
            "支持粘贴别人的公开项目，或你自己的私密项目链接。\n"
            "自动走内置多节点加速通道，公开项目还带国内高速镜像自动兜底。"
        )
        tip.setStyleSheet("color: #4b5563; font-size: 12px;")
        layout.addWidget(tip)

        form = QFormLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("例如：https://github.com/用户名/项目名 或 用户名/项目名")
        self.branch_edit = QLineEdit()
        self.branch_edit.setPlaceholderText("留空则自动识别 main / master")
        form.addRow("项目地址：", self.url_edit)
        form.addRow("分支名称：", self.branch_edit)
        layout.addLayout(form)

        self.unzip_chk = QCheckBox("下载完成后自动解压并打开本地文件夹（保存到 downloads 目录）")
        self.unzip_chk.setChecked(True)
        layout.addWidget(self.unzip_chk)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("开始下载")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class NetworkDialog(QDialog):
    def __init__(self, current_proxy: str, current_mirror: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("内置 GitHub 加速引擎与系统 Hosts 优化")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)

        info = QLabel(
            "软件已内置多节点容灾加速引擎（单节点抖动自动切换备用 IP + 上传长连接复用 + 自动重试）。\n"
            "如果希望整个 Windows 系统（包括你平时用的浏览器）都能加速访问 GitHub，可以点击下方「一键优化系统 Hosts」。"
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #374151; font-size: 12px;")
        layout.addWidget(info)

        row1 = QHBoxLayout()
        self.btn_scan = QPushButton("🚀 重新测速并刷新多节点池")
        self.btn_test = QPushButton("⚡ 测试当前通道")
        row1.addWidget(self.btn_scan)
        row1.addWidget(self.btn_test)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.btn_apply_hosts = QPushButton("🛡️ 一键优化 Windows 系统 Hosts（刷新 DNS）")
        self.btn_restore_hosts = QPushButton("↩️ 恢复系统 Hosts")
        row2.addWidget(self.btn_apply_hosts)
        row2.addWidget(self.btn_restore_hosts)
        layout.addLayout(row2)

        form = QFormLayout()
        self.proxy_edit = QLineEdit(current_proxy)
        self.proxy_edit.setPlaceholderText("默认留空（自动使用软件内置多节点加速引擎）")
        self.mirror_edit = QLineEdit(current_mirror)
        self.mirror_edit.setPlaceholderText("默认留空（自动使用内置国内下载加速镜像）")
        form.addRow("自定义通道（选填）：", self.proxy_edit)
        form.addRow("自定义镜像（选填）：", self.mirror_edit)
        layout.addLayout(form)

        self.lbl_res = QLabel("")
        self.lbl_res.setWordWrap(True)
        layout.addWidget(self.lbl_res)

        self.btn_scan.clicked.connect(self._do_scan)
        self.btn_test.clicked.connect(self._do_test)
        self.btn_apply_hosts.clicked.connect(self._do_apply_hosts)
        self.btn_restore_hosts.clicked.connect(self._do_restore_hosts)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("保存并应用")
        btns.button(QDialogButtonBox.Cancel).setText("关闭")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _do_scan(self):
        self.lbl_res.setStyleSheet("color: #2563eb;")
        self.lbl_res.setText("正在并行测速全球官方节点并更新多节点容灾池，请稍候...")
        QApplication.processEvents()
        res = auto_detect_network(self.proxy_edit.text().strip())
        if res["ok"]:
            self.lbl_res.setStyleSheet("color: #059669; font-weight: bold;")
            self.lbl_res.setText("✅ " + res["message"])
        else:
            self.lbl_res.setStyleSheet("color: #d97706;")
            self.lbl_res.setText("⚠️ " + res["message"])

    def _do_test(self):
        p = self.proxy_edit.text().strip() or ACCELERATOR.proxy_url
        self.lbl_res.setText("正在测试连接 GitHub...")
        QApplication.processEvents()
        ok, msg = test_github_connectivity(p)
        if ok:
            self.lbl_res.setStyleSheet("color: #059669; font-weight: bold;")
            self.lbl_res.setText("✅ 连接 GitHub 成功！")
        else:
            self.lbl_res.setStyleSheet("color: #dc2626;")
            self.lbl_res.setText(f"❌ 连接失败：{msg}")

    def _do_apply_hosts(self):
        hosts_map = ACCELERATOR.get_best_hosts_map()
        if not hosts_map:
            self._do_scan()
            hosts_map = ACCELERATOR.get_best_hosts_map()
        if not hosts_map:
            self.lbl_res.setStyleSheet("color: #dc2626;")
            self.lbl_res.setText("❌ 尚未获取到可用节点，请先点击「重新测速」。")
            return
        ok, msg = apply_windows_hosts(hosts_map, restore_only=False)
        self.lbl_res.setStyleSheet("color: #059669; font-weight: bold;" if ok else "color: #dc2626;")
        self.lbl_res.setText(("✅ " if ok else "❌ ") + msg)

    def _do_restore_hosts(self):
        ok, msg = apply_windows_hosts({}, restore_only=True)
        self.lbl_res.setStyleSheet("color: #059669; font-weight: bold;" if ok else "color: #dc2626;")
        self.lbl_res.setText(("✅ " if ok else "❌ ") + msg)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GitHub 极简中文桌面管家 v3.1（多节点容灾加速版）")
        self.resize(1160, 740)

        self.cfg = load_config()
        self.client = GitHubClient(
            token=self.cfg.get("token", ""),
            proxy=self.cfg.get("proxy", ""),
            custom_mirror=self.cfg.get("custom_mirror", ""),
        )
        self.user_info = None
        self.repos: list = []
        self.current_repo: dict | None = None
        self.current_path: str = ""
        self.current_items: list = []
        self.workers: List[QThread] = []

        self._build_ui()
        self._apply_style()
        self._startup_check()

    def closeEvent(self, event):
        ACCELERATOR.stop()
        super().closeEvent(event)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 6)
        root.setSpacing(8)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(12, 8, 12, 8)

        title = QLabel("🗂️ GitHub 极简中文桌面管家")
        title.setFont(QFont("Microsoft YaHei", 13, QFont.Bold))
        top_layout.addWidget(title)

        top_layout.addStretch()

        self.btn_download_any = QPushButton("⬇️ 粘贴链接下载任意项目")
        self.btn_download_any.clicked.connect(self.open_download_dialog)
        top_layout.addWidget(self.btn_download_any)

        self.btn_network = QPushButton("🚀 加速引擎设置")
        self.btn_network.clicked.connect(self.open_network_dialog)
        top_layout.addWidget(self.btn_network)

        self.lbl_user = QLabel("未登录")
        self.lbl_user.setStyleSheet("color: #6b7280; padding: 0 6px;")
        top_layout.addWidget(self.lbl_user)

        self.btn_login = QPushButton("🔑 一键登录 GitHub")
        self.btn_login.setObjectName("PrimaryBtn")
        self.btn_login.clicked.connect(self.start_playwright_login)
        top_layout.addWidget(self.btn_login)

        self.btn_logout = QPushButton("退出账号")
        self.btn_logout.setVisible(False)
        self.btn_logout.clicked.connect(self.do_logout)
        top_layout.addWidget(self.btn_logout)

        root.addWidget(top_bar)

        splitter = QSplitter(Qt.Horizontal)

        left_panel = QFrame()
        left_panel.setObjectName("Panel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        left_btns = QHBoxLayout()
        self.btn_new_repo = QPushButton("➕ 新建项目")
        self.btn_new_repo.setObjectName("PrimaryBtn")
        self.btn_new_repo.clicked.connect(self.create_repo)
        self.btn_refresh_repos = QPushButton("🔄 刷新")
        self.btn_refresh_repos.clicked.connect(self.load_repos)
        left_btns.addWidget(self.btn_new_repo)
        left_btns.addWidget(self.btn_refresh_repos)
        left_layout.addLayout(left_btns)

        self.repo_search = QLineEdit()
        self.repo_search.setPlaceholderText("搜索我的项目...")
        self.repo_search.textChanged.connect(self._render_repo_list)
        left_layout.addWidget(self.repo_search)

        self.repo_list = QListWidget()
        self.repo_list.itemClicked.connect(self._on_repo_clicked)
        left_layout.addWidget(self.repo_list)

        splitter.addWidget(left_panel)

        right_panel = QFrame()
        right_panel.setObjectName("Panel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 10, 12, 10)
        right_layout.setSpacing(8)

        repo_bar = QHBoxLayout()
        self.lbl_repo_title = QLabel("请先等待底部加速亮绿灯，然后点右上角「🔑 一键登录 GitHub」")
        self.lbl_repo_title.setFont(QFont("Microsoft YaHei", 10.5, QFont.Bold))
        self.lbl_repo_vis = QLabel("")
        repo_bar.addWidget(self.lbl_repo_title)
        repo_bar.addWidget(self.lbl_repo_vis)
        repo_bar.addStretch()

        self.btn_toggle_vis = QPushButton("🔒 切换私密/公开")
        self.btn_toggle_vis.clicked.connect(self.toggle_visibility)
        self.btn_new_folder = QPushButton("📁 新建文件夹")
        self.btn_new_folder.clicked.connect(self.create_folder)
        self.btn_upload_files = QPushButton("📤 上传文件")
        self.btn_upload_files.setObjectName("PrimaryBtn")
        self.btn_upload_files.clicked.connect(self.pick_and_upload_files)
        self.btn_upload_dir = QPushButton("📂 上传文件夹")
        self.btn_upload_dir.clicked.connect(self.pick_and_upload_folder)
        self.btn_dl_repo = QPushButton("⬇️ 下载本项目")
        self.btn_dl_repo.clicked.connect(self.download_current_repo)

        for b in (
            self.btn_toggle_vis,
            self.btn_new_folder,
            self.btn_upload_files,
            self.btn_upload_dir,
            self.btn_dl_repo,
        ):
            b.setEnabled(False)
            repo_bar.addWidget(b)
        right_layout.addLayout(repo_bar)

        path_bar = QHBoxLayout()
        self.btn_up = QPushButton("⬆️ 上一级")
        self.btn_up.setEnabled(False)
        self.btn_up.clicked.connect(self.go_parent_dir)
        self.lbl_path = QLabel("当前路径：🏠 根目录")
        self.lbl_path.setStyleSheet("color: #374151; font-weight: bold;")
        self.btn_refresh_dir = QPushButton("🔄 刷新目录")
        self.btn_refresh_dir.setEnabled(False)
        self.btn_refresh_dir.clicked.connect(lambda: self.load_contents(self.current_path))
        path_bar.addWidget(self.btn_up)
        path_bar.addWidget(self.lbl_path)
        path_bar.addStretch()
        path_bar.addWidget(self.btn_refresh_dir)
        right_layout.addLayout(path_bar)

        drop_tip = QLabel("💡 拖拽提示：直接把 Windows 文件夹里的【单个/多个文件】或【整个文件夹】拖到下方表格，即可自动上传备份（支持长连接复用与断线自动重试）")
        drop_tip.setStyleSheet(
            "background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 6px; padding: 8px; color: #475569; font-size: 12px;"
        )
        right_layout.addWidget(drop_tip)

        self.file_table = DropFileTable()
        self.file_table.setColumnCount(4)
        self.file_table.setHorizontalHeaderLabels(["名称", "类型", "大小", "操作"])
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.file_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.file_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.file_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.file_table.setColumnWidth(3, 210)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.file_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.file_table.cellDoubleClicked.connect(self._on_file_double_clicked)
        self.file_table.paths_dropped.connect(self.upload_local_paths)
        right_layout.addWidget(self.file_table)

        splitter.addWidget(right_panel)
        splitter.setSizes([280, 860])
        root.addWidget(splitter, 1)

        status = QStatusBar()
        self.setStatusBar(status)
        self.lbl_net_status = QLabel("🚀 正在启动多节点容灾加速引擎并测速，请稍候几秒...")
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setVisible(False)
        status.addWidget(self.lbl_net_status, 1)
        status.addPermanentWidget(self.progress_bar)

    def _apply_style(self):
        self.setStyleSheet("""
            QMainWindow { background: #f3f4f6; }
            #TopBar, #Panel {
                background: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 8px;
            }
            QPushButton {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 6px;
                padding: 6px 12px;
                color: #1f2937;
                font-size: 12.5px;
            }
            QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }
            QPushButton:disabled { color: #9ca3af; background: #f3f4f6; }
            QPushButton#PrimaryBtn {
                background: #2563eb;
                color: #ffffff;
                border-color: #2563eb;
                font-weight: bold;
            }
            QPushButton#PrimaryBtn:hover { background: #1d4ed8; }
            QLineEdit {
                border: 1px solid #d1d5db;
                border-radius: 6px;
                padding: 6px 10px;
                background: #ffffff;
            }
            QLineEdit:focus { border-color: #2563eb; }
            QListWidget {
                border: 1px solid #e5e7eb;
                border-radius: 6px;
                outline: none;
            }
            QListWidget::item { padding: 8px 6px; border-bottom: 1px solid #f3f4f6; }
            QListWidget::item:selected { background: #eff6ff; color: #1d4ed8; font-weight: bold; }
            QTableWidget {
                border: 1px solid #e5e7eb;
                border-radius: 6px;
                gridline-color: #f3f4f6;
                background: #ffffff;
            }
            QHeaderView::section {
                background: #f9fafb;
                border: none;
                border-bottom: 1px solid #e5e7eb;
                padding: 6px;
                font-weight: bold;
                color: #4b5563;
            }
        """)

    def _run_worker(self, fn, on_ok, on_err=None, *args, **kwargs):
        w = WorkerThread(fn, *args, **kwargs)
        self.workers.append(w)

        def _cleanup():
            if w in self.workers:
                self.workers.remove(w)

        w.progress_text.connect(lambda txt: self.lbl_net_status.setText(txt))
        w.progress_pct.connect(self._set_progress)
        w.finished_ok.connect(lambda res: (_cleanup(), self._hide_progress(), on_ok(res)))
        w.failed.connect(
            lambda msg: (
                _cleanup(),
                self._hide_progress(),
                on_err(msg) if on_err else QMessageBox.warning(self, "操作提示", msg),
            )
        )
        w.start()
        return w

    def _set_progress(self, pct: int):
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(pct)

    def _hide_progress(self):
        self.progress_bar.setVisible(False)

    def _startup_check(self):
        def task(w: WorkerThread):
            net = auto_detect_network(
                self.cfg.get("proxy", ""),
                status_cb=lambda m: w.progress_text.emit("🚀 " + m),
            )
            user = None
            if net["ok"] and self.cfg.get("token"):
                self.client.proxy = net["proxy"]
                self.client.token = self.cfg.get("token", "")
                try:
                    user = self.client.get_user()
                except Exception:
                    user = None
            return net, user

        def on_ok(res):
            net, user = res
            self.client.proxy = net["proxy"]
            if net["ok"]:
                self.lbl_net_status.setText("🟢 " + net["message"])
            else:
                self.lbl_net_status.setText("🟡 " + net["message"])

            if user:
                self._set_logged_in(user)
                self.load_repos()

        self._run_worker(task, on_ok)

    def _set_logged_in(self, user: dict):
        self.user_info = user
        self.lbl_user.setText(f"👤 {user.get('login', '')}")
        self.lbl_user.setStyleSheet("color: #059669; font-weight: bold; padding: 0 6px;")
        self.btn_login.setVisible(False)
        self.btn_logout.setVisible(True)
        if not self.current_repo:
            self.lbl_repo_title.setText("请在左侧选择一个项目，或点「➕ 新建项目」")

    def do_logout(self):
        self.user_info = None
        self.repos = []
        self.current_repo = None
        self.cfg["token"] = ""
        save_config(self.cfg)
        self.client.token = ""
        self.lbl_user.setText("未登录")
        self.lbl_user.setStyleSheet("color: #6b7280; padding: 0 6px;")
        self.btn_login.setVisible(True)
        self.btn_logout.setVisible(False)
        self.repo_list.clear()
        self.file_table.setRowCount(0)
        self.lbl_repo_title.setText("请先点右上角「🔑 一键登录 GitHub」")
        self.lbl_repo_vis.setText("")
        for b in (
            self.btn_toggle_vis,
            self.btn_new_folder,
            self.btn_upload_files,
            self.btn_upload_dir,
            self.btn_dl_repo,
            self.btn_up,
            self.btn_refresh_dir,
        ):
            b.setEnabled(False)

    def start_playwright_login(self):
        self.btn_login.setEnabled(False)
        self.btn_login.setText("正在启动加速登录...")

        def task(w: WorkerThread):
            if not self.client.proxy:
                net = auto_detect_network(
                    self.cfg.get("proxy", ""),
                    status_cb=lambda m: w.progress_text.emit("🚀 " + m),
                )
                self.client.proxy = net["proxy"]
            token = playwright_auto_login(
                proxy=self.client.proxy,
                status_cb=lambda m: w.progress_text.emit("🔑 " + m),
            )
            self.client.token = token
            user = self.client.get_user()
            self.cfg["token"] = token
            save_config(self.cfg)
            return user

        def on_ok(user):
            self.btn_login.setEnabled(True)
            self.btn_login.setText("🔑 一键登录 GitHub")
            self._set_logged_in(user)
            self.lbl_net_status.setText(f"🟢 登录成功！欢迎回来，{user.get('login')}")
            self.load_repos()

        def on_err(msg):
            self.btn_login.setEnabled(True)
            self.btn_login.setText("🔑 一键登录 GitHub")
            self.lbl_net_status.setText("🔴 登录未完成")
            QMessageBox.warning(self, "登录提示", msg)

        self._run_worker(task, on_ok, on_err)

    def open_network_dialog(self):
        dlg = NetworkDialog(self.cfg.get("proxy", ""), self.cfg.get("custom_mirror", ""), self)
        if dlg.exec() == QDialog.Accepted:
            self.cfg["proxy"] = dlg.proxy_edit.text().strip()
            self.cfg["custom_mirror"] = dlg.mirror_edit.text().strip()
            save_config(self.cfg)
            self.client.proxy = self.cfg["proxy"]
            self.client.custom_mirror = self.cfg["custom_mirror"]
            self._startup_check()

    def load_repos(self):
        if not self.client.token:
            QMessageBox.information(self, "提示", "请先点击右上角「🔑 一键登录 GitHub」。")
            return
        self.lbl_net_status.setText("⏳ 正在加载项目列表...")

        def task(_w):
            return self.client.list_repos()

        def on_ok(repos):
            self.repos = repos
            self._render_repo_list()
            self.lbl_net_status.setText(f"🟢 已加载 {len(repos)} 个项目")
            if self.current_repo:
                for r in repos:
                    if r["full_name"] == self.current_repo["full_name"]:
                        self.current_repo = r
                        self._update_repo_header()
                        break

        self._run_worker(task, on_ok)

    def _render_repo_list(self):
        kw = self.repo_search.text().strip().lower()
        self.repo_list.clear()
        for r in self.repos:
            name = r.get("name", "")
            desc = r.get("description") or ""
            if kw and kw not in name.lower() and kw not in desc.lower():
                continue
            badge = "🔒 私密" if r.get("private") else "🌐 公开"
            item = QListWidgetItem(f"{badge}  {name}")
            item.setData(Qt.UserRole, r)
            if desc:
                item.setToolTip(desc)
            self.repo_list.addItem(item)

    def _on_repo_clicked(self, item: QListWidgetItem):
        repo = item.data(Qt.UserRole)
        if not repo:
            return
        self.current_repo = repo
        self.current_path = ""
        self._update_repo_header()
        for b in (
            self.btn_toggle_vis,
            self.btn_new_folder,
            self.btn_upload_files,
            self.btn_upload_dir,
            self.btn_dl_repo,
            self.btn_refresh_dir,
        ):
            b.setEnabled(True)
        self.load_contents("")

    def _update_repo_header(self):
        r = self.current_repo
        if not r:
            return
        self.lbl_repo_title.setText(r["name"])
        if r.get("private"):
            self.lbl_repo_vis.setText("🔒 私密（仅自己可见）")
            self.lbl_repo_vis.setStyleSheet(
                "background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:bold;"
            )
            self.btn_toggle_vis.setText("🌐 改为公开")
        else:
            self.lbl_repo_vis.setText("🌐 公开（所有人可见）")
            self.lbl_repo_vis.setStyleSheet(
                "background:#dbeafe;color:#1e40af;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:bold;"
            )
            self.btn_toggle_vis.setText("🔒 改为私密")

    def create_repo(self):
        if not self.client.token:
            QMessageBox.information(self, "提示", "请先点击右上角「🔑 一键登录 GitHub」。")
            return
        dlg = CreateRepoDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        name = dlg.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请输入项目名称。")
            return
        desc = dlg.desc_edit.text().strip()
        is_priv = dlg.rb_private.isChecked()
        self.lbl_net_status.setText(f"⏳ 正在创建项目「{name}」...")

        def task(_w):
            return self.client.create_repo(name, desc, is_priv)

        def on_ok(repo):
            self.current_repo = repo
            self.current_path = ""
            self._update_repo_header()
            self.load_repos()
            self.load_contents("")
            QMessageBox.information(self, "成功", f"项目「{repo['name']}」已创建，现在可以直接把文件拖进来了！")

        self._run_worker(task, on_ok)

    def toggle_visibility(self):
        if not self.current_repo:
            return
        target_priv = not self.current_repo.get("private", True)
        label = "🔒 私密（仅自己可见）" if target_priv else "🌐 公开（所有人可见）"
        ans = QMessageBox.question(
            self,
            "确认切换",
            f"确定要把项目「{self.current_repo['name']}」切换为 {label} 吗？",
        )
        if ans != QMessageBox.Yes:
            return

        full_name = self.current_repo["full_name"]

        def task(_w):
            return self.client.set_visibility(full_name, target_priv)

        def on_ok(repo):
            self.current_repo = repo
            self._update_repo_header()
            self.load_repos()
            self.lbl_net_status.setText(f"🟢 已将项目切换为 {label}")

        self._run_worker(task, on_ok)

    def load_contents(self, path: str):
        if not self.current_repo:
            return
        self.current_path = path.strip("/")
        self.btn_up.setEnabled(bool(self.current_path))
        self.lbl_path.setText(
            f"当前路径：🏠 根目录 / {self.current_path}" if self.current_path else "当前路径：🏠 根目录"
        )
        self.lbl_net_status.setText("⏳ 正在读取目录...")
        full_name = self.current_repo["full_name"]

        def task(_w):
            return self.client.list_contents(full_name, self.current_path)

        def on_ok(items):
            items.sort(key=lambda x: (0 if x.get("type") == "dir" else 1, x.get("name", "").lower()))
            self.current_items = items
            self._render_file_table()
            self.lbl_net_status.setText(f"🟢 目录已加载（共 {len(items)} 项）")

        self._run_worker(task, on_ok)

    def _render_file_table(self):
        self.file_table.setRowCount(len(self.current_items))
        for row, item in enumerate(self.current_items):
            is_dir = item.get("type") == "dir"
            icon = "📁 " if is_dir else "📄 "
            name_item = QTableWidgetItem(icon + item.get("name", ""))
            type_item = QTableWidgetItem("文件夹" if is_dir else "文件")
            size_item = QTableWidgetItem("-" if is_dir else self._fmt_size(item.get("size", 0)))
            self.file_table.setItem(row, 0, name_item)
            self.file_table.setItem(row, 1, type_item)
            self.file_table.setItem(row, 2, size_item)

            act_widget = QWidget()
            act_layout = QHBoxLayout(act_widget)
            act_layout.setContentsMargins(4, 2, 4, 2)
            act_layout.setSpacing(4)
            if is_dir:
                btn_open = QPushButton("打开")
                btn_open.clicked.connect(lambda _=False, p=item["path"]: self.load_contents(p))
                act_layout.addWidget(btn_open)
            else:
                btn_view = QPushButton("预览")
                btn_view.clicked.connect(lambda _=False, it=item: self.preview_file(it))
                btn_dl = QPushButton("下载")
                btn_dl.clicked.connect(lambda _=False, it=item: self.download_single_file(it))
                btn_del = QPushButton("删除")
                btn_del.setStyleSheet("color: #dc2626;")
                btn_del.clicked.connect(lambda _=False, it=item: self.delete_file(it))
                act_layout.addWidget(btn_view)
                act_layout.addWidget(btn_dl)
                act_layout.addWidget(btn_del)
            act_layout.addStretch()
            self.file_table.setCellWidget(row, 3, act_widget)
            self.file_table.setRowHeight(row, 38)

    def _on_file_double_clicked(self, row: int, _col: int):
        if row < 0 or row >= len(self.current_items):
            return
        item = self.current_items[row]
        if item.get("type") == "dir":
            self.load_contents(item["path"])
        else:
            self.preview_file(item)

    def go_parent_dir(self):
        if not self.current_path:
            return
        parent = "/".join(self.current_path.split("/")[:-1])
        self.load_contents(parent)

    def create_folder(self):
        if not self.current_repo:
            return
        name, ok = QInputDialog.getText(
            self,
            "新建文件夹",
            "请输入文件夹名称（支持多级如 docs/2026）：",
        )
        name = name.strip().strip("/")
        if not ok or not name:
            return
        full_path = f"{self.current_path}/{name}/.gitkeep" if self.current_path else f"{name}/.gitkeep"
        full_name = self.current_repo["full_name"]

        def task(_w):
            return self.client.upload_bytes(full_name, full_path, b"", f"新建文件夹 {name}")

        def on_ok(_res):
            self.load_contents(self.current_path)

        self._run_worker(task, on_ok)

    def pick_and_upload_files(self):
        if not self.current_repo:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "选择要上传的文件")
        if files:
            self.upload_local_paths(files)

    def pick_and_upload_folder(self):
        if not self.current_repo:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择要上传的整个文件夹")
        if folder:
            self.upload_local_paths([folder])

    def upload_local_paths(self, local_paths: list):
        if not self.current_repo:
            QMessageBox.information(self, "提示", "请先在左侧选中或新建一个项目，再拖入文件。")
            return

        queue: List[Tuple[Path, str]] = []
        for raw in local_paths:
            p = Path(raw)
            if not p.exists():
                continue
            if p.is_file():
                if p.name in SKIP_NAMES:
                    continue
                queue.append((p, p.name))
            elif p.is_dir():
                root_name = p.name
                for dirpath, dirnames, filenames in os.walk(p):
                    dirnames[:] = [d for d in dirnames if d not in SKIP_NAMES]
                    for fn in filenames:
                        if fn in SKIP_NAMES:
                            continue
                        fp = Path(dirpath) / fn
                        rel = fp.relative_to(p).as_posix()
                        queue.append((fp, f"{root_name}/{rel}"))

        if not queue:
            return

        full_name = self.current_repo["full_name"]
        base_dir = self.current_path
        # 缓存当前目录已有文件的 sha，避免重复查 SHA
        known_shas = {
            item["path"]: item.get("sha", "")
            for item in self.current_items
            if item.get("type") == "file" and item.get("path")
        }

        def task(w: WorkerThread):
            ok_cnt = 0
            errors = []
            total = len(queue)
            for idx, (fp, rel_path) in enumerate(queue, 1):
                target = f"{base_dir}/{rel_path}" if base_dir else rel_path
                w.progress_text.emit(f"📤 正在上传 ({idx}/{total})：{rel_path}")
                w.progress_pct.emit(int((idx - 1) / total * 100))
                try:
                    if fp.stat().st_size > 45 * 1024 * 1024:
                        raise RuntimeError("单文件超过 45MB，超出接口限制")
                    data = fp.read_bytes()
                    self.client.upload_bytes(
                        full_name,
                        target,
                        data,
                        f"上传 {rel_path}",
                        known_sha=known_shas.get(target, ""),
                    )
                    ok_cnt += 1
                except Exception as e:
                    errors.append(f"{rel_path}: {e}")
                w.progress_pct.emit(int(idx / total * 100))
            return ok_cnt, errors

        def on_ok(res):
            ok_cnt, errors = res
            self.load_contents(self.current_path)
            if errors:
                QMessageBox.warning(
                    self,
                    "部分文件上传失败",
                    f"成功上传 {ok_cnt} 个文件，失败 {len(errors)} 个：\n" + "\n".join(errors[:5]),
                )
            else:
                self.lbl_net_status.setText(f"🟢 全部上传成功（共 {ok_cnt} 个文件）！")

        self._run_worker(task, on_ok)

    def preview_file(self, item: dict):
        full_name = self.current_repo["full_name"]
        path = item["path"]
        name = item["name"]
        self.lbl_net_status.setText(f"⏳ 正在读取 {name}...")

        def task(_w):
            return self.client.get_file(full_name, path)

        def on_ok(data):
            b64 = (data.get("content") or "").replace("\n", "")
            raw = base64.b64decode(b64)
            dlg = QDialog(self)
            dlg.setWindowTitle(f"预览 - {name}")
            dlg.resize(720, 520)
            lay = QVBoxLayout(dlg)
            lower = name.lower()
            if lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")):
                lbl = QLabel()
                pix = QPixmap()
                pix.loadFromData(raw)
                lbl.setPixmap(pix.scaled(680, 460, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                lbl.setAlignment(Qt.AlignCenter)
                lay.addWidget(lbl)
            else:
                edit = QTextEdit()
                edit.setReadOnly(True)
                try:
                    edit.setPlainText(raw.decode("utf-8"))
                except Exception:
                    edit.setPlainText("该文件为二进制格式，无法以文本预览，请点击「下载」查看。")
                lay.addWidget(edit)
            dlg.exec()
            self.lbl_net_status.setText("🟢 就绪")

        self._run_worker(task, on_ok)

    def download_single_file(self, item: dict):
        save_path, _ = QFileDialog.getSaveFileName(self, "保存文件", item["name"])
        if not save_path:
            return
        full_name = self.current_repo["full_name"]
        path = item["path"]

        def task(_w):
            data = self.client.get_file(full_name, path)
            raw = base64.b64decode((data.get("content") or "").replace("\n", ""))
            Path(save_path).write_bytes(raw)
            return save_path

        def on_ok(p):
            QMessageBox.information(self, "下载完成", f"文件已保存到：\n{p}")

        self._run_worker(task, on_ok)

    def delete_file(self, item: dict):
        ans = QMessageBox.question(self, "确认删除", f"确定要删除「{item['name']}」吗？")
        if ans != QMessageBox.Yes:
            return
        full_name = self.current_repo["full_name"]

        def task(_w):
            return self.client.delete_file(full_name, item["path"], item["sha"], f"删除 {item['name']}")

        def on_ok(_res):
            self.load_contents(self.current_path)

        self._run_worker(task, on_ok)

    def download_current_repo(self):
        if not self.current_repo:
            return
        url = self.current_repo["html_url"]
        self._start_repo_download(url, "", True)

    def open_download_dialog(self):
        dlg = DownloadDialog(self)
        if dlg.exec() == QDialog.Accepted:
            url = dlg.url_edit.text().strip()
            if not url:
                return
            self._start_repo_download(url, dlg.branch_edit.text().strip(), dlg.unzip_chk.isChecked())

    def _start_repo_download(self, url: str, branch: str, unzip: bool):
        def task(w: WorkerThread):
            return self.client.download_repo_zip(
                url,
                branch=branch,
                unzip=unzip,
                progress_cb=lambda m: w.progress_text.emit("⬇️ " + m),
            )

        def on_ok(saved_path: Path):
            self.lbl_net_status.setText(f"🟢 下载完成：{saved_path}")
            QMessageBox.information(self, "下载完成", f"项目已下载并自动打开目录：\n{saved_path}")

        self._run_worker(task, on_ok)

    @staticmethod
    def _fmt_size(n: int) -> str:
        if n < 1024:
            return f"{n} B"
        if n < 1024 * 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n / (1024 * 1024):.2f} MB"


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 9))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
