# -*- coding: utf-8 -*-
"""Three-step production UI, reusing existing controls and Engine Facade."""
from copy import deepcopy
from pathlib import Path
import sys
import traceback
from urllib.parse import urlsplit
from .qt_compat import QtCore, QtGui, QtWidgets
from . import production_workflow, source_observation, workflow_state, report


def _load_unified_ai_classes():
    """Import the shared SonaTools AI connection widget when available."""
    try:
        from _tool_common.ai_connection_vault import AIConnectionConfig
        from _tool_common.ai_connection_widget import UnifiedAIConnectionWidget
        return UnifiedAIConnectionWidget, AIConnectionConfig
    except ImportError:
        maya_root = Path(__file__).resolve().parents[2]
        if (maya_root / "_tool_common").is_dir() and str(maya_root) not in sys.path:
            sys.path.insert(0, str(maya_root))
            try:
                from _tool_common.ai_connection_vault import AIConnectionConfig
                from _tool_common.ai_connection_widget import UnifiedAIConnectionWidget
                return UnifiedAIConnectionWidget, AIConnectionConfig
            except ImportError:
                return None, None
        return None, None

VERSION = "0.12.0"
TAB_NAME_OPTION_VAR = "SonaTools_AI_LOD_SelectedTab_v3"
STEP_OPTION_VAR = "SonaTools_AI_LOD_WorkflowStep_v1"
STATUS = {
    "not_started": "",
    "needs_review": "確認待ち",
    "complete": "完了",
    "warning": "警告",
}
STEP_NAMES = ("準備", "LOD設計", "生成・確認")

PRESET_DISPLAY_LABELS = {
    "third_person_character": "アクションキャラ（全身）",
    "dialogue_character": "会話キャラ（顔・表情重視）",
    "first_person_weapon": "一人称武器（手元・照準）",
    "crowd_character": "モブ・群衆（シルエット重視）",
    "mobile_environment": "背景・遠景（モバイル向け）",
    "custom": "カスタム",
}

REDUCER_DISPLAY_LABELS = {
    "maya_poly_reduce": "Maya標準（polyReduce）",
    "standard_qem": "標準QEM（形状ベース）",
    "semantic_qem": "部位優先QEM（おすすめ）",
    "semantic_quad_poly_reduce": "四角形維持（Quad優先）",
    "semantic_edge_loop_quad": "エッジループ維持（Quad優先）",
    "quality_retriangulation": "平面リトポ最適化（実験的・静的用）",
    "compare_all": "3方式まとめて比較",
}

REDUCER_SHORT_LABELS = {
    "maya_poly_reduce": "Maya標準",
    "standard_qem": "標準QEM",
    "semantic_qem": "部位優先QEM",
    "semantic_quad_poly_reduce": "四角形維持",
    "semantic_edge_loop_quad": "ループ維持",
    "quality_retriangulation": "平面最適化",
    "compare_all": "3方式比較",
}

CHANNEL_DISPLAY_LABELS = {
    "semantic_importance": "部位",
    "silhouette_importance": "シルエット",
    "deformation_importance": "変形",
    "texture_importance": "UV・見た目",
    "gameplay_importance": "用途",
}

PRO_DARK_QSS = """
QDialog {
    background-color: #20232A;
    color: #E5E9F0;
    font-family: "Segoe UI", "Yu Gothic UI", "Meiryo", sans-serif;
    font-size: 12px;
}
QWidget {
    color: #E5E9F0;
    font-family: "Segoe UI", "Yu Gothic UI", "Meiryo", sans-serif;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: transparent;
}
QScrollBar:vertical {
    background: #1A1D24;
    width: 8px;
    margin: 2px 0;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #3E4656;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #556075;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: #1A1D24;
    height: 8px;
    margin: 0 2px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #3E4656;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #556075;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}
QFrame#headerBar {
    background-color: #272B34;
    border: 1px solid #353B48;
    border-radius: 6px;
}
QLabel#appTitle {
    font-size: 15px;
    font-weight: 700;
    color: #F8FAFC;
}
QLabel#appSubtitle {
    font-size: 11px;
    color: #94A3B8;
}
QLabel#targetBadge {
    background-color: #1A1D23;
    color: #93C5FD;
    border: 1px solid #384152;
    border-radius: 4px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#modeBadge {
    background-color: #1A1D23;
    color: #CBD5E1;
    border: 1px solid #384152;
    border-radius: 4px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#modeBadge[aiMode="true"] {
    background-color: #1E293B;
    color: #7DD3FC;
    border: 1px solid #0284C7;
}
QPushButton#modeChoiceButton {
    background-color: #1B1F27;
    color: #CBD5E1;
    border: 1px solid #353B48;
    border-radius: 6px;
    padding: 8px 12px;
    min-height: 36px;
    font-weight: 600;
    text-align: left;
}
QPushButton#modeChoiceButton:hover {
    background-color: #252B36;
    border-color: #60A5FA;
}
QPushButton#modeChoiceButton:checked {
    background-color: #1E3A5F;
    color: #FFFFFF;
    border: 2px solid #3B82F6;
}
QLabel#sectionTitle {
    font-size: 12px;
    font-weight: 700;
    color: #F1F5F9;
}
QLabel#mutedLabel, QLabel#hintLabel {
    color: #94A3B8;
    font-size: 11px;
}
QLabel#lodBadge {
    background-color: #1D222B;
    color: #CBD5E1;
    border: 1px solid #3A4150;
    border-radius: 4px;
    padding: 2px 8px;
    font-weight: 700;
    min-width: 44px;
}
QLabel#reductionLabel {
    color: #94A3B8;
    font-size: 11px;
    min-width: 44px;
}
QLabel#summaryBox, QLabel#statusPanel {
    background-color: #1A1D24;
    border: 1px solid #323846;
    border-radius: 5px;
    padding: 7px 10px;
    color: #CBD5E1;
    font-size: 11px;
}
QLabel#alertBanner {
    background-color: #362519;
    border: 1px solid #854D0E;
    border-left: 4px solid #F59E0B;
    border-radius: 4px;
    padding: 6px 10px;
    color: #FDE68A;
    font-size: 11px;
}
QLabel#alertBanner[severity="error"] {
    background-color: #381D22;
    border: 1px solid #991B1B;
    border-left: 4px solid #EF4444;
    color: #FECACA;
}
QLabel#alertBanner[severity="ok"] {
    background-color: #172E24;
    border: 1px solid #166534;
    border-left: 4px solid #22C55E;
    color: #BBF7D0;
}
QLabel#previewFrame {
    background-color: #16191F;
    border: 1px solid #323846;
    border-radius: 5px;
    color: #64748B;
    padding: 6px;
}
QFrame#card {
    background-color: #272B34;
    border: 1px solid #353B48;
    border-radius: 6px;
}
QFrame#subCard {
    background-color: #1E222A;
    border: 1px solid #323846;
    border-radius: 5px;
}
QGroupBox {
    background-color: #272B34;
    border: 1px solid #353B48;
    border-radius: 6px;
    margin-top: 10px;
    padding: 12px 10px 8px 10px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #93C5FD;
}
QGroupBox#foldBox {
    background-color: #22262E;
    border: 1px solid #323846;
    border-radius: 5px;
    margin-top: 8px;
    padding: 8px 8px 6px 8px;
    font-weight: 600;
    font-size: 11px;
    color: #94A3B8;
}
QGroupBox#foldBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #CBD5E1;
}
QGroupBox::indicator {
    width: 13px;
    height: 13px;
    border-radius: 3px;
    border: 1px solid #64748B;
    background-color: #171A20;
}
QGroupBox::indicator:hover {
    border-color: #93C5FD;
}
QGroupBox::indicator:checked {
    background-color: #2563EB;
    border: 2px solid #93C5FD;
}
QTabWidget::pane {
    border: 1px solid #353B48;
    border-radius: 6px;
    background-color: #20232A;
    top: -1px;
}
QTabBar::tab {
    background-color: #1B1E24;
    color: #94A3B8;
    border: 1px solid #323846;
    border-bottom: none;
    padding: 7px 14px;
    margin-right: 4px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    font-weight: 600;
    min-width: 112px;
}
QTabBar::tab:hover {
    background-color: #252A34;
    color: #E2E8F0;
}
QTabBar::tab:selected {
    background-color: #2A303C;
    color: #FFFFFF;
    border-color: #475569;
    border-bottom: 2px solid #3B82F6;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #171A20;
    color: #F1F5F9;
    border: 1px solid #3D4556;
    border-radius: 4px;
    padding: 4px 8px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #60A5FA;
}
QComboBox {
    padding-right: 24px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid #323846;
    background-color: #252A36;
    border-top-right-radius: 3px;
    border-bottom-right-radius: 3px;
}
QComboBox::drop-down:hover {
    background-color: #323948;
}
QComboBox QAbstractItemView {
    background-color: #1B1E24;
    color: #F1F5F9;
    border: 1px solid #475569;
    selection-background-color: #2563EB;
}
QSpinBox, QDoubleSpinBox {
    padding-right: 18px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px;
    border-left: 1px solid #323846;
    border-bottom: 1px solid #2A303C;
    background-color: #252A36;
    border-top-right-radius: 3px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px;
    border-left: 1px solid #323846;
    background-color: #252A36;
    border-bottom-right-radius: 3px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background-color: #323948;
}
QPushButton {
    background-color: #323846;
    color: #E5E9F0;
    border: 1px solid #454D5E;
    border-radius: 4px;
    padding: 4px 12px;
    min-height: 26px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #3D4556;
    border-color: #60A5FA;
}
QPushButton:pressed {
    background-color: #282D38;
}
QPushButton:disabled {
    background-color: #232730;
    color: #5C6575;
    border-color: #2F3542;
}
QPushButton#primaryButton, QPushButton[variant="primary"] {
    background-color: #2563EB;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
    font-weight: 700;
    min-height: 30px;
}
QPushButton#primaryButton:hover, QPushButton[variant="primary"]:hover {
    background-color: #1D4ED8;
}
QPushButton#primaryButton:disabled, QPushButton[variant="primary"]:disabled {
    background-color: #1E3256;
    border-color: #27406E;
    color: #7B93B8;
}
QPushButton[variant="success"] {
    background-color: #15803D;
    border: 1px solid #22C55E;
    color: #FFFFFF;
    font-weight: 700;
    min-height: 30px;
}
QPushButton[variant="success"]:hover {
    background-color: #166534;
}
QPushButton[variant="success"]:disabled {
    background-color: #193827;
    border-color: #224E36;
    color: #6E9E81;
}
QPushButton[variant="danger"] {
    background-color: #7F1D1D;
    border: 1px solid #DC2626;
    color: #FEE2E2;
    font-weight: 600;
}
QPushButton[variant="danger"]:hover {
    background-color: #991B1B;
}
QPushButton[variant="danger"]:disabled {
    background-color: #232730;
    border-color: #2F3542;
    color: #5C6575;
}
QPushButton[variant="warning"] {
    background-color: #92400E;
    border: 1px solid #F59E0B;
    color: #FEF3C7;
    font-weight: 700;
}
QPushButton[variant="warning"]:hover {
    background-color: #B45309;
}
QListWidget, QTableWidget, QTreeWidget {
    background-color: #171A20;
    alternate-background-color: #1C2028;
    color: #E5E9F0;
    border: 1px solid #353B48;
    border-radius: 4px;
    gridline-color: #2A303C;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}
QTableWidget::item, QListWidget::item {
    padding: 3px 6px;
}
QHeaderView::section {
    background-color: #272B34;
    color: #CBD5E1;
    border: none;
    border-right: 1px solid #353B48;
    border-bottom: 1px solid #353B48;
    padding: 5px 8px;
    font-weight: 600;
    font-size: 11px;
}
QProgressBar {
    background-color: #171A20;
    border: 1px solid #353B48;
    border-radius: 4px;
    text-align: center;
    color: #F8FAFC;
    font-weight: 600;
    min-height: 18px;
    max-height: 18px;
}
QProgressBar::chunk {
    background-color: #2563EB;
    border-radius: 3px;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #171A20;
    border: 1px solid #353B48;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #E2E8F0;
    border: 1px solid #3B82F6;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover {
    background: #FFFFFF;
}
QCheckBox {
    spacing: 7px;
    color: #E5E9F0;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid #64748B;
    background-color: #171A20;
}
QCheckBox::indicator:hover {
    border-color: #93C5FD;
}
QCheckBox::indicator:checked {
    background-color: #2563EB;
    border: 2px solid #93C5FD;
}
QCheckBox::indicator:disabled {
    background-color: #1E222A;
    border-color: #353B48;
}
QWidget#SonaFeedbackBar {
    background-color: #1A1D24;
    border: 1px solid #2E3440;
    border-radius: 4px;
}
QWidget#SonaFeedbackBar QPushButton {
    min-height: 22px;
    padding: 2px 8px;
    font-size: 11px;
}
QWidget#SonaFeedbackBar QLabel, QWidget#SonaFeedbackBar QCheckBox {
    font-size: 11px;
    color: #94A3B8;
}
"""


