#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import hashlib
import json
import sys
import time
from html import escape
from pathlib import Path
from typing import List, Dict, Any

from PyQt5.QtCore import (
    Qt,
    QSortFilterProxyModel,
    QModelIndex,
    QUrl,
    QEvent,
    QPoint,
    QTimer,
    QPropertyAnimation,
    QEasingCurve,
)
from PyQt5.QtGui import QStandardItemModel, QStandardItem, QDesktopServices, QColor, QIcon
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QFileDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QPushButton,
    QLabel,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QDockWidget,
    QAction,
    QMessageBox,
    QDialog,
    QDialogButtonBox,
    QScrollArea,
    QTextBrowser,
    QTextEdit,
    QMenu,
    QGraphicsDropShadowEffect,
)

# 获取项目文件所在目录
if getattr(sys, 'frozen', False):
    # 如果是打包后的可执行文件
    PROJECT_DIR = Path(sys.executable).parent
else:
    # 如果是脚本文件
    PROJECT_DIR = Path(__file__).parent

# 元数据文件（项目文件所在目录）
META_FILE = PROJECT_DIR / ".jobbrowser_meta.json"

# 侧栏按钮列索引常量
BM_COL_MARK = 0
BM_COL_NAME = 1
BM_COL_URL = 2
BM_COL_OPEN = 3

STAR_COL_TITLE = "标记"

# 悬停预览窗口尺寸（略大）
HOVER_WIDTH = 900
HOVER_HEIGHT = 420
# 右键/查看全文弹窗尺寸（略大）
FULL_WIDTH = 900
FULL_HEIGHT = 600
# 悬停延迟（毫秒）
HOVER_DELAY_MS = 200
# 悬停弹窗离开后延迟隐藏（毫秒）
HOVER_HIDE_DELAY = 350
# 悬停淡入/淡出时间（毫秒）
HOVER_FADE_MS = 200
# 悬停节流阈值（毫秒）：在短时间内频繁移动时不重复重启定时器
HOVER_THROTTLE_MS = 80
# 预览最大字符数（超过则截断并显示"查看全文"链接）
PREVIEW_MAX_CHARS = 800

# 在 QStandardItem 的额外 role 中存放记录 id
ID_ROLE = Qt.UserRole + 100


class PreviewDialog(QDialog):
    """
    轻量、平滑的悬停预览弹窗。
    """

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Tool)
        # 无边框、置顶、不抢焦点
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        # 使用半透明背景以避免与底层文本混合，同时保留边框以增强识别度
        try:
            self.setAttribute(Qt.WA_TranslucentBackground, False)
        except Exception:
            pass

        self._mouse_inside = False
        self._current_src_row = None
        self.resize(HOVER_WIDTH, HOVER_HEIGHT)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        # 使用 QTextBrowser 显示 HTML（支持链接）
        self.browser = QTextBrowser(self)
        self.browser.setOpenExternalLinks(True)
        self.browser.setStyleSheet("QTextBrowser { background: transparent; border: none; padding:6px; }")

        self.setStyleSheet("QDialog { background: rgba(255,255,255,245); border: 1px solid rgba(0,0,0,60); border-radius: 8px; }\nQTextBrowser { background: transparent; border: none; padding: 8px; font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; }\nQTextBrowser a { color: #1565c0; text-decoration: none; }\nQTextBrowser a:hover { text-decoration: underline; }")

        try:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(20)
            shadow.setOffset(0, 6)
            shadow.setColor(QColor(0, 0, 0, 100))
            self.setGraphicsEffect(shadow)
        except Exception:
            pass

        layout.addWidget(self.browser)

        # 淡入/淡出动画
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(HOVER_FADE_MS)
        self._anim.setEasingCurve(QEasingCurve.InOutQuad)

        # 隐藏延时器
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_with_fade)

        # 锚点点击处理（查看全文的自定义 scheme）
        self.browser.anchorClicked.connect(self._on_anchor_clicked)

    def set_content(self, text: str, source_row: int = None):
        if text is None:
            text = ""
        self._current_src_row = source_row
        # 优先使用 markdown（若可用）
        try:
            import markdown as _md  # type: ignore
            html = _md.markdown(text, extensions=["extra", "sane_lists"]) if _md else self._text_to_html(text)
        except Exception:
            html = self._text_to_html(text)

        truncated = False
        raw_text = text if isinstance(text, str) else str(text)
        if len(raw_text) > PREVIEW_MAX_CHARS:
            truncated = True
            preview_text = raw_text[:PREVIEW_MAX_CHARS]
            try:
                import markdown as _md  # type: ignore
                preview_html = _md.markdown(preview_text, extensions=["extra", "sane_lists"]) if _md else self._text_to_html(preview_text)
            except Exception:
                preview_html = self._text_to_html(preview_text)
        else:
            preview_html = html

        if truncated and source_row is not None:
            preview_html += '<p><a href="full://{row}">查看全文</a></p>'.format(row=source_row)

        self.browser.setHtml(preview_html)

    def _text_to_html(self, text: str) -> str:
        escaped = escape(text)
        paragraphs = escaped.split("\n\n")
        parts = []
        for p in paragraphs:
            converted = p.replace("\n", "<br>")
            parts.append("<p>{}</p>".format(converted))
        return "".join(parts)

    def show_at(self, global_pos: QPoint):
        screen_geo = QApplication.primaryScreen().availableGeometry()
        x = global_pos.x()
        y = global_pos.y()
        if x + HOVER_WIDTH > screen_geo.right():
            x = max(screen_geo.left(), screen_geo.right() - HOVER_WIDTH - 20)
        if y + HOVER_HEIGHT > screen_geo.bottom():
            y = max(screen_geo.top(), screen_geo.bottom() - HOVER_HEIGHT - 20)

        self.move(x, y)
        if self._hide_timer.isActive():
            self._hide_timer.stop()
        self._anim.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def enterEvent(self, event):
        self._mouse_inside = True
        if self._hide_timer.isActive():
            self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._mouse_inside = False
        self._hide_timer.start(HOVER_HIDE_DELAY)
        super().leaveEvent(event)

    def schedule_hide(self, delay_ms: int = None):
        if delay_ms is None:
            delay_ms = HOVER_HIDE_DELAY
        self._hide_timer.start(delay_ms)

    def cancel_hide(self):
        if self._hide_timer.isActive():
            self._hide_timer.stop()

    def _hide_with_fade(self):
        if self._mouse_inside:
            return
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)

        try:
            self._anim.finished.disconnect()
        except Exception:
            pass

        def _on_finished():
            try:
                self._anim.finished.disconnect(_on_finished)
            except Exception:
                pass
            self.hide()

        self._anim.finished.connect(_on_finished)
        self._anim.start()

    def _on_anchor_clicked(self, qurl: QUrl):
        try:
            scheme = qurl.scheme()
            if scheme == 'full':
                row_str = qurl.path().lstrip('/') or qurl.host()
                try:
                    row = int(row_str)
                except Exception:
                    row = self._current_src_row
                parent = self.parent()
                if parent and hasattr(parent, 'show_full_text'):
                    intro = parent._get_value(row, '岗位介绍')
                    parent.show_full_text('岗位介绍', parent._to_str(intro))
            else:
                QDesktopServices.openUrl(qurl)
        except Exception:
            pass