class GenerationCancelled(RuntimeError):
    pass


def _describe_error(exc):
    """Readable error text that is never empty (some Maya errors carry no message)."""
    message = str(exc).strip()
    name = type(exc).__name__
    return "%s: %s" % (name, message) if message else name


def _label(text, object_name=None):
    widget = QtWidgets.QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(QtCore.Qt.PlainText)
    if object_name:
        widget.setObjectName(object_name)
    return widget


def _card(title=None, object_name="card"):
    frame = QtWidgets.QFrame()
    frame.setObjectName(object_name)
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(12, 9, 12, 9)
    layout.setSpacing(6)
    header = None
    if title is not None:
        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title_label = QtWidgets.QLabel(title)
        title_label.setObjectName("sectionTitle")
        header.addWidget(title_label)
        header.addStretch(1)
        layout.addLayout(header)
    return frame, layout, header


def _fold(title, child):
    group = QtWidgets.QGroupBox(title)
    group.setObjectName("foldBox")
    group.setCheckable(True)
    group.setChecked(False)
    layout = QtWidgets.QVBoxLayout(group)
    layout.setContentsMargins(8, 6, 8, 6)
    layout.setSpacing(6)
    layout.addWidget(child)
    child.setVisible(False)
    group.setMaximumHeight(28)

    def _on_toggled(checked):
        child.setVisible(checked)
        group.setMaximumHeight(16777215 if checked else 28)

    group.toggled.connect(_on_toggled)
    return group


def _take_section(page, title):
    return next(g for g in page.findChildren(QtWidgets.QGroupBox) if g.title() == title)


def _set_tab_by_text(window, text):
    for index in range(window.tabs.count()):
        if window.tabs.tabText(index) == text:
            window.tabs.setCurrentIndex(index)
            return


def _short_name(dag_path):
    text = str(dag_path or "")
    return text.rsplit("|", 1)[-1] or text


def _format_int(value):
    try:
        return "{:,}".format(int(round(float(value))))
    except (TypeError, ValueError):
        return str(value)


def _format_score(value):
    try:
        return "{:.1f}".format(float(value))
    except (TypeError, ValueError):
        return "—"


def _score_color(value):
    try:
        score = float(value)
    except (TypeError, ValueError):
        return QtGui.QColor("#94A3B8")
    if score >= 80.0:
        return QtGui.QColor("#6EE7B7")
    if score >= 60.0:
        return QtGui.QColor("#FCD34D")
    return QtGui.QColor("#FCA5A5")


def _clean_message(text):
    value = str(text or "").strip()
    for prefix in ("STEP 1: ", "STEP 2: ", "STEP 3: "):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return value


def _find_icon_path(filename):
    here = Path(__file__).resolve()
    for base in (here.parent / "icon", here.parents[1] / "icon"):
        candidate = base / filename
        if candidate.is_file():
            return candidate.as_posix()
    return ""


def _build_stylesheet():
    extra = []
    down = _find_icon_path("ui_arrow_down.svg")
    up = _find_icon_path("ui_arrow_up.svg")
    check = _find_icon_path("ui_check.svg")
    if down:
        extra.append(
            'QComboBox::down-arrow { image: url("%s"); width: 10px; height: 6px; }' % down
        )
        extra.append(
            'QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("%s"); width: 8px; height: 5px; }' % down
        )
    if up:
        extra.append(
            'QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("%s"); width: 8px; height: 5px; }' % up
        )
    if check:
        extra.append(
            'QCheckBox::indicator:checked, QGroupBox::indicator:checked { image: url("%s"); border: 1px solid #3B82F6; }' % check
        )
    return PRO_DARK_QSS + ("\n" + "\n".join(extra) if extra else "")


def _repolish(widget):
    style = widget.style()
    if style:
        style.unpolish(widget)
        style.polish(widget)