class ColumnFilterProxy(QSortFilterProxyModel):
    """支持"按指定列/所有列"检索的过滤器"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.search_text = ""
        self.search_column = -1  # -1 表示所有列
        self.case_sensitive = False
        self.use_regex = False

    def set_search(self, text: str):
        self.search_text = text
        self.invalidateFilter()

    def set_search_column(self, col: int):
        self.search_column = col
        self.invalidateFilter()

    def set_case_sensitive(self, cs: bool):
        self.case_sensitive = cs
        self.invalidateFilter()

    def set_use_regex(self, rgx: bool):
        self.use_regex = rgx
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self.search_text:
            return True

        model = self.sourceModel()

        def match_text(s: str) -> bool:
            if s is None:
                return False
            t = str(s)
            if self.use_regex:
                import re
                try:
                    return re.search(self.search_text, t, 0 if self.case_sensitive else re.IGNORECASE) is not None
                except re.error:
                    return False
            if not self.case_sensitive:
                return self.search_text.lower() in t.lower()
            return self.search_text in t

        if self.search_column == -1:
            for col in range(model.columnCount()):
                if model.headerData(col, Qt.Horizontal) == STAR_COL_TITLE:
                    continue
                idx = model.index(source_row, col)
                if match_text(model.data(idx)):
                    return True
            return False
        else:
            idx = model.index(source_row, self.search_column)
            return match_text(model.data(idx))


class ColumnChooserDialog(QDialog):
    """列选择对话框：勾选要显示的字段（隐藏/展示列）"""

    def __init__(self, headers: List[str], checked: List[bool], parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择展示字段")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        w = QWidget()
        form = QVBoxLayout(w)

        self.checkboxes: List[QCheckBox] = []
        for name, is_checked in zip(headers, checked):
            if name == STAR_COL_TITLE or name == "岗位介绍":
                cb = QCheckBox(f"{name}（固定/不在主表显示）")
                cb.setChecked(False if name == "岗位介绍" else True)
                cb.setEnabled(False)
            else:
                cb = QCheckBox(name)
                cb.setChecked(is_checked)
            form.addWidget(cb)
            self.checkboxes.append(cb)
        form.addStretch(1)

        scroll.setWidget(w)
        layout.addWidget(scroll)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_checked_states(self) -> List[bool]:
        return [cb.isChecked() for cb in self.checkboxes]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("岗位浏览器")
        self.resize(1280, 780)

        # 数据与字段
        self.records: List[Dict[str, Any]] = []
        self.headers: List[str] = []  # 包含 STAR_COL_TITLE
        # 根据你的示例字段纠正默认名称映射
        self.name_field = "职位名称"
        self.url_field = "详情网址"

        # 元数据
        self.meta = self._load_meta()
        self.current_data_path: str = ""  # 当前载入的数据文件绝对路径

        # 模型
        self.source_model = QStandardItemModel(self)
        self.proxy = ColumnFilterProxy(self)
        self.proxy.setSourceModel(self.source_model)

        # 视图
        self.table = QTableView(self)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.doubleClicked.connect(self.on_table_double_clicked)

        # 启用鼠标追踪（用于悬停显示整行内容）
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)
        self.table.viewport().installEventFilter(self)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.on_table_context_menu)

        # 连接当前行变化，用于记录上次浏览位置
        sel_model = self.table.selectionModel()
        sel_model.currentChanged.connect(self.on_selection_changed)

        # 检索控件
        top_bar = QHBoxLayout()
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("输入关键字，支持正则（可选）…")
        self.search_edit.textChanged.connect(self.on_search_changed)

        self.column_combo = QComboBox(self)
        self.column_combo.addItem("所有字段", -1)
        self.column_combo.currentIndexChanged.connect(self.on_search_column_changed)

        self.case_cb = QCheckBox("区分大小写", self)
        self.case_cb.toggled.connect(self.on_case_toggled)

        self.regex_cb = QCheckBox("正则", self)
        self.regex_cb.toggled.connect(self.on_regex_toggled)

        clear_btn = QPushButton("清空")
        clear_btn.clicked.connect(self.search_edit.clear)

        top_bar.addWidget(QLabel("检索:"))
        top_bar.addWidget(self.search_edit, 1)
        top_bar.addWidget(QLabel("字段:"))
        top_bar.addWidget(self.column_combo)
        top_bar.addWidget(self.case_cb)
        top_bar.addWidget(self.regex_cb)
        top_bar.addWidget(clear_btn)

        # 主布局
        central = QWidget(self)
        v = QVBoxLayout(central)
        v.addLayout(top_bar)
        v.addWidget(self.table, 1)
        self.setCentralWidget(central)

        # 侧边栏（书签/标记）— 使用四列表格
        self.bookmark_dock = QDockWidget(self)
        self.bookmark_dock.setTitleBarWidget(QWidget())
        custom_title = QLabel("已标记岗位")
        custom_title.setAlignment(Qt.AlignCenter)
        custom_title.setStyleSheet("""
                    background: #e9ecef;
                    padding: 12px;
                    font-family: 'Segoe UI', 'Microsoft YaHei UI', sans-serif;
                    font-size: 10.5pt;          
                    font-weight: 450;           
                    letter-spacing: 0.4px;      
                    color: #2c3e50;             
                    border-bottom: 1px solid #dee2e6;
                    qproperty-alignment: 'AlignVCenter';
                """)
        self.bookmark_dock.setTitleBarWidget(custom_title)
        self.bookmark_table = QTableWidget(self.bookmark_dock)
        self.bookmark_table.setColumnCount(4)
        self.bookmark_table.setHorizontalHeaderLabels(["标记", "职位名称", "详情网址", "打开"])
        self.bookmark_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.bookmark_table.doubleClicked.connect(self.on_bookmark_double_clicked)
        self.bookmark_table.itemChanged.connect(self.on_bookmark_item_changed)
        self.bookmark_table.viewport().installEventFilter(self)
        self.bookmark_table.setMouseTracking(True)
        self.bookmark_table.viewport().setMouseTracking(True)
        self.bookmark_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bookmark_table.customContextMenuRequested.connect(self.on_bookmark_context_menu)
        self.bookmark_dock.setWidget(self.bookmark_table)
        self.addDockWidget(Qt.RightDockWidgetArea, self.bookmark_dock)

        self._bm_signal_guard = False

        # 悬停管理
        self._hover_current_source_row = None
        self._hover_target_source_row = None
        self._hover_last_global_pos = None
        self._hover_last_move_ts = 0.0

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._on_hover_timeout)

        self._hover_dialog = PreviewDialog(self)

        # 菜单与动作
        self._build_menus()

        # 初始空数据
        self._setup_empty_model()

        # 应用样式
        self.apply_styles()

        # 如果上次打开的文件存在，尝试恢复
        last = self.meta.get('last_opened')
        if last and Path(last).exists():
            try:
                with open(last, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                records = []
                for ln, line in enumerate(lines, 1):
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        obj = json.loads(s)
                        if isinstance(obj, dict):
                            records.append(obj)
                    except Exception:
                        pass
                if records:
                    self.current_data_path = str(Path(last).resolve())
                    self.load_records(records)
                    # 恢复最后位置
                    file_meta = self.meta.get('files', {}).get(self.current_data_path, {})
                    last_pos_id = file_meta.get('last_pos')
                    if last_pos_id:
                        self._restore_last_position(last_pos_id)
            except Exception:
                pass

    # ---------------- 元数据读写 -----------------
    def _load_meta(self) -> Dict[str, Any]:
        try:
            if META_FILE.exists():
                with open(META_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_meta(self):
        try:
            with open(META_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.meta, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------------- 记录 ID 相关 -----------------
    def _record_id(self, record: Dict[str, Any]) -> str:
        # 优先使用详情网址作为唯一标识符
        val = record.get(self.url_field)
        if val:
            return str(val)
        # 否则通过 json 排序生成 sha1
        try:
            s = json.dumps(record, ensure_ascii=False, sort_keys=True)
        except Exception:
            s = str(record)
        return hashlib.sha1(s.encode('utf-8')).hexdigest()

    def _record_id_from_source_row(self, source_row: int) -> str:
        idx = self.source_model.index(source_row, 0)
        rid = self.source_model.data(idx, ID_ROLE)
        if rid:
            return rid
        # 回退：尝试从 model 的其它列构造
        try:
            # 尝试读取 url_field 列
            if self.url_field in self.headers:
                col = self.headers.index(self.url_field)
                rid = self.source_model.data(self.source_model.index(source_row, col), Qt.UserRole) or self.source_model.data(self.source_model.index(source_row, col))
                if rid:
                    return str(rid)
        except Exception:
            pass
        # 最后使用 row 编号（不稳定，但作为回退）
        return f"row:{source_row}"

    # ---------------- UI 样式 -----------------
    def apply_styles(self):
        style = """
        QMainWindow { background-color: #f5f5f7; }
        QTableView, QTableWidget { background-color: white; alternate-background-color: #f8f9fa; gridline-color: #e9ecef; border: 1px solid #dee2e6; border-radius: 6px; outline: 0; }
        QTableView::item, QTableWidget::item { padding: 4px; border: none; }
        QTableView::item:selected, QTableWidget::item:selected { background-color: #e3f2fd; color: #000; }
        QHeaderView::section { background-color: #e9ecef; padding: 8px; border: none; border-right: 1px solid #dee2e6; font-weight: 500; }
        QHeaderView::section:last { border-right: none; }
        QLineEdit, QComboBox { padding: 6px 8px; border: 1px solid #ced4da; border-radius: 4px; background-color: white; selection-background-color: #2196f3; selection-color: white; }
        QLineEdit:focus, QComboBox:focus { border: 1px solid #2196f3; }
        QPushButton { background-color: #f8f9fa; border: 1px solid #ced4da; border-radius: 4px; padding: 6px 12px; font-weight: 500; }
        QPushButton:hover { background-color: #e9ecef; }
        QPushButton:pressed { background-color: #dee2e6; }
        QPushButton:focus { outline: none; border: 1px solid #2196f3; }
        QCheckBox { spacing: 6px; }
        QCheckBox::indicator { width: 18px; height: 18px; }
        QTextBrowser, QTextEdit { border: 1px solid #ced4da; border-radius: 6px; background-color: white; padding: 4px; }
        QDockWidget { titlebar-normal-icon: url(close.png); titlebar-close-icon: url(close.png); }
        QDockWidget::title { background: #e9ecef; padding: 8px; border: none; border-bottom: 1px solid #dee2e6; }
        QMenuBar { background-color: #f8f9fa; border-bottom: 1px solid #dee2e6; padding: 4px; }
        QMenuBar::item { padding: 6px 10px; background: transparent; border-radius: 4px; }
        QMenuBar::item:selected { background: #e9ecef; }
        QMenu { background-color: white; border: 1px solid #dee2e6; padding: 4px; border-radius: 4px; }
        QMenu::item { padding: 6px 30px 6px 20px; }
        QMenu::item:selected { background-color: #e3f2fd; }
        QScrollBar:vertical { border: none; background: #f8f9fa; width: 12px; margin: 0px; }
        QScrollBar::handle:vertical { background: #ced4da; border-radius: 6px; min-height: 20px; }
        #SearchWidget { background-color: #f8f9fa; border-bottom: 1px solid #dee2e6; padding: 8px; }
        """
        self.setStyleSheet(style)

    # ---------------- UI 构建 -----------------
    def _build_menus(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu("文件(&F)")
        act_open = QAction("打开 JSON 行文件…", self)
        act_open.triggered.connect(self.open_file)
        file_menu.addAction(act_open)

        file_menu.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        view_menu = menubar.addMenu("视图(&V)")
        act_columns = QAction("选择展示字段…", self)
        act_columns.triggered.connect(self.choose_columns)
        view_menu.addAction(act_columns)

    # ---------------- 数据与模型 -----------------
    def _setup_empty_model(self):
        self.source_model.clear()
        self.source_model.setColumnCount(0)
        self.column_combo.clear()
        self.column_combo.addItem("所有字段", -1)

    def open_file(self):
        initial = self.meta.get('last_opened_dir', str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "选择 JSON 行数据文件", initial, "JSON/NDJSON (*.json *.jsonl *.ndjson);;所有文件 (*)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            records = []
            for ln, line in enumerate(lines, 1):
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        records.append(obj)
                    else:
                        raise ValueError("每行必须是一个字典对象")
                except json.JSONDecodeError as e:
                    raise ValueError(f"第 {ln} 行 JSON 解析失败: {e}")
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return

        if not records:
            QMessageBox.information(self, "提示", "文件为空或无有效字典行。")
            return

        self.current_data_path = str(Path(path).resolve())
        # 记住上次打开目录
        self.meta['last_opened_dir'] = str(Path(path).parent)
        self.meta['last_opened'] = self.current_data_path
        self._save_meta()

        self.load_records(records)

    def load_records(self, records: List[Dict[str, Any]]):
        if not records:
            self._setup_empty_model()
            return

        self.records = records

        # 生成字段列表（顺序以首条记录为准）
        keys = list(records[0].keys())
        self.headers = [STAR_COL_TITLE] + keys

        self.source_model.clear()
        self.source_model.setColumnCount(len(self.headers))
        self.source_model.setHorizontalHeaderLabels(self.headers)

        # 填充数据
        for r in records:
            row_items: List[QStandardItem] = []
            # 标记列：可勾选
            star_item = QStandardItem()
            star_item.setCheckable(True)
            star_item.setEditable(False)
            star_item.setCheckState(Qt.Unchecked)

            # 计算并存储记录 id
            rid = self._record_id(r)
            star_item.setData(rid, ID_ROLE)
            row_items.append(star_item)

            for k in keys:
                v = r.get(k, "")
                if k == "岗位介绍":
                    full_text = self._to_str(v)
                    short_text = (full_text[:50] + "...") if len(full_text) > 50 else full_text
                    it = QStandardItem(short_text)
                    it.setToolTip(full_text)
                    it.setData(v, Qt.UserRole)
                else:
                    it = QStandardItem(self._to_str(v))
                    it.setData(v, Qt.UserRole)
                row_items.append(it)
            self.source_model.appendRow(row_items)

        self.table.resizeColumnsToContents()

        # 检索字段下拉
        self.column_combo.blockSignals(True)
        self.column_combo.clear()
        self.column_combo.addItem("所有字段", -1)
        for i, h in enumerate(self.headers):
            if h == STAR_COL_TITLE:
                continue
            self.column_combo.addItem(h, i)
        self.column_combo.blockSignals(False)

        # 隐藏岗位介绍列
        try:
            if "岗位介绍" in self.headers:
                src_col = self.headers.index("岗位介绍")
                if self.source_model.rowCount() > 0:
                    proxy_index = self.proxy.mapFromSource(self.source_model.index(0, src_col))
                    if proxy_index.isValid():
                        self.table.setColumnHidden(proxy_index.column(), True)
        except Exception:
            pass

        # 连接标记变化信号：通过 dataChanged 捕捉复选框更改
        self.source_model.dataChanged.connect(self.on_source_data_changed)

        # 清空侧栏
        self.bookmark_table.setRowCount(0)
        self._resize_bookmark_columns()

        # 如果 meta 中存在该文件的书签信息，恢复书签
        if self.current_data_path:
            file_meta = self.meta.get('files', {}).get(self.current_data_path, {})
            bookmarks = file_meta.get('bookmarks', [])
            if bookmarks:
                self._apply_bookmarks_set(set(bookmarks))

    def _apply_bookmarks_set(self, bookmark_ids: set):
        # 根据记录 id 恢复勾选，并构建侧栏
        for src_row in range(self.source_model.rowCount()):
            idx = self.source_model.index(src_row, 0)
            rid = self.source_model.data(idx, ID_ROLE)
            if rid and rid in bookmark_ids:
                # 设置 CheckState（会触发 on_source_data_changed -> _sync_bookmark_for_row）
                self.source_model.setData(idx, Qt.Checked, Qt.CheckStateRole)

    def _to_str(self, v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, (list, dict)):
            try:
                return json.dumps(v, ensure_ascii=False)
            except Exception:
                return str(v)
        return str(v)

    # ---------------- 检索相关 -----------------
    def on_search_changed(self, text: str):
        self.proxy.set_search(text)

    def on_search_column_changed(self):
        col = self.column_combo.currentData()
        self.proxy.set_search_column(col if isinstance(col, int) else -1)

    def on_case_toggled(self, checked: bool):
        self.proxy.set_case_sensitive(checked)

    def on_regex_toggled(self, checked: bool):
        self.proxy.set_use_regex(checked)

    # ---------------- 列显示控制 -----------------
    def choose_columns(self):
        if not self.headers:
            return
        shown = [not self.table.isColumnHidden(i) for i in range(len(self.headers))]
        dlg = ColumnChooserDialog(self.headers, shown, self)
        if dlg.exec_() == QDialog.Accepted:
            states = dlg.get_checked_states()
            for i, state in enumerate(states):
                if self.headers[i] == STAR_COL_TITLE or self.headers[i] == "岗位介绍":
                    self.table.setColumnHidden(i, True if self.headers[i] == "岗位介绍" else False)
                else:
                    self.table.setColumnHidden(i, not state)

    # ---------------- 书签/标记逻辑 -----------------
    def on_source_data_changed(self, top_left: QModelIndex, bottom_right: QModelIndex, roles: List[int] = []):
        for row in range(top_left.row(), bottom_right.row() + 1):
            for col in range(top_left.column(), bottom_right.column() + 1):
                if col != 0:
                    continue
                idx = self.source_model.index(row, 0)
                st = self.source_model.data(idx, Qt.CheckStateRole)
                checked = (st == Qt.Checked)
                self._sync_bookmark_for_row(row, checked)

    def _sync_bookmark_for_row(self, source_row: int, checked: bool):
        existing_row = self._find_bookmark_row(source_row)
        rid = self._record_id_from_source_row(source_row)
        if checked:
            name = self._get_value(source_row, self.name_field)
            url = self._get_value(source_row, self.url_field)
            if existing_row is None:
                row = self.bookmark_table.rowCount()
                self.bookmark_table.insertRow(row)
                mark_item = QTableWidgetItem()
                mark_item.setFlags(mark_item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                mark_item.setCheckState(Qt.Checked)
                mark_item.setData(Qt.UserRole, source_row)
                # 额外存储记录 id 到侧栏标记项的 tooltip（便于恢复/调试）
                mark_item.setToolTip(rid)
                self.bookmark_table.setItem(row, BM_COL_MARK, mark_item)

                name_item = QTableWidgetItem(self._to_str(name))
                name_item.setData(Qt.UserRole, source_row)
                self.bookmark_table.setItem(row, BM_COL_NAME, name_item)

                url_item = QTableWidgetItem(self._to_str(url))
                self.bookmark_table.setItem(row, BM_COL_URL, url_item)

                btn = QPushButton("打开")
                btn.setProperty("source_row", source_row)
                btn.clicked.connect(self.on_open_bookmark_url_clicked)
                self.bookmark_table.setCellWidget(row, BM_COL_OPEN, btn)
            else:
                self._bm_signal_guard = True
                self.bookmark_table.item(existing_row, BM_COL_MARK).setCheckState(Qt.Checked)
                self.bookmark_table.item(existing_row, BM_COL_NAME).setText(self._to_str(name))
                self.bookmark_table.item(existing_row, BM_COL_URL).setText(self._to_str(url))
                w = self.bookmark_table.cellWidget(existing_row, BM_COL_OPEN)
                if isinstance(w, QPushButton):
                    w.setProperty("source_row", source_row)
                self._bm_signal_guard = False
        else:
            if existing_row is not None:
                self.bookmark_table.removeRow(existing_row)

        self._resize_bookmark_columns()

        # 保存元数据（即时）
        if self.current_data_path:
            files = self.meta.setdefault('files', {})
            fmeta = files.setdefault(self.current_data_path, {})
            # 构造当前书签 id 列表
            bset = set()
            for r in range(self.source_model.rowCount()):
                idx = self.source_model.index(r, 0)
                if self.source_model.data(idx, Qt.CheckStateRole) == Qt.Checked:
                    rid = self.source_model.data(idx, ID_ROLE)
                    if rid:
                        bset.add(rid)
            fmeta['bookmarks'] = list(bset)
            self._save_meta()

    def _bookmark_text_for_row(self, source_row: int) -> str:
        name = self._get_value(source_row, self.name_field)
        url = self._get_value(source_row, self.url_field)
        name = self._to_str(name)
        url = self._to_str(url)
        if url:
            return f"{name} — {url}"
        return name

    def _get_value(self, source_row: int, key: str):
        if not key:
            return ""
        try:
            col = self.headers.index(key)
        except ValueError:
            return ""
        idx = self.source_model.index(source_row, col)
        return self.source_model.data(idx, Qt.UserRole) or self.source_model.data(idx)

    def _find_bookmark_row(self, source_row: int):
        for i in range(self.bookmark_table.rowCount()):
            item = self.bookmark_table.item(i, BM_COL_MARK)
            if item and item.data(Qt.UserRole) == source_row:
                return i
        return None

    def on_bookmark_double_clicked(self, index: QModelIndex):
        row = index.row()
        mark_item = self.bookmark_table.item(row, BM_COL_MARK)
        if not mark_item:
            return
        source_row = mark_item.data(Qt.UserRole)
        if source_row is None:
            return
        source_index = self.source_model.index(source_row, 0)
        proxy_index = self.proxy.mapFromSource(source_index)
        if not proxy_index.isValid():
            self.search_edit.clear()
            proxy_index = self.proxy.mapFromSource(source_index)
        if proxy_index.isValid():
            self.table.selectRow(proxy_index.row())
            self.table.scrollTo(proxy_index, QTableView.PositionAtCenter)

    def on_bookmark_item_changed(self, item: QTableWidgetItem):
        if self._bm_signal_guard:
            return
        if item.column() != BM_COL_MARK:
            return
        source_row = item.data(Qt.UserRole)
        if source_row is None:
            return
        if item.checkState() == Qt.Unchecked:
            star_idx = self.source_model.index(source_row, 0)
            self._bm_signal_guard = True
            self.source_model.setData(star_idx, Qt.Unchecked, Qt.CheckStateRole)
            self._bm_signal_guard = False

    def on_open_bookmark_url_clicked(self):
        btn = self.sender()
        if not isinstance(btn, QPushButton):
            return
        source_row = btn.property("source_row")
        url = self._get_value(source_row, self.url_field)
        url = self._to_str(url)
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def on_table_double_clicked(self, proxy_index: QModelIndex):
        source_index = self.proxy.mapToSource(proxy_index)
        if not source_index.isValid():
            return
        row = source_index.row()
        col = source_index.column()
        if col == 0:
            star_idx = self.source_model.index(row, 0)
            st = self.source_model.data(star_idx, Qt.CheckStateRole)
            self.source_model.setData(star_idx, Qt.Unchecked if st == Qt.Checked else Qt.Checked, Qt.CheckStateRole)
            return
        header = self.headers[col] if 0 <= col < len(self.headers) else None
        if header == "岗位介绍":
            idx = self.source_model.index(row, col)
            full = self.source_model.data(idx, Qt.UserRole) or self.source_model.data(idx)
            self.show_full_text("岗位介绍", self._to_str(full))
            return

    def _resize_bookmark_columns(self):
        self.bookmark_table.resizeColumnsToContents()
        self.bookmark_table.setColumnWidth(BM_COL_MARK, 56)
        self.bookmark_table.setColumnWidth(BM_COL_OPEN, 72)

    def show_full_text(self, title: str, text: str):
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        layout = QVBoxLayout(dlg)
        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setPlainText(text if text is not None else "")
        layout.addWidget(text_edit)
        dlg.resize(FULL_WIDTH, FULL_HEIGHT)
        dlg.exec_()

    # ----------------- 悬停预览与右键菜单 -----------------
    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseMove:
            now_ts = time.monotonic()
            if obj is self.table.viewport():
                pos = event.pos()
                proxy_idx = self.table.indexAt(pos)
                if proxy_idx.isValid():
                    source_idx = self.proxy.mapToSource(proxy_idx)
                    src_row = source_idx.row()
                    intro = self._get_value(src_row, "岗位介绍")
                    if intro:
                        if (now_ts - self._hover_last_move_ts) < (HOVER_THROTTLE_MS / 1000.0) and self._hover_target_source_row == src_row:
                            self._hover_last_move_ts = now_ts
                        else:
                            self._hover_target_source_row = src_row
                            global_pos = self.table.viewport().mapToGlobal(pos)
                            self._hover_last_global_pos = global_pos + QPoint(12, 12)
                            self._hover_timer.start(HOVER_DELAY_MS)
                            self._hover_last_move_ts = now_ts
                    else:
                        self._hover_target_source_row = None
                        self._hover_last_global_pos = None
                        self._hover_timer.stop()
                        self._hover_dialog.schedule_hide()
                else:
                    self._hover_target_source_row = None
                    self._hover_last_global_pos = None
                    self._hover_timer.stop()
                    self._hover_dialog.schedule_hide()
            elif obj is self.bookmark_table.viewport():
                pos = event.pos()
                idx = self.bookmark_table.indexAt(pos)
                if idx.isValid():
                    row = idx.row()
                    mark_item = self.bookmark_table.item(row, BM_COL_MARK)
                    if mark_item:
                        src_row = mark_item.data(Qt.UserRole)
                        if src_row is not None:
                            intro = self._get_value(src_row, "岗位介绍")
                            if intro:
                                if (now_ts - self._hover_last_move_ts) < (HOVER_THROTTLE_MS / 1000.0) and self._hover_target_source_row == src_row:
                                    self._hover_last_move_ts = now_ts
                                else:
                                    self._hover_target_source_row = src_row
                                    global_pos = self.bookmark_table.viewport().mapToGlobal(pos)
                                    self._hover_last_global_pos = global_pos + QPoint(12, 12)
                                    self._hover_timer.start(HOVER_DELAY_MS)
                                    self._hover_last_move_ts = now_ts
                            else:
                                self._hover_target_source_row = None
                                self._hover_last_global_pos = None
                                self._hover_timer.stop()
                                self._hover_dialog.schedule_hide()
                else:
                    self._hover_target_source_row = None
                    self._hover_last_global_pos = None
                    self._hover_timer.stop()
                    self._hover_dialog.schedule_hide()
        elif event.type() == QEvent.Leave:
            if obj is self.table.viewport() or obj is self.bookmark_table.viewport():
                self._hover_target_source_row = None
                self._hover_last_global_pos = None
                self._hover_timer.stop()
                self._hover_dialog.schedule_hide()
        return super().eventFilter(obj, event)

    def _on_hover_timeout(self):
        if self._hover_target_source_row is None:
            return
        if self._hover_target_source_row == self._hover_current_source_row:
            return
        src_row = self._hover_target_source_row
        intro = self._get_value(src_row, "岗位介绍")
        if not intro:
            self._hover_dialog.schedule_hide()
            return
        pos = self._hover_last_global_pos if self._hover_last_global_pos is not None else QPoint(200, 200)
        self._hover_dialog.set_content(self._to_str(intro), src_row)
        self._hover_dialog.show_at(pos)
        self._hover_current_source_row = src_row

    def _full_row_text(self, source_row: int) -> str:
        parts = []
        for h in self.headers:
            if h == STAR_COL_TITLE:
                continue
            val = self._get_value(source_row, h)
            parts.append("**{}**: {}".format(escape(h), escape(self._to_str(val))))
        return "\n\n".join(parts)

    def _to_html(self, text: str) -> str:
        escaped = escape(text)
        paragraphs = escaped.split("\n\n")
        html = "".join("<p>{}</p>".format(p.replace("\n", "<br>")) for p in paragraphs)
        return html

    def on_table_context_menu(self, pos):
        proxy_idx = self.table.indexAt(pos)
        if not proxy_idx.isValid():
            return
        source_idx = self.proxy.mapToSource(proxy_idx)
        src_row = source_idx.row()
        menu = QMenu(self)
        act_view = QAction("查看全文（整行）", self)
        act_view.triggered.connect(lambda: self.show_full_text("岗位详情", self._full_row_text(src_row)))
        menu.addAction(act_view)
        header = self.headers[source_idx.column()] if 0 <= source_idx.column() < len(self.headers) else None
        if header == "岗位介绍":
            full = self._get_value(src_row, "岗位介绍")
            act_view_col = QAction("查看岗位介绍全文", self)
            act_view_col.triggered.connect(lambda: self.show_full_text("岗位介绍", self._to_str(full)))
            menu.addAction(act_view_col)
        menu.exec_(self.table.viewport().mapToGlobal(pos))

    def on_bookmark_context_menu(self, pos):
        idx = self.bookmark_table.indexAt(pos)
        if not idx.isValid():
            return
        row = idx.row()
        mark_item = self.bookmark_table.item(row, BM_COL_MARK)
        if not mark_item:
            return
        src_row = mark_item.data(Qt.UserRole)
        if src_row is None:
            return
        menu = QMenu(self)
        act_view = QAction("查看全文（整行）", self)
        act_view.triggered.connect(lambda: self.show_full_text("岗位详情", self._full_row_text(src_row)))
        menu.addAction(act_view)
        full = self._get_value(src_row, "岗位介绍")
        if full:
            act_view_intro = QAction("查看岗位介绍全文", self)
            act_view_intro.triggered.connect(lambda: self.show_full_text("岗位介绍", self._to_str(full)))
            menu.addAction(act_view_intro)
        menu.exec_(self.bookmark_table.viewport().mapToGlobal(pos))

    # --------------- 记录与恢复上次浏览位置 --------------
    def on_selection_changed(self, current: QModelIndex, previous: QModelIndex):
        # 当选中行变化时，记录当前数据文件的 last_pos（记录 id）并保存
        if not current.isValid():
            return
        src = self.proxy.mapToSource(current)
        if not src.isValid():
            return
        src_row = src.row()
        rid = self._record_id_from_source_row(src_row)
        if self.current_data_path:
            files = self.meta.setdefault('files', {})
            fmeta = files.setdefault(self.current_data_path, {})
            fmeta['last_pos'] = rid
            self._save_meta()

    def _restore_last_position(self, rid: str):
        # 在 source_model 中查找记录 id 并选中/滚动到该行
        for r in range(self.source_model.rowCount()):
            idx = self.source_model.index(r, 0)
            if self.source_model.data(idx, ID_ROLE) == rid:
                proxy_index = self.proxy.mapFromSource(self.source_model.index(r, 0))
                if proxy_index.isValid():
                    self.table.selectRow(proxy_index.row())
                    self.table.scrollTo(proxy_index, QTableView.PositionAtCenter)
                break

    # --------------- 关闭/退出时保存状态 -----------------
    def closeEvent(self, event):
        # 保存最后打开的文件路径
        if self.current_data_path:
            self.meta['last_opened'] = self.current_data_path
        self._save_meta()
        super().closeEvent(event)



# ---------------- 入口 -----------------

def main():
    app = QApplication(sys.argv)
    app_icon = QIcon("assets/icon.png")

    app.setWindowIcon(app_icon)
    mw = MainWindow()
    mw.show()
    sys.exit(app.exec_())



if __name__ == "__main__":
    main()