def install(qt_ui):
    cls = qt_ui.AILODWindow
    if getattr(cls, "_three_step_installed", False):
        return
    qt_ui.TOOL_VERSION = VERSION
    original_build = cls._build_ui
    original_connect = cls._connect_signals
    original_map = cls.generate_semantic_map
    original_override = cls.apply_semantic_override
    original_busy = cls._set_busy
    original_style = cls._apply_style
    original_toggle = cls._toggle_ai_controls
    original_close = cls.closeEvent
    original_research = cls.run_phase3_experiment
    original_diagnostics = cls.run_diagnostics
    original_models = cls.refresh_models

    def build_ui(self):
        original_build(self)
        self.workflow_state = workflow_state.WorkflowState()
        self._workflow_targets = []
        self._workflow_observations = []
        self._workflow_maps = {}
        self._workflow_busy = False
        self._workflow_cancelled = False
        self._workflow_generation_active = False
        self._workflow_error = ""
        self._workflow_syncing = False
        self._workflow_rows = []
        self._workflow_jobs = []
        self._workflow_lod_sliders = {}
        self._workflow_reduction_labels = {}

        # Map presets & reducer items to artist-friendly Japanese labels while keeping keys intact.
        for index in range(self.semantic_preset_combo.count()):
            raw_label = self.semantic_preset_combo.itemText(index)
            key = self._preset_labels.get(raw_label)
            if key and key in PRESET_DISPLAY_LABELS:
                jp_label = PRESET_DISPLAY_LABELS[key]
                self.semantic_preset_combo.setItemText(index, jp_label)
                self._preset_labels[jp_label] = key

        for index in range(self.reducer_combo.count()):
            mode_key = str(self.reducer_combo.itemData(index) or "")
            if mode_key in REDUCER_DISPLAY_LABELS:
                self.reducer_combo.setItemText(index, REDUCER_DISPLAY_LABELS[mode_key])

        root = self.layout()
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(8)
        root.removeWidget(self.tabs)

        # Replace legacy header label with a clean Maya-style header bar.
        legacy_header = root.itemAt(0).widget()
        if legacy_header is not None:
            root.removeWidget(legacy_header)
            legacy_header.hide()
            legacy_header.setParent(None)

        header_bar = QtWidgets.QFrame()
        header_bar.setObjectName("headerBar")
        header_layout = QtWidgets.QHBoxLayout(header_bar)
        header_layout.setContentsMargins(12, 8, 12, 8)
        header_layout.setSpacing(10)
        title_col = QtWidgets.QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        title_lbl = QtWidgets.QLabel("LOD Generator")
        title_lbl.setObjectName("appTitle")
        subtitle_lbl = QtWidgets.QLabel("元メッシュを保持したまま、LOD1〜LOD3を作成・確認します")
        subtitle_lbl.setObjectName("appSubtitle")
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)
        header_layout.addLayout(title_col, 1)
        self.workflow_mode_badge = QtWidgets.QLabel("モード: 標準（AIなし）")
        self.workflow_mode_badge.setObjectName("modeBadge")
        header_layout.addWidget(self.workflow_mode_badge)
        self.workflow_target_badge = QtWidgets.QLabel("対象未選択")
        self.workflow_target_badge.setObjectName("targetBadge")
        header_layout.addWidget(self.workflow_target_badge)
        root.insertWidget(0, header_bar)

        self.workflow_steps = QtWidgets.QTabWidget()
        self.workflow_steps.setDocumentMode(False)
        pages, layouts = [], []
        for name in STEP_NAMES:
            page, layout = qt_ui._scroll_page()
            layout.setContentsMargins(10, 10, 10, 8)
            layout.setSpacing(8)
            pages.append(page)
            layouts.append(layout)
            self.workflow_steps.addTab(page, name)
        root.insertWidget(1, self.workflow_steps, 1)

        # ------------------------------------------------------------------
        # STEP 1: 準備
        # ------------------------------------------------------------------
        mode_card, mode_layout, _ = _card("実行モード選択")
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setSpacing(8)
        self.workflow_mode_group = QtWidgets.QButtonGroup(self)
        self.workflow_mode_group.setExclusive(True)

        self.workflow_mode_standard_button = QtWidgets.QPushButton(
            "標準モード（AIなし / ローカル高速）"
        )
        self.workflow_mode_standard_button.setObjectName("modeChoiceButton")
        self.workflow_mode_standard_button.setCheckable(True)
        self.workflow_mode_standard_button.setToolTip(
            "DeepSeekやLM Studioを使わず、用途プリセット・幾何特徴・3面図ピンで重要度を計算します。"
        )

        self.workflow_mode_ai_button = QtWidgets.QPushButton(
            "AI要求理解モード（LLM / VLMアシスト）"
        )
        self.workflow_mode_ai_button.setObjectName("modeChoiceButton")
        self.workflow_mode_ai_button.setCheckable(True)
        self.workflow_mode_ai_button.setToolTip(
            "制作意図のテキストをAI（DeepSeek / LM Studio）が解釈し、部位ごとの重要度・保護方針へ反映します。"
        )

        self.workflow_mode_group.addButton(self.workflow_mode_standard_button, 0)
        self.workflow_mode_group.addButton(self.workflow_mode_ai_button, 1)
        mode_row.addWidget(self.workflow_mode_standard_button, 1)
        mode_row.addWidget(self.workflow_mode_ai_button, 1)
        mode_layout.addLayout(mode_row)

        self.workflow_mode_description = _label(
            "標準モード: AIサーバーなしで動作します。プリセットと幾何特徴（必要なら3面図ピン）で重要度マップを作成します。",
            "mutedLabel",
        )
        mode_layout.addWidget(self.workflow_mode_description)
        layouts[0].addWidget(mode_card)

        self.workflow_ai_card, ai_card_layout, _ = _card("AI接続設定（共通UI / 4桁パスコード対応）", "subCard")
        self._workflow_ai_syncing = False
        unified_widget_cls, unified_config_cls = _load_unified_ai_classes()
        self._unified_config_cls = unified_config_cls
        if unified_widget_cls is not None:
            self.workflow_ai_connection = unified_widget_cls(parent=self)
            ai_card_layout.addWidget(self.workflow_ai_connection)
        else:
            self.workflow_ai_connection = None
            ai_card_layout.addWidget(self.provider_box)
            ai_model_row = QtWidgets.QHBoxLayout()
            ai_model_row.setSpacing(8)
            ai_model_row.addWidget(QtWidgets.QLabel("使用モデル"))
            ai_model_row.addWidget(self.planner_combo, 1)
            ai_model_row.addWidget(self.refresh_models_button)
            ai_card_layout.addLayout(ai_model_row)
            ai_card_layout.addWidget(self.connection_status)
        ai_card_layout.addWidget(
            _label(
                "詳細診断やVLM設定は、下部の「詳細設定・ログ」→「AI設定」タブから行えます。",
                "mutedLabel",
            )
        )
        self.workflow_ai_card.setVisible(False)
        layouts[0].addWidget(self.workflow_ai_card)

        target_card, target_layout, target_header = _card("対象メッシュ")
        self.refresh_selection_button.setText("Maya選択を取得")
        self.refresh_selection_button.setProperty("variant", "primary")
        self.select_listed_button.setText("Mayaで選択")
        self.analyze_button.setText("再解析")
        target_header.addWidget(self.refresh_selection_button)
        target_header.addWidget(self.select_listed_button)
        target_header.addWidget(self.analyze_button)

        self.mesh_list.setMinimumHeight(82)
        self.mesh_list.setMaximumHeight(128)
        self.mesh_list.setAlternatingRowColors(True)
        target_layout.addWidget(self.mesh_list)

        self.workflow_preparation = _label("Mayaでポリゴンメッシュを選択し、「Maya選択を取得」を押してください。", "summaryBox")
        target_layout.addWidget(self.workflow_preparation)

        self.workflow_prep_alert = _label("", "alertBanner")
        self.workflow_prep_alert.setVisible(False)
        target_layout.addWidget(self.workflow_prep_alert)
        layouts[0].addWidget(target_card)

        intent_card, intent_layout, intent_header = _card("用途と残したい部位")
        self.workflow_intent_title = intent_header.itemAt(0).widget()
        intent_form = QtWidgets.QFormLayout()
        intent_form.setContentsMargins(0, 0, 0, 0)
        intent_form.setHorizontalSpacing(12)
        intent_form.setVerticalSpacing(8)
        self.semantic_prompt_edit.setMinimumHeight(64)
        self.semantic_prompt_edit.setMaximumHeight(88)
        self.semantic_prompt_edit.setPlaceholderText("残したい部位や用途のメモ（プリセット選択で自動入力）")
        intent_form.addRow("用途プリセット", self.semantic_preset_combo)
        intent_form.addRow("重視するポイント", self.semantic_prompt_edit)
        intent_layout.addLayout(intent_form)
        self.workflow_intent_hint = _label(
            "通常は用途プリセットを選ぶだけでOKです。細かい部位指定はSTEP 2で調整できます。",
            "mutedLabel",
        )
        intent_layout.addWidget(self.workflow_intent_hint)
        layouts[0].addWidget(intent_card)
        layouts[0].addStretch(1)

        # ------------------------------------------------------------------
        # STEP 2: LOD設計
        # ------------------------------------------------------------------
        lod_card, lod_layout, lod_header = _card("削減設定（LOD1〜LOD3）")
        self.workflow_recommend_button = QtWidgets.QPushButton("おすすめ設定に戻す")
        self.workflow_recommend_button.setToolTip("LOD1 50% / LOD2 25% / LOD3 10%・部位優先QEM・全保護ONに戻します")
        lod_header.addWidget(self.workflow_recommend_button)

        method_row = QtWidgets.QHBoxLayout()
        method_row.setSpacing(10)
        method_lbl = QtWidgets.QLabel("削減方式")
        method_lbl.setMinimumWidth(68)
        method_row.addWidget(method_lbl)
        method_row.addWidget(self.reducer_combo, 1)
        lod_layout.addLayout(method_row)

        lod_grid = QtWidgets.QGridLayout()
        lod_grid.setContentsMargins(0, 4, 0, 2)
        lod_grid.setHorizontalSpacing(10)
        lod_grid.setVerticalSpacing(8)
        for col, text in enumerate(("レベル", "残存率", "スライダー調整", "目安ポリゴン数", "削減率")):
            hdr_lbl = QtWidgets.QLabel(text)
            hdr_lbl.setObjectName("mutedLabel")
            lod_grid.addWidget(hdr_lbl, 0, col)
        lod_grid.setColumnStretch(2, 1)

        self.workflow_triangle_spins = {}
        for row_idx, (level, spin) in enumerate(self.lod_spins.items(), start=1):
            badge = QtWidgets.QLabel("LOD%d" % level)
            badge.setObjectName("lodBadge")
            badge.setAlignment(QtCore.Qt.AlignCenter)

            spin.setSuffix(" %")
            spin.setMinimumWidth(86)
            spin.setMaximumWidth(96)

            slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            slider.setRange(10, 990)
            slider.setValue(int(round(spin.value() * 10)))
            self._workflow_lod_sliders[level] = slider

            count = QtWidgets.QSpinBox()
            count.setRange(1, 2147483647)
            count.setSuffix(" Tri")
            count.setMinimumWidth(112)
            count.setMaximumWidth(130)
            self.workflow_triangle_spins[level] = count

            red_lbl = QtWidgets.QLabel("-%.0f%%" % (100.0 - spin.value()))
            red_lbl.setObjectName("reductionLabel")
            red_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self._workflow_reduction_labels[level] = red_lbl

            lod_grid.addWidget(badge, row_idx, 0)
            lod_grid.addWidget(spin, row_idx, 1)
            lod_grid.addWidget(slider, row_idx, 2)
            lod_grid.addWidget(count, row_idx, 3)
            lod_grid.addWidget(red_lbl, row_idx, 4)

        lod_layout.addLayout(lod_grid)
        self.workflow_multi_mesh_hint = _label(
            "※ 複数メッシュを選択中は合計目安を表示します（各メッシュに同じ残存率を適用）",
            "mutedLabel",
        )
        self.workflow_multi_mesh_hint.setVisible(False)
        lod_layout.addWidget(self.workflow_multi_mesh_hint)
        layouts[1].addWidget(lod_card)

        map_card, map_layout, map_header = _card("部位の重要度マップ")
        self.workflow_map_source = QtWidgets.QComboBox()
        self.workflow_map_source.setMinimumWidth(180)
        map_header.addWidget(QtWidgets.QLabel("対象:"))
        map_header.addWidget(self.workflow_map_source)

        map_grid = QtWidgets.QGridLayout()
        map_grid.setSpacing(8)
        self.workflow_landmark_button = QtWidgets.QPushButton(
            "3面図で部位を指定（Mixamo風）＆ マップ修正"
        )
        self.workflow_landmark_button.setProperty("variant", "success")
        self.workflow_map_button = self.generate_semantic_button
        self.workflow_map_button.setObjectName("")
        self.workflow_map_button.setText("重要度を計算")
        self.workflow_preview_button = self.visualize_semantic_button
        self.workflow_preview_button.setText("色分けプレビュー")
        self.workflow_parts_button = QtWidgets.QPushButton("部位マップ一覧（自動分割 + AI意味付け）")
        map_grid.addWidget(self.workflow_landmark_button, 0, 0)
        map_grid.addWidget(self.workflow_map_button, 0, 1)
        map_grid.addWidget(self.workflow_preview_button, 1, 0)
        map_grid.addWidget(self.workflow_parts_button, 1, 1)
        map_layout.addLayout(map_grid)

        self.workflow_map_summary = _label("未計算（次へ進むと自動で計算されます）", "mutedLabel")
        map_layout.addWidget(self.workflow_map_summary)
        layouts[1].addWidget(map_card)

        # Collapsible fine-tuning section (preserve flags, channel weights, manual face override)
        self.workflow_region_button = QtWidgets.QPushButton("Regionを確認・修正（Experimental）")
        advanced = QtWidgets.QWidget()
        advanced_layout = QtWidgets.QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(2, 4, 2, 2)
        advanced_layout.setSpacing(8)
        advanced_layout.addWidget(self.workflow_region_button)

        preserve_group = _take_section(self.tabs.widget(2), "Preserve")
        preserve_group.setTitle("形状・境界の保護")
        advanced_layout.addWidget(preserve_group)

        weights_card, weights_layout, _ = _card("重要度の重みバランス・候補幅", "subCard")
        weights_grid = QtWidgets.QGridLayout()
        weights_grid.setHorizontalSpacing(12)
        weights_grid.setVerticalSpacing(6)
        for idx, (channel, spin) in enumerate(self.semantic_weight_spins.items()):
            lbl = QtWidgets.QLabel(CHANNEL_DISPLAY_LABELS.get(channel, channel))
            weights_grid.addWidget(lbl, idx // 2, (idx % 2) * 2)
            weights_grid.addWidget(spin, idx // 2, (idx % 2) * 2 + 1)
        spread_row_idx = (len(self.semantic_weight_spins) + 1) // 2
        weights_grid.addWidget(QtWidgets.QLabel("重要度の影響強度"), spread_row_idx - 1, 2)
        weights_grid.addWidget(self.importance_strength_spin, spread_row_idx - 1, 3)
        weights_grid.addWidget(QtWidgets.QLabel("候補の探索幅"), spread_row_idx, 0)
        weights_grid.addWidget(self.spread_spin, spread_row_idx, 1)
        weights_grid.addWidget(self.capture_compare_previews_check, spread_row_idx, 2, 1, 2)
        weights_layout.addLayout(weights_grid)
        self.phase2_hint.setObjectName("mutedLabel")
        weights_layout.addWidget(self.phase2_hint)
        advanced_layout.addWidget(weights_card)
        self.phase2_box.setVisible(False)
        _take_section(self.tabs.widget(2), "LOD残存率").setVisible(False)

        manual_group = _take_section(self.tabs.widget(1), "表示・手動補正")
        manual_group.setTitle("選択Faceへの直接ペイント")
        advanced_layout.addWidget(manual_group)
        layouts[1].addWidget(_fold("詳細オプション（保護ルール・重み・Face手動補正）", advanced))

        # Step 2 footer confirmation card
        confirm_card, confirm_layout, _ = _card(None, "card")
        confirm_row = QtWidgets.QHBoxLayout()
        confirm_row.setSpacing(12)
        self.workflow_plan_summary = _label("準備を完了してください。", "summaryBox")
        confirm_row.addWidget(self.workflow_plan_summary, 1)
        self.workflow_approve_button = QtWidgets.QPushButton("この設定で次へ →")
        self.workflow_approve_button.setObjectName("primaryButton")
        self.workflow_approve_button.setMinimumWidth(168)
        self.workflow_approve_button.setMinimumHeight(44)
        confirm_row.addWidget(self.workflow_approve_button, 0, QtCore.Qt.AlignVCenter)
        confirm_layout.addLayout(confirm_row)
        layouts[1].addWidget(confirm_card)
        layouts[1].addStretch(1)

        # ------------------------------------------------------------------
        # STEP 3: 生成・確認
        # ------------------------------------------------------------------
        self.workflow_preflight = QtWidgets.QWidget()
        preflight_layout = QtWidgets.QVBoxLayout(self.workflow_preflight)
        preflight_layout.setContentsMargins(0, 0, 0, 0)
        preflight_layout.setSpacing(10)

        summary_card, summary_layout, _ = _card("生成する内容の確認")
        self.workflow_final_summary = _label("STEP 2 で設定を確定してください。", "summaryBox")
        summary_layout.addWidget(self.workflow_final_summary)
        preflight_layout.addWidget(summary_card)

        opt_card, opt_layout, _ = _card("生成オプション")
        self.workflow_capture_check = QtWidgets.QCheckBox("4視点の比較プレビュー画像を撮る")
        self.workflow_capture_check.setChecked(True)
        self.use_vlm_check.setText("外部画像チェックを実行（オプション・VLM）")
        opt_layout.addWidget(self.workflow_capture_check)
        opt_layout.addWidget(self.use_vlm_check)
        self.workflow_vlm_summary = _label("通常はオフのままで形状・UV・法線の数値チェックを行います。", "mutedLabel")
        opt_layout.addWidget(self.workflow_vlm_summary)
        preflight_layout.addWidget(opt_card)

        run_row = QtWidgets.QHBoxLayout()
        run_row.setSpacing(8)
        self.workflow_reapprove_button = QtWidgets.QPushButton("変更を確定する")
        self.workflow_reapprove_button.setProperty("variant", "warning")
        self.workflow_reapprove_button.setMinimumHeight(40)
        self.workflow_generate_button = QtWidgets.QPushButton("LOD1〜LOD3 を生成")
        self.workflow_generate_button.setObjectName("primaryButton")
        self.workflow_generate_button.setProperty("variant", "success")
        self.workflow_generate_button.setMinimumHeight(40)
        run_row.addWidget(self.workflow_reapprove_button)
        run_row.addWidget(self.workflow_generate_button, 1)
        preflight_layout.addLayout(run_row)
        layouts[2].addWidget(self.workflow_preflight)

        # Progress bar card
        progress_card, progress_layout, _ = _card(None, "subCard")
        progress_layout.setContentsMargins(10, 8, 10, 8)
        progress_layout.setSpacing(4)
        self.workflow_progress = QtWidgets.QProgressBar()
        self.workflow_progress.setRange(0, 100)
        self.workflow_progress.setValue(0)
        self.workflow_progress_text = _label("生成ボタンを押すとLOD作成を開始します。", "mutedLabel")
        progress_layout.addWidget(self.workflow_progress)
        progress_layout.addWidget(self.workflow_progress_text)
        layouts[2].addWidget(progress_card)

        # Results view
        self.workflow_results = QtWidgets.QWidget()
        results_layout = QtWidgets.QVBoxLayout(self.workflow_results)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.setSpacing(8)
        self.workflow_results.setVisible(False)

        res_top = QtWidgets.QHBoxLayout()
        self.workflow_edit_button = QtWidgets.QPushButton("← 生成前の設定に戻る")
        self.workflow_result_badge = QtWidgets.QLabel("結果なし")
        self.workflow_result_badge.setObjectName("targetBadge")
        res_top.addWidget(self.workflow_edit_button)
        res_top.addStretch(1)
        res_top.addWidget(self.workflow_result_badge)
        results_layout.addLayout(res_top)

        self.workflow_table = QtWidgets.QTableWidget(0, 10)
        self.workflow_table.setHorizontalHeaderLabels([
            "メッシュ", "LOD", "方式", "ポリゴン数", "目標差",
            "基本スコア", "品質スコア", "画像検証", "状態", "採用",
        ])
        self.workflow_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.workflow_table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.workflow_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.workflow_table.setAlternatingRowColors(True)
        self.workflow_table.verticalHeader().setVisible(False)
        self.workflow_table.verticalHeader().setDefaultSectionSize(25)
        self.workflow_table.setMinimumHeight(112)
        header = self.workflow_table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(8, QtWidgets.QHeaderView.Stretch)
        results_layout.addWidget(self.workflow_table)

        # Preview card (shown only when preview images exist)
        self.workflow_preview_card, preview_card_layout, preview_header = _card("プレビュー比較", "subCard")
        self.workflow_view_combo = QtWidgets.QComboBox()
        self.workflow_view_combo.addItems(["current", "front", "side", "top"])
        preview_header.addWidget(QtWidgets.QLabel("視点:"))
        preview_header.addWidget(self.workflow_view_combo)
        preview_row = QtWidgets.QHBoxLayout()
        preview_row.setSpacing(10)
        self.workflow_source_image = _label("元メッシュ（プレビュー未取得）", "previewFrame")
        self.workflow_candidate_image = _label("生成LOD（プレビュー未取得）", "previewFrame")
        for label in (self.workflow_source_image, self.workflow_candidate_image):
            label.setMinimumSize(240, 150)
            label.setAlignment(QtCore.Qt.AlignCenter)
            preview_row.addWidget(label, 1)
        preview_card_layout.addLayout(preview_row)
        self.workflow_preview_card.setVisible(False)
        results_layout.addWidget(self.workflow_preview_card)

        # Main action buttons
        actions_card, actions_layout, _ = _card("採用・書き出し・個別再生成")
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(8)
        self.workflow_compare_button = QtWidgets.QPushButton("元モデルと選択")
        self.workflow_adopt_button = QtWidgets.QPushButton("選択したLODを採用")
        self.workflow_adopt_button.setProperty("variant", "success")
        self.workflow_save_button = QtWidgets.QPushButton("採用LODを書き出し (.ma)")
        self.workflow_save_button.setProperty("variant", "primary")
        actions.addWidget(self.workflow_compare_button)
        actions.addWidget(self.workflow_adopt_button, 1)
        actions.addWidget(self.workflow_save_button, 1)
        actions_layout.addLayout(actions)

        regen = QtWidgets.QHBoxLayout()
        regen.setSpacing(12)
        regen.addWidget(_label("個別再生成:", "mutedLabel"))
        self.workflow_regen_checks = {}
        for level in (1, 2, 3):
            check = QtWidgets.QCheckBox("LOD%d" % level)
            self.workflow_regen_checks[level] = check
            regen.addWidget(check)
        regen.addStretch(1)
        self.workflow_regen_button = QtWidgets.QPushButton("チェック分だけ再生成")
        regen.addWidget(self.workflow_regen_button)
        actions_layout.addLayout(regen)
        results_layout.addWidget(actions_card)

        self.workflow_result_details = QtWidgets.QPlainTextEdit()
        self.workflow_result_details.setReadOnly(True)
        self.workflow_result_details.setMaximumHeight(140)
        results_layout.addWidget(_fold("詳細な品質データを見る", self.workflow_result_details))
        layouts[2].addWidget(self.workflow_results)

        layouts[2].addWidget(_label(
            "※ 元メッシュは変更しません。Skin / BlendShape はLODへ自動転送されません。",
            "mutedLabel",
        ))
        layouts[2].addStretch(1)

        # Bottom navigation bar
        nav = QtWidgets.QWidget()
        nav_layout = QtWidgets.QHBoxLayout(nav)
        nav_layout.setContentsMargins(0, 2, 0, 0)
        nav_layout.setSpacing(8)
        self.workflow_back_button = QtWidgets.QPushButton("← 戻る")
        self.workflow_next_button = QtWidgets.QPushButton("次へ →")
        self.workflow_next_button.setProperty("variant", "primary")
        self.workflow_cancel_button = QtWidgets.QPushButton("生成をキャンセル")
        self.workflow_cancel_button.setProperty("variant", "danger")
        self.workflow_cancel_button.setEnabled(False)
        self.workflow_cancel_button.setVisible(False)
        nav_layout.addWidget(self.workflow_back_button)
        nav_layout.addStretch(1)
        nav_layout.addWidget(self.workflow_cancel_button)
        nav_layout.addWidget(self.workflow_next_button)
        root.insertWidget(2, nav)

        self.workflow_advanced = _fold("詳細設定・ログ（Advanced / Research）", self.tabs)
        root.insertWidget(3, self.workflow_advanced)

        self.setWindowTitle("LOD Generator v" + VERSION)
        self.version_label.setText("v" + VERSION)
        self.footer_status.setObjectName("mutedLabel")
        self.version_label.setObjectName("mutedLabel")
        self.resize(980, 780)
        self.setMinimumSize(820, 640)

    def settings(self):
        values = self._generation_settings()
        values = {
            k: v
            for k, v in values.items()
            if not k.startswith("phase3_") and k != "semantic_reports"
        }
        values["workflow_capture_previews"] = self.workflow_capture_check.isChecked()
        return values

    def connect_signals(self):
        original_connect(self)
        self.workflow_back_button.clicked.connect(
            lambda: self.workflow_steps.setCurrentIndex(max(0, self.workflow_steps.currentIndex() - 1))
        )
        self.workflow_next_button.clicked.connect(
            lambda: self.workflow_steps.setCurrentIndex(min(2, self.workflow_steps.currentIndex() + 1))
        )
        self.workflow_mode_standard_button.clicked.connect(
            lambda: self._workflow_set_mode("rule_based")
        )
        self.workflow_mode_ai_button.clicked.connect(
            lambda: self._workflow_set_mode("ai_assisted")
        )
        if self.workflow_ai_connection is not None:
            self.workflow_ai_connection.config_changed.connect(self._workflow_apply_unified_ai)
        self.workflow_recommend_button.clicked.connect(self._workflow_recommend)
        self.workflow_cancel_button.clicked.connect(lambda: setattr(self, "_workflow_cancelled", True))
        from . import region_editor
        self.workflow_region_button.clicked.connect(lambda: region_editor.edit(self))
        from . import landmark_map_editor
        self.workflow_landmark_button.clicked.connect(lambda: landmark_map_editor.open_editor(self))
        from . import part_panel
        self.workflow_parts_button.clicked.connect(lambda: part_panel.open_panel(self))
        # These reused buttons are already wired by original_connect.
        self.workflow_approve_button.clicked.connect(self._workflow_approve)
        self.workflow_reapprove_button.clicked.connect(self._workflow_approve)
        self.workflow_generate_button.clicked.connect(self.generate_lods)
        self.workflow_regen_button.clicked.connect(self._workflow_regenerate)
        self.workflow_adopt_button.clicked.connect(self._workflow_adopt)
        self.workflow_save_button.clicked.connect(self._workflow_save)
        self.workflow_compare_button.clicked.connect(self._workflow_compare)
        self.workflow_edit_button.clicked.connect(
            lambda: (self.workflow_preflight.setVisible(True), self.workflow_results.setVisible(False))
        )
        self.workflow_table.itemSelectionChanged.connect(self._workflow_show_result)
        self.workflow_view_combo.currentTextChanged.connect(self._workflow_show_result)
        self.workflow_steps.currentChanged.connect(self._workflow_step_changed)
        self.semantic_prompt_edit.textChanged.connect(self._workflow_sync)
        for spin in (
            list(self.lod_spins.values())
            + list(self.semantic_weight_spins.values())
            + [self.importance_strength_spin]
            + [self.spread_spin, self.port_spin, self.retry_spin]
        ):
            spin.valueChanged.connect(self._workflow_sync)
        for check in (
            list(self.preserve_checks.values())
            + [self.use_vlm_check, self.remote_check, self.workflow_capture_check]
        ):
            check.toggled.connect(self._workflow_sync)
        for combo in (
            self.reducer_combo,
            self.mode_combo,
            self.semantic_preset_combo,
            self.provider_combo,
            self.protocol_combo,
            self.planner_combo,
            self.vision_combo,
        ):
            combo.currentTextChanged.connect(self._workflow_sync)
        for edit in (self.host_edit, self.path_edit, self.api_key_edit):
            edit.textChanged.connect(self._workflow_sync)
            edit.textChanged.connect(self._workflow_connection_changed)
        for combo in (self.protocol_combo, self.provider_combo, self.planner_combo, self.vision_combo):
            combo.currentTextChanged.connect(self._workflow_connection_changed)
        self.port_spin.valueChanged.connect(self._workflow_connection_changed)
        for level, spin in self.workflow_triangle_spins.items():
            spin.valueChanged.connect(lambda value, level=level: self._workflow_count_changed(level, value))
        for level, slider in self._workflow_lod_sliders.items():
            slider.valueChanged.connect(lambda value, level=level: self._workflow_slider_changed(level, value))
        self._workflow_sync()

    def refresh_selection(self):
        if self._workflow_busy:
            return
        self._workflow_targets = qt_ui.scene_analyzer.resolve_mesh_transforms()
        self.mesh_list.clear()
        for source in self._workflow_targets:
            item = QtWidgets.QListWidgetItem(_short_name(source))
            item.setData(QtCore.Qt.UserRole, source)
            item.setToolTip(source)
            self.mesh_list.addItem(item)
        self.workflow_map_source.clear()
        for source in self._workflow_targets:
            self.workflow_map_source.addItem(_short_name(source), source)
        try:
            self._workflow_watch_sources()
        except Exception as exc:
            # Change watching is optional; never let it block analysis.
            self.log("変更監視の登録に失敗: %s\n%s" % (_describe_error(exc), traceback.format_exc()))
        self.analyze_selection()

    def select_listed_meshes(self):
        items = self.mesh_list.selectedItems() or [
            self.mesh_list.item(index) for index in range(self.mesh_list.count())
        ]
        meshes = [
            item.data(QtCore.Qt.UserRole) or item.text()
            for item in items
            if item is not None
        ]
        existing = [m for m in meshes if qt_ui.cmds.objExists(m)]
        if existing:
            qt_ui.cmds.select(existing, replace=True)
            self.log("Maya選択を更新: " + ", ".join(existing))

    def selected_meshes(self):
        return list(self._workflow_targets)

    def current_semantic_report(self):
        selected = qt_ui.scene_analyzer.resolve_mesh_transforms()
        source = next((s for s in selected if s in self._workflow_targets), self.workflow_map_source.currentData())
        return self.semantic_reports.get(source)

    def analyze_selection(self):
        if self._workflow_busy:
            return
        try:
            self._workflow_observations = [source_observation.observe(s) for s in self._workflow_targets]
            self._workflow_error = ""
        except Exception as exc:
            self._workflow_observations = []
            # An empty message must never hide the failure.
            self._workflow_error = "メッシュ解析に失敗しました: " + _describe_error(exc)
            self.log("メッシュ解析失敗: %s\n%s" % (_describe_error(exc), traceback.format_exc()))
        self._workflow_sync()

    def generate_semantic_map(self):
        if self._workflow_busy:
            return
        self.analyze_selection()
        observations = deepcopy(self._workflow_observations)
        intent = self.semantic_prompt_edit.toPlainText().strip()
        preset = self._preset_labels.get(self.semantic_preset_combo.currentText(), "custom")
        for source in self._workflow_targets:
            self.semantic_reports.pop(source, None)
        original_map(self)
        for o in observations:
            source = o["source"]
            value = self.semantic_reports.get(source)
            if value:
                previous = self._workflow_maps.get(source) or {}
                old_report = previous.get("report") or {}
                old_layers = old_report.get("importance_layers") or {}
                new_layers = value.get("importance_layers")
                if previous.get("source_stamp") == o["stamp"] and old_layers.get("user") and new_layers:
                    from .semantic import workflow as semantic_workflow
                    new_layers["user"] = deepcopy(old_layers["user"])
                    value = semantic_workflow._refresh_from_layers(value, new_layers)
                    self.semantic_reports[source] = value
                self._workflow_maps[source] = {
                    "basis": workflow_state.map_basis(o["stamp"], intent, preset, self._generation_settings()),
                    "source_stamp": o["stamp"],
                    "report": deepcopy(value),
                }
        self._workflow_sync()

    def apply_semantic_override(self):
        if self._workflow_busy:
            return
        semantic = self._current_semantic_report()
        if semantic:
            record = self._workflow_maps.get(semantic["source"])
            if not record:
                return
            self.analyze_selection()
            o = next((o for o in self._workflow_observations if o["source"] == semantic["source"]), None)
            expected = (
                workflow_state.map_basis(o["stamp"], self.semantic_prompt_edit.toPlainText().strip(),
                                         self._preset_labels.get(self.semantic_preset_combo.currentText(), "custom"),
                                         self._generation_settings())
                if o
                else None
            )
            if record["basis"] != expected:
                self._workflow_error = "マップが古い状態です。重要度を再計算してから補正してください。"
                self._workflow_sync()
                return
        original_override(self)
        if semantic and semantic["source"] in self._workflow_maps:
            self._workflow_maps[semantic["source"]]["report"] = deepcopy(semantic)
        self._workflow_sync()

    def _update_tab_labels(self, statuses):
        for index, status in enumerate(statuses):
            suffix = STATUS.get(status, "")
            label = "%d. %s" % (index + 1, STEP_NAMES[index])
            if suffix:
                label = "%s (%s)" % (label, suffix)
            self.workflow_steps.setTabText(index, label)

    def sync(self, *_args):
        if self._workflow_syncing:
            return
        self._workflow_syncing = True
        try:
            values = self._workflow_settings()
            preset = self._preset_labels.get(self.semantic_preset_combo.currentText(), "custom")
            self.workflow_state.update(
                self._workflow_observations,
                self.semantic_prompt_edit.toPlainText(),
                preset,
                values,
                self._workflow_maps,
            )
            self._workflow_error = self._workflow_error or ""
            if self.last_report and self.last_report.get("approval") == self.workflow_state.approved:
                missing = [
                    l["selected_node"]
                    for m, l in self._workflow_rows
                    if not qt_ui.cmds.objExists(l["selected_node"])
                ]
                self.workflow_state.adopted.difference_update(missing)
                self.workflow_state.result_warnings = [
                    w for m, l in self._workflow_rows for w in l.get("quality_warnings", [])
                ]
                if missing:
                    self.workflow_state.result_warnings.append("生成LODが削除されています。再生成してください。")

            statuses = self.workflow_state.statuses()
            self._workflow_update_tab_labels(statuses)

            total = sum(o["stats"]["triangles"] for o in self._workflow_observations)
            mesh_count = len(self._workflow_observations)
            if mesh_count:
                self.workflow_target_badge.setText(
                    "対象: %d メッシュ / %s Tri" % (mesh_count, _format_int(total))
                )
            else:
                self.workflow_target_badge.setText("対象未選択")

            self.workflow_multi_mesh_hint.setVisible(mesh_count > 1)
            for level, spin in self.workflow_triangle_spins.items():
                ratio = self.lod_spins[level].value()
                blocker = QtCore.QSignalBlocker(spin)
                spin.setValue(max(1, round(total * ratio / 100.0)))
                del blocker
                slider = self._workflow_lod_sliders.get(level)
                if slider is not None:
                    s_blocker = QtCore.QSignalBlocker(slider)
                    slider.setValue(max(10, min(990, int(round(ratio * 10)))))
                    del s_blocker
                red_lbl = self._workflow_reduction_labels.get(level)
                if red_lbl is not None:
                    red_lbl.setText("-%.0f%%" % max(0.0, 100.0 - ratio))

            # STEP 1 summary & alert
            details = []
            for o in self._workflow_observations:
                stats = o["stats"]
                details.append(
                    "%s  —  %s Tri  /  UV %s  /  マテリアル %d"
                    % (
                        _short_name(o["source"]),
                        _format_int(stats["triangles"]),
                        _format_int(stats.get("uv_coordinates", 0)),
                        int(stats.get("material_count", 0)),
                    )
                )
            if details:
                self.workflow_preparation.setText("\n".join(details))
            else:
                self.workflow_preparation.setText(
                    "Mayaでポリゴンメッシュを選択し、「Maya選択を取得」を押してください。"
                )

            step1_blockers = [
                _clean_message(b)
                for b in self.workflow_state.blockers
                if b.startswith("STEP 1") or b.startswith("対象")
            ]
            step1_warnings = [_clean_message(w) for w in self.workflow_state.warnings]
            if self._workflow_error:
                step1_blockers.append(self._workflow_error)
            if step1_blockers:
                self.workflow_prep_alert.setProperty("severity", "error")
                self.workflow_prep_alert.setText("\n".join(step1_blockers))
                self.workflow_prep_alert.setVisible(True)
                _repolish(self.workflow_prep_alert)
            elif step1_warnings:
                self.workflow_prep_alert.setProperty("severity", "warning")
                self.workflow_prep_alert.setText("\n".join(step1_warnings))
                self.workflow_prep_alert.setVisible(True)
                _repolish(self.workflow_prep_alert)
            else:
                self.workflow_prep_alert.setVisible(False)

            # STEP 2 & STEP 3 plan summaries
            ai_enabled = self._mode() == "ai_assisted"
            provider = str(self.provider_combo.currentData() or "local")
            if ai_enabled:
                mode_summary = (
                    "モード: AI要求理解（DeepSeek API）"
                    if provider == "deepseek"
                    else "モード: AI要求理解（Local LM Studio）"
                )
            else:
                mode_summary = "モード: 標準（AIなし・ローカル処理）"
            lod_parts = [
                "LOD%d: %s Tri (%.0f%%)"
                % (level, _format_int(round(total * spin.value() / 100.0)), spin.value())
                for level, spin in self.lod_spins.items()
            ]
            preserved = [c.text() for c in self.preserve_checks.values() if c.isChecked()]
            plan = [
                mode_summary,
                " / ".join(lod_parts),
                "方式: %s  |  保護: %s"
                % (self.reducer_combo.currentText(), "・".join(preserved) if preserved else "なし"),
            ]
            if self.workflow_state.approved:
                plan.append("状態: 設定確定済み（生成できます）")
            else:
                step2_issues = [
                    _clean_message(b)
                    for b in self.workflow_state.blockers
                    if not b.startswith("STEP 1") and "重要度マップ" not in b
                ]
                if step2_issues:
                    plan.append("要確認: " + " / ".join(step2_issues))
                else:
                    plan.append("状態: 確認後「この設定で次へ →」で確定します")
            summary_text = "\n".join(plan)
            self.workflow_plan_summary.setText(summary_text)
            self.workflow_final_summary.setText(summary_text)

            # Importance map summary
            summaries = []
            for source in self._workflow_targets:
                record = self._workflow_maps.get(source, {})
                semantic = record.get("report", {})
                data = semantic.get("semantic_map", {})
                short = _short_name(source)
                if not semantic:
                    summaries.append("%s: 未計算（次へ進むと自動で計算されます）" % short)
                else:
                    channel_text = " / ".join(
                        "%s %.2f" % (CHANNEL_DISPLAY_LABELS.get(k, k), v.get("average", 0))
                        for k, v in data.get("channel_summaries", {}).items()
                    )
                    summaries.append("計算済み (%s): %s" % (short, channel_text) if channel_text else "計算済み: " + short)
                    unresolved = data.get("unresolved_region_ids", [])
                    if unresolved:
                        summaries.append("未割り当て部位: " + ", ".join(unresolved))
            self.workflow_map_summary.setText("\n".join(summaries) or "未計算（次へ進むと自動で計算されます）")

            # VLM option hint
            ai = values.get("ai", {})
            if ai.get("use_vlm"):
                calls = len(self._workflow_targets) * 3 * (3 if values.get("reducer_mode") == "compare_all" else 1)
                self.workflow_vlm_summary.setText(
                    "ON: %s (%s / 最大%d回) — 接続状態: %s"
                    % (ai.get("base_url", ""), ai.get("vision_model") or "自動選択", calls, self.connection_status.text())
                )
            else:
                self.workflow_vlm_summary.setText(
                    "OFF: ローカルのみで形状・UV・法線の数値チェックを行います。"
                )

            ready = bool(self.workflow_state.approved) and not self.workflow_state.blockers and not self._workflow_busy
            self.workflow_generate_button.setEnabled(ready)
            self.generate_lod_button.setEnabled(ready)
            self.workflow_regen_button.setEnabled(ready)
            current_result = bool(
                self.last_report and self.last_report.get("approval") == self.workflow_state.approved
            )
            self.workflow_adopt_button.setEnabled(ready and current_result)
            self.workflow_save_button.setEnabled(ready and bool(self.workflow_state.adopted))

            can_approve = (
                bool(self._workflow_observations)
                and bool(self.semantic_prompt_edit.toPlainText().strip())
                and not self._workflow_busy
            )
            self.workflow_approve_button.setEnabled(can_approve)
            self.workflow_reapprove_button.setEnabled(can_approve)
            self.workflow_reapprove_button.setVisible(not bool(self.workflow_state.approved))

            index = self.workflow_steps.currentIndex()
            self.workflow_back_button.setEnabled(index > 0 and not self._workflow_busy)
            self.workflow_next_button.setEnabled(
                index < 2
                and not self._workflow_busy
                and (not any(b.startswith("STEP 1") for b in self.workflow_state.blockers) if index == 0 else ready)
            )

            adopted_count = 0
            for row, (mesh, lod) in enumerate(self._workflow_rows):
                if not current_result:
                    adoption = "旧結果"
                    color = QtGui.QColor("#FCD34D")
                elif not qt_ui.cmds.objExists(lod["selected_node"]):
                    adoption = "削除済み"
                    color = QtGui.QColor("#FCA5A5")
                elif lod.get("human_adopted"):
                    adoption = "採用済み"
                    color = QtGui.QColor("#6EE7B7")
                    adopted_count += 1
                else:
                    adoption = "未採用"
                    color = QtGui.QColor("#94A3B8")
                item = QtWidgets.QTableWidgetItem(adoption)
                item.setForeground(color)
                item.setTextAlignment(QtCore.Qt.AlignCenter)
                self.workflow_table.setItem(row, 9, item)
            if self._workflow_rows:
                self.workflow_result_badge.setText(
                    "%d 件生成  /  採用 %d 件" % (len(self._workflow_rows), adopted_count)
                )
            self._toggle_ai_controls()
            self._workflow_update_mode_ui()
        except Exception as exc:
            self.log("画面更新エラー: %s\n%s" % (_describe_error(exc), traceback.format_exc()))
            # Keep STEP 1 truthful even when a later part of sync failed.
            try:
                self.workflow_prep_alert.setProperty("severity", "error")
                self.workflow_prep_alert.setText(
                    "設定の検証中にエラーが発生しました（詳細はログ）: " + _describe_error(exc)
                )
                self.workflow_prep_alert.setVisible(True)
                _repolish(self.workflow_prep_alert)
            except Exception:
                pass
            self.workflow_state.approved = None
            self.workflow_state.blockers = ["STEP 2: 設定エラー: " + _describe_error(exc)]
            self.workflow_state.adopted.clear()
            if not self._workflow_observations:
                self.workflow_state.blockers.append("STEP 1: 有効な解析結果がありません。")
            self._workflow_update_tab_labels(self.workflow_state.statuses())
            self.workflow_next_button.setEnabled(False)
            self.workflow_generate_button.setEnabled(False)
            self.generate_lod_button.setEnabled(False)
            self.workflow_regen_button.setEnabled(False)
            self.workflow_adopt_button.setEnabled(False)
            self.workflow_save_button.setEnabled(False)
            self.workflow_reapprove_button.setVisible(True)
            self.workflow_plan_summary.setText("設定エラー: " + str(exc))
            self.workflow_final_summary.setText("設定エラー: " + str(exc))
            self.workflow_prep_alert.setProperty("severity", "warning")
            self.workflow_prep_alert.setText(str(exc))
            self.workflow_prep_alert.setVisible(True)
            _repolish(self.workflow_prep_alert)
            self._toggle_ai_controls()
            self._workflow_update_mode_ui()
        finally:
            self._workflow_syncing = False

    def apply_unified_ai(self, config):
        """Apply changes from the shared AI connection widget into legacy controls."""
        if self._workflow_ai_syncing or config is None:
            return
        self._workflow_ai_syncing = True
        self._loading_settings = True
        blockers = [
            QtCore.QSignalBlocker(w)
            for w in (
                self.provider_combo,
                self.protocol_combo,
                self.host_edit,
                self.port_spin,
                self.path_edit,
                self.api_key_edit,
                self.remote_check,
                self.use_vlm_check,
            )
        ]
        try:
            target_provider = "deepseek" if config.provider_preset == "deepseek" else "local"
            provider_idx = self.provider_combo.findData(target_provider)
            if provider_idx >= 0:
                self.provider_combo.setCurrentIndex(provider_idx)

            parsed = urlsplit((config.base_url or "").strip())
            if parsed.scheme in ("http", "https"):
                self.protocol_combo.setCurrentText(parsed.scheme)
            if parsed.hostname:
                self.host_edit.setText(parsed.hostname)
            if parsed.port:
                self.port_spin.setValue(int(parsed.port))
            elif parsed.scheme == "https":
                self.port_spin.setValue(443)
            elif parsed.scheme == "http":
                self.port_spin.setValue(80)
            self.path_edit.setText(parsed.path or "/v1")

            self._set_model_items(
                self.planner_combo,
                qt_ui.AUTO_LLM,
                self._models,
                config.model,
            )
            self.api_key_edit.setText(config.api_key)
            self.remote_check.setChecked(bool(config.allow_remote))
            if target_provider == "deepseek":
                self.use_vlm_check.setChecked(False)
        finally:
            del blockers
            self._loading_settings = False
            self._workflow_ai_syncing = False
        self._save_settings_silent()
        self._workflow_sync()

    def sync_unified_from_legacy(self):
        """Reflect legacy AI tab settings into the shared AI connection widget."""
        if self._workflow_ai_syncing or self.workflow_ai_connection is None or self._unified_config_cls is None:
            return
        self._workflow_ai_syncing = True
        try:
            provider = str(self.provider_combo.currentData() or "local")
            protocol = self.protocol_combo.currentText().strip() or "http"
            host = self.host_edit.text().strip() or "127.0.0.1"
            port = int(self.port_spin.value())
            path = self.path_edit.text().strip() or "/v1"
            default_port = (protocol == "https" and port == 443) or (protocol == "http" and port == 80)
            base_url = (
                f"{protocol}://{host}{path}"
                if default_port
                else f"{protocol}://{host}:{port}{path}"
            )
            if provider == "deepseek" or host.lower() == "api.deepseek.com":
                preset = "deepseek"
            elif host in ("127.0.0.1", "localhost", "::1") and port == 1234:
                preset = "lm_studio"
            elif host in ("127.0.0.1", "localhost", "::1") and port == 11434:
                preset = "ollama"
            elif host.lower() == "api.openai.com":
                preset = "openai"
            elif host.lower() == "api.anthropic.com":
                preset = "claude"
            else:
                preset = "custom"
            model = self._model_value(self.planner_combo, qt_ui.AUTO_LLM)
            config = self._unified_config_cls(
                provider_preset=preset,
                base_url=base_url,
                model=model,
                api_key=self.api_key_edit.text().strip(),
                allow_remote=self.remote_check.isChecked(),
                allow_lan_http=False,
            )
            self.workflow_ai_connection.set_config(config, emit_signal=False)
        finally:
            self._workflow_ai_syncing = False

    def set_mode(self, mode):
        """Switch between standard (rule_based) and AI-assisted workflow modes."""
        target_text = "AI-assisted" if mode == "ai_assisted" else "Rule-based"
        if self.mode_combo.currentText() != target_text:
            self.mode_combo.setCurrentText(target_text)
        else:
            self._toggle_ai_controls()
            self._workflow_update_mode_ui()

    def update_mode_ui(self):
        """Synchronize the mode selector cards, badges, and step labels."""
        ai_enabled = self._mode() == "ai_assisted"
        provider = str(self.provider_combo.currentData() or "local")

        std_blocker = QtCore.QSignalBlocker(self.workflow_mode_standard_button)
        ai_blocker = QtCore.QSignalBlocker(self.workflow_mode_ai_button)
        self.workflow_mode_standard_button.setChecked(not ai_enabled)
        self.workflow_mode_ai_button.setChecked(ai_enabled)
        del std_blocker
        del ai_blocker

        self.workflow_ai_card.setVisible(ai_enabled)
        self.workflow_mode_badge.setProperty("aiMode", "true" if ai_enabled else "false")
        if ai_enabled:
            provider_label = "DeepSeek" if provider == "deepseek" else "Local LLM"
            self.workflow_mode_badge.setText("モード: AI要求理解（%s）" % provider_label)
            self.workflow_mode_description.setText(
                "AI要求理解モード: 制作意図の文章をAIが解釈して各部位の重要度と保護方針を決定します。"
                "下でプロバイダ（DeepSeek API / Local LM Studio）とAPIキーを設定してください。"
            )
            self.workflow_intent_title.setText("AIへの削減指示（用途・制作意図）")
            self.semantic_prompt_edit.setPlaceholderText(
                "例: 顔・目・手はシルエットを維持し、背中と足元は積極的に削減してください"
            )
            self.workflow_intent_hint.setText(
                "自然言語で残したい部位・削ってよい部位を書くとAIが重要度へ反映します。"
                "3面図ピン（STEP 2）を併用するとAIの精度が上がります。"
            )
            self.workflow_map_button.setText("AIで要求を解析して重要度を計算")
        else:
            self.workflow_mode_badge.setText("モード: 標準（AIなし）")
            self.workflow_mode_description.setText(
                "標準モード: DeepSeekやLM Studioなしで動作します。"
                "用途プリセット・幾何特徴・3面図ピンで重要度を計算して高速にLODを作成します。"
            )
            self.workflow_intent_title.setText("用途と残したい部位")
            self.semantic_prompt_edit.setPlaceholderText(
                "残したい部位や用途のメモ（プリセット選択で自動入力）"
            )
            self.workflow_intent_hint.setText(
                "通常は用途プリセットを選ぶだけでOKです。細かい部位指定はSTEP 2で調整できます。"
            )
            self.workflow_map_button.setText("重要度を計算（ローカル）")
        self._toggle_ai_controls()
        self._workflow_sync_unified_from_legacy()
        _repolish(self.workflow_mode_badge)

    def recommend(self):
        self.mode_combo.setCurrentText("Rule-based")
        for level, value in ((1, 50), (2, 25), (3, 10)):
            self.lod_spins[level].setValue(value)
        self.spread_spin.setValue(0)
        for check in self.preserve_checks.values():
            check.setChecked(True)
        self.reducer_combo.setCurrentIndex(self.reducer_combo.findData("semantic_qem"))
        self.use_vlm_check.setChecked(False)
        self.importance_strength_spin.setValue(1.0)
        for channel, spin in self.semantic_weight_spins.items():
            spin.setValue(0.6 if channel == "texture_importance" else 1.0)
        self._workflow_sync()

    def count_changed(self, level, value):
        total = sum(o["stats"]["triangles"] for o in self._workflow_observations)
        if total and not self._workflow_syncing:
            self.lod_spins[level].setValue(100.0 * value / total)

    def slider_changed(self, level, value):
        if not self._workflow_syncing:
            self.lod_spins[level].setValue(value / 10.0)

    def approve(self):
        if self._workflow_busy:
            return
        self.analyze_selection()
        self._workflow_sync()
        if (
            self.reducer_combo.currentData() in workflow_state.SEMANTIC_REDUCER_MODES
            and any("重要度マップ" in b for b in self.workflow_state.blockers)
        ):
            self.generate_semantic_map()
        try:
            self._workflow_sync()
            self.workflow_state.approve()
            self._workflow_error = ""
            self.workflow_steps.setCurrentIndex(2)
            self._workflow_sync()
        except Exception as exc:
            self._show_error("設定の確定", exc)

    def generate_lods(self, _checked=False, levels=None):
        if self._workflow_busy:
            return
        from _installer_core.feedback.ui import begin, finish
        from _installer_core.feedback.metrics import lod as feedback_metrics, model_tags

        record = begin(self, "generate_lods")
        self._workflow_cancelled = False
        self._workflow_generation_active = True
        self.workflow_steps.setCurrentIndex(2)
        self.workflow_progress.setFormat("%p%")
        self.workflow_progress.setValue(0)
        self._set_busy(True, "LOD生成中...")
        try:
            values = self._workflow_settings()
            if record:
                from _installer_core.feedback.client import safe_metrics
                ai = values.get("ai") or {}
                record.payload["metrics"].update(
                    safe_metrics({
                        "mode": ai.get("evaluation_mode", "rule_based"),
                        "ai_enabled": int(ai.get("evaluation_mode") == "ai_assisted"),
                        "vlm_requested": int(bool(ai.get("use_vlm"))),
                        "reducer": values.get("reducer_mode", "other"),
                        **model_tags(ai.get("planner_model"), ai.get("vision_model")),
                    })
                )
            run_context = {}
            if record:
                run_context = {
                    "run_id": record.payload.get("run_id", ""),
                    "run_code": record.payload.get("run_code", ""),
                }
            self.last_report = production_workflow.generate(
                self.workflow_state,
                values,
                progress=self._workflow_progress_update,
                levels=levels,
                previous=self.last_report,
                tool_version=VERSION,
                run_context=run_context,
            )
            if self.last_report.get("run_report_path"):
                self.log("詳細レポート保存: " + self.last_report["run_report_path"])
            elif self.last_report.get("run_report_error"):
                self.log("詳細レポート保存失敗: " + self.last_report["run_report_error"])
            self._workflow_populate_results()
            self.workflow_progress.setValue(100)
            self.workflow_progress_text.setText("生成が完了しました。結果を確認して必要なLODを採用してください。")
            self._set_status("LOD生成完了")
            self._save_settings_silent()
            self._feedback_run = record
            metrics = feedback_metrics(self.last_report)
            metrics.update(self.last_report.get("run_report_telemetry") or {})
            finish(record, "completed", metrics)
        except GenerationCancelled:
            finish(record, "cancelled")
            self.workflow_progress.setValue(0)
            self.workflow_progress.setFormat("キャンセル")
            self.workflow_progress_text.setText("生成をキャンセルしました。元メッシュはそのまま保持しています。")
            self._set_status("生成キャンセル")
        except Exception as exc:
            finish(record, "error", error=exc)
            self.workflow_progress.setValue(0)
            self.workflow_progress.setFormat("生成失敗")
            self.workflow_progress_text.setText("生成失敗: " + str(exc))
            self._set_status("LOD生成失敗")
            self._show_error("LOD生成", exc)
        finally:
            self._workflow_generation_active = False
            self._set_busy(False)
            self._workflow_sync()

    def regenerate(self):
        levels = [level for level, check in self.workflow_regen_checks.items() if check.isChecked()]
        if not levels:
            self.workflow_progress_text.setText("再生成したいLODにチェックを入れてください。")
            return
        self.generate_lods(levels=levels)

    def run_research(self):
        if self._workflow_busy:
            return
        try:
            ticket = production_workflow.verify(self.workflow_state, self._workflow_settings())
            prepared = self._generation_settings()
            phase3 = self._phase3_values()
            if not phase3["scenarios"]:
                raise ValueError("研究Scenarioを1つ以上選択してください。")
            summary = (
                "研究計画を承認して実行しますか？\n対象: %s\nScenario: %s\n"
                "3方式 × 3LOD、残存率: %s、再試行上限: %d\n"
                "Sourceは保持します。Skin/BlendShapeはLODへ転送しません。\n"
                "Scenario別mapを再生成し、通常計画の手動map補正は使いません。\n"
                "研究VLMはAI-assistedかつVLM ONの場合のみ実行します。"
            ) % (
                ", ".join(self._workflow_targets),
                ", ".join(phase3["scenarios"]),
                ", ".join("%.1f%%" % (100 * prepared["remaining_ratios"][i]) for i in (1, 2, 3)),
                phase3["max_retries"],
            )
            approved = QtWidgets.QMessageBox.question(
                self,
                "Phase 3研究計画",
                summary,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if approved != QtWidgets.QMessageBox.Yes:
                return
            if workflow_state.fingerprint(prepared) != workflow_state.fingerprint(self._generation_settings()):
                raise ValueError("研究設定が変更されています。計画を再確認してください。")
            production_workflow.verify(self.workflow_state, self._workflow_settings(), ticket)
            original_research(self)
        except Exception as exc:
            self._show_error("研究計画の承認", exc)
        finally:
            self.analyze_selection()

    def connection_changed(self, *_args):
        if not self._loading_settings:
            self.connection_status.setText("設定変更済み（未テスト）")
            self._workflow_sync()

    def run_diagnostics(self):
        original_diagnostics(self)
        self._workflow_sync()

    def refresh_models(self):
        original_models(self)
        self._workflow_sync()

    def progress_update(self, current, total, message):
        self.workflow_progress.setValue(max(0, min(100, round(100 * current / max(1, total)))))
        self.workflow_progress_text.setText(message)
        QtWidgets.QApplication.processEvents()
        if self._workflow_cancelled:
            raise GenerationCancelled("Generation cancelled")

    def set_busy(self, busy, message=""):
        self._workflow_busy = busy
        self.workflow_steps.setEnabled(not busy)
        self.workflow_back_button.setEnabled(not busy)
        self.workflow_next_button.setEnabled(not busy)
        can_cancel = busy and self._workflow_generation_active
        self.workflow_cancel_button.setEnabled(can_cancel)
        self.workflow_cancel_button.setVisible(can_cancel)
        original_busy(self, busy, message)

    def populate_results(self):
        self._workflow_rows = production_workflow.rows(self.last_report)
        self.workflow_table.setRowCount(len(self._workflow_rows))
        for row, (mesh, lod) in enumerate(self._workflow_rows):
            metrics = lod["selected_metrics"]
            numeric = metrics.get("numeric", {})
            vlm = lod.get("vlm_review", {})
            vlm_status = vlm.get("status", "skipped")
            if vlm_status == "skipped":
                vlm_text = "—"
            elif vlm_status == "pass" and not vlm.get("acceptable"):
                vlm_text = "要確認"
            elif vlm_status == "pass":
                vlm_text = "OK"
            else:
                vlm_text = str(vlm_status)

            method_key = mesh.get("method", "maya_poly_reduce")
            method_text = REDUCER_SHORT_LABELS.get(method_key, method_key)
            warnings = lod.get("quality_warnings", [])
            status_text = " / ".join(warnings) if warnings else "良好"
            basic_raw = metrics.get("basic_score", metrics.get("score", ""))
            quality_raw = numeric.get("quality_score", "")

            values = [
                _short_name(mesh["source"]),
                "LOD%s" % lod["level"],
                method_text,
                _format_int(metrics.get("candidate_triangles", "")),
                "%.1f%%" % (100 * metrics.get("target_error", 0)),
                _format_score(basic_raw),
                _format_score(quality_raw),
                vlm_text,
                status_text,
                "採用済み" if lod.get("human_adopted") else "未採用",
            ]
            for col, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                if col == 0:
                    item.setToolTip(mesh["source"])
                elif col in (1, 7, 9):
                    item.setTextAlignment(QtCore.Qt.AlignCenter)
                elif col in (3, 4, 5, 6):
                    item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if col == 5:
                    item.setForeground(_score_color(basic_raw))
                elif col == 6:
                    item.setForeground(_score_color(quality_raw))
                elif col == 8:
                    item.setForeground(
                        QtGui.QColor("#FCD34D") if warnings else QtGui.QColor("#6EE7B7")
                    )
                elif col == 9:
                    item.setForeground(
                        QtGui.QColor("#6EE7B7") if lod.get("human_adopted") else QtGui.QColor("#94A3B8")
                    )
                self.workflow_table.setItem(row, col, item)
        self.workflow_table.resizeColumnsToContents()
        self.workflow_preflight.setVisible(False)
        self.workflow_results.setVisible(True)
        if self._workflow_rows:
            self.workflow_table.selectRow(0)

    def show_result(self, *_args):
        row = self.workflow_table.currentRow()
        if row < 0 or row >= len(self._workflow_rows):
            return
        mesh, lod = self._workflow_rows[row]
        metrics = lod["selected_metrics"]
        numeric = metrics.get("numeric", {})
        review = lod.get("vlm_review", {})
        details = [
            "対象: " + mesh["source"],
            "数値計測: " + str(lod.get("numeric_status", "failed")),
        ]
        ft = (lod.get("reducer") or {}).get("face_topology") or {}
        if ft.get("total_faces"):
            details.append(
                "四角形維持率: %.1f%% (Quad %d / Tri %d / N-gon %d)"
                % (
                    100.0 * ft.get("quad_ratio", 0),
                    ft.get("quad_faces", 0),
                    ft.get("triangle_faces", 0),
                    ft.get("ngon_faces", 0),
                )
            )
        red = lod.get("reducer") or {}
        if "loops_removed" in red:
            details.append(
                "エッジループ削除: %d ループ (%d エッジ) / Stage2 Quad仕上げ: %s"
                % (
                    red.get("loops_removed", 0),
                    red.get("edges_removed", 0),
                    "実施" if red.get("stage2_applied") else "不要",
                )
            )
        topology = numeric.get("topology_quality", {})
        details.extend([
            "Triangle Quality: " + str(topology.get("triangle_quality", "未測定")),
            "Aspect Ratio: " + str(topology.get("aspect_ratio", "未測定")),
            "細長い三角形率: " + str(topology.get("sliver_ratio", "未測定")),
            "Valence: " + str(topology.get("vertex_valence", "未測定")),
            "面積分布: " + str(topology.get("triangle_area", "未測定")),
            "Surface Distance: " + str(numeric.get("surface_distance", "未測定")),
            "Region誤差: " + str(metrics.get("region_quality", "未測定")),
        ])
        for key, label in (
            ("chamfer_distance", "平均形状距離"),
            ("hausdorff_distance", "最大形状距離"),
            ("normal_difference", "法線差"),
            ("uv_seam_error", "UV境界数の差"),
            ("material_boundary_error", "マテリアル境界数の差"),
        ):
            details.append(label + ": " + str(numeric.get(key, "未測定")))
        evaluation = lod.get("region_evaluation") or {}
        if evaluation.get("status") == "measured":
            details.append(
                "部位別評価: 総合 %s（最悪部位重視） / 最悪 %s %s / 平均 %s / 全体シルエットIoU %s"
                % (
                    evaluation.get("overall_score"),
                    evaluation.get("worst_region_id"),
                    evaluation.get("worst_region_score"),
                    evaluation.get("mean_region_score"),
                    evaluation.get("global_silhouette_iou"),
                )
            )
            for region_id, value in sorted(
                (evaluation.get("regions") or {}).items(),
                key=lambda kv: (kv[1].get("score") is None, kv[1].get("score") or 0),
            ):
                details.append(
                    "  %s: %s点 誤差/径 %s シルエット %s 厚み %s 三角形 %s/%s%s"
                    % (
                        region_id,
                        value.get("score"),
                        value.get("normalized_mean_error"),
                        value.get("silhouette_iou"),
                        value.get("thickness_retention"),
                        value.get("candidate_triangles"),
                        value.get("source_triangles"),
                        " 消失" if value.get("lost") else "",
                    )
                )
        elif evaluation:
            details.append("部位別評価: " + str(evaluation.get("reason", "失敗")))
        details += [
            "Skin変形: 未評価",
            "画像チェック: " + review.get("status", "skipped") + (" / " + review.get("reason", "") if review.get("reason") else ""),
            "比較視点: " + (", ".join(review.get("views", [])) or "なし"),
        ] + lod.get("quality_warnings", [])
        self.workflow_result_details.setPlainText("\n".join(details))

        pair = (
            lod.get("visual_evaluation", {})
            .get("preview_paths", {})
            .get(self.workflow_view_combo.currentText(), {})
        )
        has_images = bool(lod.get("visual_evaluation", {}).get("preview_paths"))
        self.workflow_preview_card.setVisible(has_images)
        self.workflow_view_combo.setVisible(has_images)
        for role, label, title in (
            ("source", self.workflow_source_image, "元メッシュ"),
            ("candidate", self.workflow_candidate_image, "生成LOD"),
        ):
            label.setVisible(has_images)
            pixmap = QtGui.QPixmap(pair.get(role, ""))
            if pixmap.isNull():
                label.clear()
                label.setText(title + "（プレビュー未取得）")
            else:
                label.setPixmap(
                    pixmap.scaled(380, 210, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                )

    def selected_results(self):
        return [
            self._workflow_rows[index.row()]
            for index in self.workflow_table.selectionModel().selectedRows()
        ]

    def compare(self):
        selected = self._workflow_selected_results()
        if selected:
            nodes = list(
                dict.fromkeys([m["source"] for m, l in selected] + [l["selected_node"] for m, l in selected])
            )
            existing = [n for n in nodes if qt_ui.cmds.objExists(n)]
            if existing:
                qt_ui.cmds.select(existing, replace=True)

    def adopt(self):
        try:
            nodes = [l["selected_node"] for m, l in self._workflow_selected_results()]
            production_workflow.adopt(self.workflow_state, self._workflow_settings(), self.last_report, nodes)
            record = getattr(self, "_feedback_run", None)
            if record:
                from _installer_core.feedback.metrics import lod as feedback_metrics
                record.update(feedback_metrics(self.last_report))
            self._workflow_populate_results()
            self._workflow_sync()
        except Exception as exc:
            self._show_error("LODの採用", exc)

    def save(self):
        try:
            production_workflow.verify(self.workflow_state, self._workflow_settings(), self.last_report["approval"])
            nodes = sorted(self.workflow_state.adopted)
            if not nodes or any(not qt_ui.cmds.objExists(n) for n in nodes):
                raise ValueError("採用済みのLODがありません。")
            production_workflow.verify_results(self.last_report, nodes)
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "採用LODを書き出し", "", "Maya ASCII (*.ma)")
            if not path:
                return
            if not path.lower().endswith(".ma"):
                path += ".ma"
            selected = qt_ui.cmds.ls(selection=True, long=True) or []
            try:
                qt_ui.cmds.select(nodes, replace=True)
                qt_ui.cmds.file(path, force=True, options="v=0;", type="mayaAscii", exportSelected=True)
            finally:
                selected = [n for n in selected if qt_ui.cmds.objExists(n)]
                qt_ui.cmds.select(selected, replace=True) if selected else qt_ui.cmds.select(clear=True)
            sidecar = Path(path).with_suffix(".lod.json")
            index = 1
            while sidecar.exists():
                sidecar = Path(path).with_suffix(".lod.%d.json" % index)
                index += 1
            report.save_report(workflow_state.public(self.last_report), str(sidecar))
            self.workflow_progress_text.setText("書き出し完了: " + path)
        except Exception as exc:
            self._show_error("採用LODの書き出し", exc)

    def step_changed(self, index):
        if not self._workflow_busy and self._workflow_targets:
            self.analyze_selection()
        try:
            qt_ui.cmds.optionVar(intValue=(STEP_OPTION_VAR, index))
        except RuntimeError:
            pass
        self._workflow_sync()

    def tab_changed(self, index):
        try:
            qt_ui.cmds.optionVar(stringValue=(TAB_NAME_OPTION_VAR, self.tabs.tabText(index)))
        except RuntimeError:
            pass

    def restore_tab(self):
        # Reopening never restores approval/results. Return to preparation.
        self.workflow_steps.setCurrentIndex(0)
        try:
            if qt_ui.cmds.optionVar(exists=TAB_NAME_OPTION_VAR):
                _set_tab_by_text(self, str(qt_ui.cmds.optionVar(query=TAB_NAME_OPTION_VAR)))
        except RuntimeError:
            pass

    def watch_sources(self):
        for job in self._workflow_jobs:
            try:
                if qt_ui.cmds.scriptJob(exists=job):
                    qt_ui.cmds.scriptJob(kill=job, force=True)
            except RuntimeError:
                pass
        self._workflow_jobs = []
        callback = lambda: self.analyze_selection() if not self._workflow_busy else None
        for event in ("Undo", "Redo", "SceneOpened", "NewSceneOpened", "SceneSaved"):
            try:
                self._workflow_jobs.append(qt_ui.cmds.scriptJob(event=[event, callback], protected=True))
            except RuntimeError:
                pass
        for source in self._workflow_targets:
            try:
                self._workflow_jobs.append(qt_ui.cmds.scriptJob(nodeDeleted=[source, callback], protected=True))
                shapes = qt_ui.scene_analyzer.mesh_shapes(source)
                for plug in [source + ".worldMatrix[0]"] + [shape + ".outMesh" for shape in shapes]:
                    self._workflow_jobs.append(qt_ui.cmds.scriptJob(attributeChange=[plug, callback], protected=True))
            except RuntimeError:
                pass
        self._workflow_jobs = [job for job in self._workflow_jobs if isinstance(job, int)]

    def close_event(self, event):
        for job in self._workflow_jobs:
            try:
                if qt_ui.cmds.scriptJob(exists=job):
                    qt_ui.cmds.scriptJob(kill=job, force=True)
            except RuntimeError:
                pass
        self._workflow_jobs = []
        original_close(self, event)

    def toggle_ai_controls(self):
        original_toggle(self)
        ai_enabled = self._mode() == "ai_assisted"
        deepseek = self.provider_combo.currentData() == "deepseek"
        self.planner_combo.setEnabled(ai_enabled)
        vlm = self.use_vlm_check.isChecked()
        self.use_vlm_check.setEnabled(not self._workflow_busy)
        if vlm:
            for control in self.ai_controls:
                control.setEnabled(True)
            self.vision_combo.setEnabled(not deepseek)

    def apply_style(self):
        original_style(self)
        palette = self.palette()
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#20232A"))
        palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#E5E9F0"))
        palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#171A20"))
        palette.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor("#1C2028"))
        palette.setColor(QtGui.QPalette.Text, QtGui.QColor("#F1F5F9"))
        palette.setColor(QtGui.QPalette.Button, QtGui.QColor("#323846"))
        palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#E5E9F0"))
        palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#2563EB"))
        palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#FFFFFF"))
        self.setPalette(palette)
        self.setStyleSheet(_build_stylesheet())

    methods = {
        "_build_ui": build_ui,
        "_connect_signals": connect_signals,
        "refresh_selection": refresh_selection,
        "select_listed_meshes": select_listed_meshes,
        "_selected_meshes": selected_meshes,
        "_current_semantic_report": current_semantic_report,
        "analyze_selection": analyze_selection,
        "generate_semantic_map": generate_semantic_map,
        "apply_semantic_override": apply_semantic_override,
        "_workflow_settings": settings,
        "_workflow_sync": sync,
        "_workflow_set_mode": set_mode,
        "_workflow_update_mode_ui": update_mode_ui,
        "_workflow_apply_unified_ai": apply_unified_ai,
        "_workflow_sync_unified_from_legacy": sync_unified_from_legacy,
        "_workflow_update_tab_labels": _update_tab_labels,
        "_workflow_recommend": recommend,
        "_workflow_count_changed": count_changed,
        "_workflow_slider_changed": slider_changed,
        "_workflow_approve": approve,
        "generate_lods": generate_lods,
        "_workflow_regenerate": regenerate,
        "_workflow_progress_update": progress_update,
        "run_phase3_experiment": run_research,
        "_workflow_connection_changed": connection_changed,
        "run_diagnostics": run_diagnostics,
        "refresh_models": refresh_models,
        "_set_busy": set_busy,
        "_workflow_populate_results": populate_results,
        "_workflow_show_result": show_result,
        "_workflow_selected_results": selected_results,
        "_workflow_compare": compare,
        "_workflow_adopt": adopt,
        "_workflow_save": save,
        "_workflow_step_changed": step_changed,
        "_tab_changed": tab_changed,
        "_restore_tab": restore_tab,
        "_toggle_ai_controls": toggle_ai_controls,
        "_apply_style": apply_style,
        "_workflow_watch_sources": watch_sources,
        "closeEvent": close_event,
    }
    for name, method in methods.items():
        setattr(cls, name, method)
    cls._three_step_installed = True
