# -*- coding: utf-8 -*-
"""STEP 2 統合エディタ: 3面図ランドマーク配置（Mixamo風）＋重要度マップ手動修正."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .qt_compat import QtCore, QtGui, QtWidgets

from .semantic import (
    focus_ai,
    focus_paint,
    geometry_channels,
    importance_layers,
    importance_pipeline,
    landmarks as landmark_utils,
    map_builder,
    part_render,
    part_workflow,
    region_detector,
    visualization,
    workflow as semantic_workflow,
)

VIEW_SPECS = (
    ("pca_front", "正面 (Front)"),
    ("pca_side_a", "側面 (Side)"),
    ("pca_back", "背面 (Back)"),
)

CHANNEL_LABELS = (
    ("combined", "総合 (combined)"),
    ("semantic_importance", "意味重要度 (semantic_importance)"),
    ("silhouette_importance", "シルエット重要度 (silhouette_importance)"),
    ("deformation_importance", "変形重要度 (deformation_importance)"),
    ("texture_importance", "テクスチャ重要度 (texture_importance)"),
    ("gameplay_importance", "ゲームプレイ重要度 (gameplay_importance)"),
)

VIEW_LAYER_LABELS = (
    ("final", "最終"),
    ("base", "ベース(アルゴリズム)"),
    ("ai", "AI調整"),
    ("user", "手塗り差分"),
)


_BG_RGB = (32, 35, 40)

_FOCUS_PIN = {
    "key": "focus", "label": "ここが大事", "category": "custom", "side": "unknown",
    "protection_policy": "preserve_silhouette", "importance": 0.95, "color": (255, 255, 255),
}


def _bytes_to_qimage(size: int, raw: bytearray) -> QtGui.QImage:
    """``size*size*3`` の RGB888 バイト列を ``QImage`` へ変換する（コピーを返す）."""
    image = QtGui.QImage(bytes(raw), size, size, size * 3, QtGui.QImage.Format_RGB888)
    return image.copy()


def _rgb_list_to_qimage(size: int, rgb: Sequence[Sequence[int]]) -> QtGui.QImage:
    """``size * size`` の RGB 配列を ``QImage`` へ変換する.

    Args:
        size: 画像の一辺ピクセル数。
        rgb: 各ピクセルの ``[r, g, b]`` リスト。

    Returns:
        QtGui.QImage: ``Format_RGB888`` の画像コピー。
    """
    raw = bytearray(size * size * 3)
    cursor = 0
    for pixel in rgb:
        raw[cursor] = max(0, min(255, int(pixel[0])))
        raw[cursor + 1] = max(0, min(255, int(pixel[1])))
        raw[cursor + 2] = max(0, min(255, int(pixel[2])))
        cursor += 3
    image = QtGui.QImage(bytes(raw), size, size, size * 3, QtGui.QImage.Format_RGB888)
    return image.copy()


class _OrthoViewCanvas(QtWidgets.QWidget):
    """1視点の正立 3面図キャンバス（ピン配置・ブラシペイント・部位クリック対応）."""

    pixel_clicked = QtCore.Signal(str, int, int)
    pixel_painted = QtCore.Signal(str, int, int)
    stroke_started = QtCore.Signal()

    def __init__(self, view_name: str, title: str, buffer_size: int = 256, parent=None) -> None:
        """キャンバスを初期化する.

        Args:
            view_name: 視点識別子（``pca_front`` 等）。
            title: キャンバス上部に表示する日本語タイトル。
            buffer_size: ラスタバッファの一辺ピクセル数。
            parent: 親ウィジェット。
        """
        super().__init__(parent)
        self.view_name = view_name
        self.title = title
        self.buffer_size = int(buffer_size)
        self._pixmap = QtGui.QPixmap()
        self._markers: List[Dict[str, Any]] = []
        self._mode = "landmarks"  # "landmarks" | "brush" | "region"
        self._brush_radius = 12
        self._hover_pos: Optional[QtCore.QPoint] = None
        self._dragging = False
        self.setMinimumSize(256, 256)
        self.setFixedSize(280, 280)
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CrossCursor)

    def set_image(self, image: QtGui.QImage) -> None:
        """背景画像を更新する."""
        self._pixmap = QtGui.QPixmap.fromImage(image)
        self.update()

    def set_markers(self, markers: Sequence[Mapping[str, Any]]) -> None:
        """表示するランドマークピン一覧を更新する."""
        self._markers = [dict(item) for item in markers]
        self.update()

    def set_interaction_mode(self, mode: str, brush_radius: int = 12) -> None:
        """操作モードとブラシ半径を更新する."""
        self._mode = mode
        self._brush_radius = max(1, int(brush_radius))
        self.update()

    def _widget_to_buffer(self, pos: QtCore.QPoint) -> tuple[int, int]:
        w = max(1, self.width())
        h = max(1, self.height())
        bx = int(round(pos.x() * (self.buffer_size - 1) / float(max(1, w - 1))))
        by = int(round(pos.y() * (self.buffer_size - 1) / float(max(1, h - 1))))
        return max(0, min(self.buffer_size - 1, bx)), max(0, min(self.buffer_size - 1, by))

    def _buffer_to_widget(self, bx: float, by: float) -> QtCore.QPointF:
        w = max(1, self.width())
        h = max(1, self.height())
        wx = float(bx) * (w - 1) / float(max(1, self.buffer_size - 1))
        wy = float(by) * (h - 1) / float(max(1, self.buffer_size - 1))
        return QtCore.QPointF(wx, wy)

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        bx, by = self._widget_to_buffer(pos)
        if self._mode == "brush":
            self._dragging = True
            self.stroke_started.emit()
            self.pixel_painted.emit(self.view_name, bx, by)
        else:
            self.pixel_clicked.emit(self.view_name, bx, by)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self._hover_pos = pos
        if self._dragging and self._mode == "brush":
            bx, by = self._widget_to_buffer(pos)
            self.pixel_painted.emit(self.view_name, bx, by)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self._dragging = False
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_pos = None
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QtGui.QColor("#202328"))
        if not self._pixmap.isNull():
            painter.drawPixmap(rect, self._pixmap)

        # 枠線と視点タイトル
        painter.setPen(QtGui.QPen(QtGui.QColor("#4a515c"), 1))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        title_rect = QtCore.QRect(6, 6, 120, 22)
        painter.fillRect(title_rect, QtGui.QColor(20, 24, 30, 190))
        painter.setPen(QtGui.QColor("#e6edf5"))
        painter.drawText(title_rect.adjusted(6, 0, 0, 0), QtCore.Qt.AlignVCenter, self.title)

        # ランドマークピンの描画
        for marker in self._markers:
            center = self._buffer_to_widget(marker["x"], marker["y"])
            color = marker.get("color") or (235, 75, 75)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2.0))
            painter.setBrush(QtGui.QBrush(QtGui.QColor(int(color[0]), int(color[1]), int(color[2]))))
            painter.drawEllipse(center, 7.0, 7.0)
            label_text = "%s:%s" % (marker.get("pin_number", ""), marker.get("label", ""))
            text_rect = QtCore.QRectF(center.x() + 9, center.y() - 10, 120, 20)
            painter.fillRect(text_rect, QtGui.QColor(18, 22, 28, 210))
            painter.setPen(QtGui.QColor("#ffffff"))
            painter.drawText(text_rect.adjusted(4, 0, 0, 0), QtCore.Qt.AlignVCenter, label_text)

        # ブラシカーソル円
        if self._mode == "brush" and self._hover_pos is not None:
            scale = self.width() / float(max(1, self.buffer_size))
            radius_w = self._brush_radius * scale
            pen = QtGui.QPen(QtGui.QColor("#ffffff"), 1.5, QtCore.Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(QtCore.QPointF(self._hover_pos), radius_w, radius_w)

        painter.end()


class LandmarkAndMapEditorDialog(QtWidgets.QDialog):
    """3面図ランドマーク配置（Mixamo風）と重要度マップ手動修正の統合ダイアログ."""

    _LEGEND_VALUE = "ヒートマップ凡例:  青 = 削減優先 (0.0)  /  緑 = 標準 (0.5)  /  黄〜赤 = 高保護 (0.8〜1.0)"
    _LEGEND_DELTA = "差分表示:  青 = 重要度を下げる  /  灰 = 変化なし  /  赤 = 重要度を上げる"

    def __init__(
        self,
        source: str,
        mesh_data: Mapping[str, Any],
        report: Optional[Mapping[str, Any]] = None,
        on_run_ai: Optional[Callable[[List[Dict[str, Any]]], Optional[Dict[str, Any]]]] = None,
        on_select_maya_faces: Optional[Callable[[], List[int]]] = None,
        on_preview_overlay: Optional[Callable[[Dict[str, Any], str], str]] = None,
        up_axis: tuple[float, float, float] = (0.0, 1.0, 0.0),
        render_size: int = 256,
        initial_mode: str = "landmarks",
        parent=None,
        on_propose_from_paint: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        on_critique_lod: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        on_run_focus: Optional[Callable[..., Any]] = None,
    ) -> None:
        """統合エディタを初期化する.

        Args:
            source: 対象メッシュのノード名。
            mesh_data: ``part_workflow.mesh_data()`` の戻り値。
            report: 既存の Semantic レポート（未生成なら ``None``）。
            on_run_ai: ランドマーク付きで AI 意味付け・重要度マップ生成を実行するコールバック。
            on_select_maya_faces: Maya で選択中の Face ID 一覧を返すコールバック。
            on_preview_overlay: Maya ビューポートに色オーバーレイを生成するコールバック。
            up_axis: シーンの Up 軸ベクトル。
            render_size: 3面図ラスタ解像度。
            initial_mode: 初期表示モード（``"landmarks"`` または ``"paint"``）。
            parent: 親ウィンドウ。
            on_propose_from_paint: 手塗り差分を AI に解釈させ ``{"suggestions": [...]}`` を返すコールバック。
            on_critique_lod: Maya 選択中の LOD を評価して AI 批評 (``{"summary", "issues", "suggestions"}``) を返すコールバック。
        """
        super().__init__(parent)
        self.setWindowTitle("3面図 部位指定（Mixamo風）＆ 重要度マップ手動修正")
        self.resize(1160, 720)

        self.source = source
        self.mesh_data = mesh_data
        self.face_count = len(mesh_data.get("polygons") or [])
        self.working_report: Optional[Dict[str, Any]] = deepcopy(report) if report else None
        self._on_run_ai = on_run_ai
        self._on_select_maya_faces = on_select_maya_faces
        self._on_preview_overlay = on_preview_overlay
        self._on_propose_from_paint = on_propose_from_paint
        self._on_critique_lod = on_critique_lod
        self._on_run_focus = on_run_focus
        self.render_size = int(render_size)
        self.up_axis = tuple(up_axis)
        # 重要度レイヤー（base + AI + user）。編集の唯一の正本。
        self.layers: Optional[Dict[str, Any]] = None
        existing_layers = (self.working_report or {}).get("importance_layers")
        if existing_layers and int(existing_layers.get("face_count", -1)) == self.face_count:
            self.layers = deepcopy(existing_layers)
        self._layer_info: Optional[Dict[str, Any]] = (self.working_report or {}).get("importance_info")
        self._rev = 0
        self._comp_cache: Dict[str, Any] = {}
        self._stroke_faces: set = set()
        self._stroke_seq = 0
        # ブラシ高速化: 視点ごとの (slot, face, shade) 表・Face→slot 索引・描画済み RGB バイト列
        self._view_slots: Dict[str, List[Any]] = {}
        self._face_slots: Dict[str, Dict[int, List[Any]]] = {}
        self._view_raw: Dict[str, bytearray] = {}
        self._render_state: Optional[tuple] = None

        self.render_frame = part_render.world_frame(mesh_data["vertices"], up_axis=up_axis)
        buffers = part_render.render_views(
            mesh_data["vertices"],
            mesh_data["polygons"],
            self.render_frame,
            views=[spec[0] for spec in VIEW_SPECS],
            size=self.render_size,
        )
        self.buffers: Dict[str, Dict[str, Any]] = {buf["view"]: buf for buf in buffers}
        self._base_shaded: Dict[str, QtGui.QImage] = {}
        for view_name, buf in self.buffers.items():
            rgb = [
                [int(210 * buf["shade"][i]), int(218 * buf["shade"][i]), int(228 * buf["shade"][i])]
                if buf["face_ids"][i] >= 0 else [30, 33, 38]
                for i in range(self.render_size * self.render_size)
            ]
            self._base_shaded[view_name] = _rgb_list_to_qimage(self.render_size, rgb)

        existing_landmarks = (
            ((self.working_report or {}).get("region_contract") or {}).get("user_landmarks") or []
        )
        self.landmarks: List[Dict[str, Any]] = deepcopy(list(existing_landmarks))
        self._undo_stack: List[Dict[str, Any]] = []  # importance layers (deepcopy)
        self._active_preset = dict(landmark_utils.HUMANOID_PRESETS[0])
        self._map_modified = False

        self._build_ui()
        if initial_mode == "paint" and self.working_report is not None:
            self.mode_tabs.setCurrentIndex(1)
        else:
            self.mode_tabs.setCurrentIndex(0)
        self._refresh_all()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        guide = QtWidgets.QLabel(
            "1) 正立3面図上で「ここは何の部位か」をピン配置して AI 意味付け精度を高めます。"
            "  2) 生成後の重要度マップは3面図ペイント・部位クリック・Maya選択Faceから直接修正できます。"
        )
        guide.setWordWrap(True)
        guide.setStyleSheet(
            "background: #1e2d3d; color: #e2ecf5; border: 1px solid #35587a; "
            "border-left: 4px solid #4a9ee8; border-radius: 4px; padding: 8px 10px;"
        )
        root.addWidget(guide)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)

        # 左側: モードタブ（ランドマーク配置 / 重要度マップ手動修正）
        self.mode_tabs = QtWidgets.QTabWidget()
        self.mode_tabs.setFixedWidth(340)
        self.mode_tabs.addTab(self._build_landmark_tab(), "1. 部位ピン配置")
        self.mode_tabs.addTab(self._build_paint_tab(), "2. 重要度マップ修正")
        self.mode_tabs.currentChanged.connect(self._on_mode_changed)
        body.addWidget(self.mode_tabs)

        # 右側: 3面図キャンバス（正面・側面・背面）
        views_panel = QtWidgets.QVBoxLayout()
        views_row = QtWidgets.QHBoxLayout()
        views_row.setSpacing(8)
        self.canvases: Dict[str, _OrthoViewCanvas] = {}
        for view_name, title in VIEW_SPECS:
            canvas = _OrthoViewCanvas(view_name, title, buffer_size=self.render_size)
            canvas.pixel_clicked.connect(self._on_canvas_clicked)
            canvas.pixel_painted.connect(self._on_canvas_painted)
            canvas.stroke_started.connect(self._push_undo)
            self.canvases[view_name] = canvas
            views_row.addWidget(canvas)
        views_panel.addLayout(views_row)

        self.legend_label = QtWidgets.QLabel(self._LEGEND_VALUE)
        self.legend_label.setStyleSheet("color: #b7c2cf; font-size: 12px;")
        self.legend_label.setWordWrap(True)
        views_panel.addWidget(self.legend_label)

        self.status_label = QtWidgets.QLabel("3面図をクリックして部位ピンを配置できます。")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #d8e2ec; padding: 4px 0;")
        views_panel.addWidget(self.status_label)
        views_panel.addStretch(1)
        body.addLayout(views_panel, 1)
        root.addLayout(body, 1)

        footer = QtWidgets.QHBoxLayout()
        footer.addStretch(1)
        self.apply_close_btn = QtWidgets.QPushButton("修正を反映して閉じる")
        self.apply_close_btn.setStyleSheet(
            "QPushButton { font-weight: bold; background: #285e91; color: white; "
            "border: 1px solid #3a7ab8; border-radius: 4px; padding: 7px 16px; }"
            "QPushButton:hover { background: #3170ab; }"
        )
        self.apply_close_btn.clicked.connect(self.accept)
        cancel_btn = QtWidgets.QPushButton("キャンセル")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        footer.addWidget(self.apply_close_btn)
        root.addLayout(footer)

    def _build_landmark_tab(self) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setSpacing(8)

        layout.addWidget(QtWidgets.QLabel("人型プリセット（クリックして3面図へ配置）:"))
        preset_grid = QtWidgets.QGridLayout()
        preset_grid.setSpacing(6)
        self._preset_buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._preset_group = QtWidgets.QButtonGroup(self)
        self._preset_group.setExclusive(True)
        for idx, preset in enumerate(landmark_utils.HUMANOID_PRESETS + (_FOCUS_PIN,)):
            btn = QtWidgets.QPushButton(preset["label"])
            btn.setCheckable(True)
            color = preset["color"]
            btn.setStyleSheet(
                "QPushButton { text-align: left; padding: 5px 8px; border: 1px solid #4d5560; "
                "border-left: 5px solid rgb(%d,%d,%d); border-radius: 4px; background: #2b2f36; color: #eef2f6; }"
                "QPushButton:checked { background: #1e354d; border-color: #4a9ee8; font-weight: bold; }"
                % color
            )
            btn.clicked.connect(lambda _=False, p=preset: self._select_preset(p))
            self._preset_group.addButton(btn)
            self._preset_buttons[preset["key"]] = btn
            preset_grid.addWidget(btn, idx // 2, idx % 2)
        self._preset_buttons[landmark_utils.HUMANOID_PRESETS[0]["key"]].setChecked(True)
        layout.addLayout(preset_grid)

        custom_row = QtWidgets.QHBoxLayout()
        self.custom_label_edit = QtWidgets.QLineEdit()
        self.custom_label_edit.setPlaceholderText("自由ラベル（例: 羽根、角、マント）")
        custom_row.addWidget(self.custom_label_edit)
        layout.addLayout(custom_row)

        imp_row = QtWidgets.QHBoxLayout()
        imp_row.addWidget(QtWidgets.QLabel("ピンの保護重要度:"))
        self.landmark_imp_spin = QtWidgets.QDoubleSpinBox()
        self.landmark_imp_spin.setRange(0.0, 1.0)
        self.landmark_imp_spin.setSingleStep(0.05)
        self.landmark_imp_spin.setValue(float(self._active_preset["importance"]))
        imp_row.addWidget(self.landmark_imp_spin)
        layout.addLayout(imp_row)

        layout.addWidget(QtWidgets.QLabel("配置済みピン一覧:"))
        self.landmark_list = QtWidgets.QListWidget()
        self.landmark_list.setMaximumHeight(160)
        layout.addWidget(self.landmark_list)

        list_actions = QtWidgets.QHBoxLayout()
        remove_btn = QtWidgets.QPushButton("選択ピンを削除")
        remove_btn.clicked.connect(self._remove_selected_landmark)
        clear_btn = QtWidgets.QPushButton("すべてクリア")
        clear_btn.clicked.connect(self._clear_landmarks)
        list_actions.addWidget(remove_btn)
        list_actions.addWidget(clear_btn)
        layout.addLayout(list_actions)

        self.focus_btn = QtWidgets.QPushButton("指定した所を中心にAIで仕上げる")
        self.focus_btn.setToolTip(
            "人型判定を使わず、ピンと塗った範囲を中心に重要度を作ります。3面図の画像をAI接続先へ送信します。")
        self.focus_btn.setStyleSheet(
            "QPushButton { font-weight: bold; background: #7a4fb0; color: white; "
            "border: 1px solid #9a72cc; border-radius: 4px; padding: 8px 10px; }")
        self.focus_btn.clicked.connect(self._run_focus)
        layout.addWidget(self.focus_btn)

        self.run_ai_btn = QtWidgets.QPushButton("このピンを使ってAI意味付け＆マップ生成")
        self.run_ai_btn.setStyleSheet(
            "QPushButton { font-weight: bold; background: #266b4e; color: white; "
            "border: 1px solid #3c9c73; border-radius: 4px; padding: 8px 10px; }"
            "QPushButton:hover { background: #2f825f; }"
        )
        self.run_ai_btn.clicked.connect(self._run_ai_with_landmarks)
        layout.addWidget(self.run_ai_btn)
        layout.addStretch(1)
        return widget

    def _build_paint_tab(self) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(widget)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        outer.addWidget(scroll)
        inner = QtWidgets.QWidget()
        scroll.setWidget(inner)
        layout = QtWidgets.QVBoxLayout(inner)
        layout.setSpacing(6)

        layout.addWidget(QtWidgets.QLabel("編集チャンネル:"))
        self.channel_combo = QtWidgets.QComboBox()
        for key, label in CHANNEL_LABELS:
            self.channel_combo.addItem(label, key)
        self.channel_combo.currentIndexChanged.connect(self._refresh_canvases)
        layout.addWidget(self.channel_combo)

        layout.addWidget(QtWidgets.QLabel("表示レイヤー:"))
        self.view_layer_combo = QtWidgets.QComboBox()
        for key, label in VIEW_LAYER_LABELS:
            self.view_layer_combo.addItem(label, key)
        self.view_layer_combo.currentIndexChanged.connect(self._refresh_canvases)
        layout.addWidget(self.view_layer_combo)

        layout.addWidget(QtWidgets.QLabel("塗り方式:"))
        self.paint_mode_combo = QtWidgets.QComboBox()
        self.paint_mode_combo.addItem("3面図ブラシペイント（ドラッグ）", "brush")
        self.paint_mode_combo.addItem("部位全体クリック（ラベル単位）", "region")
        self.paint_mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        layout.addWidget(self.paint_mode_combo)

        layout.addWidget(QtWidgets.QLabel("塗り操作:"))
        self.paint_op_combo = QtWidgets.QComboBox()
        self.paint_op_combo.addItem("設定 (set): 値そのものにする", "set")
        self.paint_op_combo.addItem("加算 (add): 値を足し引きする", "add")
        layout.addWidget(self.paint_op_combo)

        val_row = QtWidgets.QHBoxLayout()
        self.paint_value_label = QtWidgets.QLabel("設定する重要度:")
        val_row.addWidget(self.paint_value_label)
        self.paint_value_spin = QtWidgets.QDoubleSpinBox()
        self.paint_value_spin.setRange(0.0, 1.0)
        self.paint_value_spin.setSingleStep(0.05)
        self.paint_value_spin.setValue(0.95)
        val_row.addWidget(self.paint_value_spin)
        layout.addLayout(val_row)

        quick_row = QtWidgets.QHBoxLayout()
        self._quick_buttons: List[Any] = []
        for set_label, set_val, add_label, add_val in (
            ("高保護 0.95", 0.95, "+0.20", 0.20), ("標準 0.50", 0.50, "+0.05", 0.05), ("削減可 0.15", 0.15, "-0.20", -0.20),
        ):
            btn = QtWidgets.QPushButton(set_label)
            btn.clicked.connect(lambda _=False, i=len(self._quick_buttons): self._quick_value(i))
            self._quick_buttons.append((btn, set_label, set_val, add_label, add_val))
            quick_row.addWidget(btn)
        layout.addLayout(quick_row)
        self.paint_op_combo.currentIndexChanged.connect(self._on_paint_op_changed)

        brush_row = QtWidgets.QHBoxLayout()
        brush_row.addWidget(QtWidgets.QLabel("ブラシ半径(px):"))
        self.brush_radius_spin = QtWidgets.QSpinBox()
        self.brush_radius_spin.setRange(2, 48)
        self.brush_radius_spin.setValue(12)
        self.brush_radius_spin.valueChanged.connect(self._on_mode_changed)
        brush_row.addWidget(self.brush_radius_spin)
        layout.addLayout(brush_row)

        self.mirror_check = QtWidgets.QCheckBox("左右ミラー")
        self.mirror_check.setToolTip("キャラクターの左右対称位置の Face にも同じ操作を適用します。")
        self.smooth_check = QtWidgets.QCheckBox("なめらか（ジオデシック減衰）")
        self.smooth_check.setToolTip("ブラシ半径から求めたワールド距離だけ、面グラフ上で滑らかに減衰させます。")
        layout.addWidget(self.mirror_check)
        layout.addWidget(self.smooth_check)

        self.apply_maya_sel_btn = QtWidgets.QPushButton("Mayaで選択中のFaceにこの重要度を適用")
        self.apply_maya_sel_btn.clicked.connect(self._apply_to_maya_selection)
        layout.addWidget(self.apply_maya_sel_btn)

        self.overlay_btn = QtWidgets.QPushButton("Mayaビューポートへヒートマップ表示（複製）")
        self.overlay_btn.clicked.connect(self._preview_in_maya)
        layout.addWidget(self.overlay_btn)

        self.undo_btn = QtWidgets.QPushButton("1手戻す (Undo)")
        self.undo_btn.clicked.connect(self._undo)
        layout.addWidget(self.undo_btn)

        self.rebuild_template_btn = QtWidgets.QPushButton("テンプレート再計算（ピン使用）")
        self.rebuild_template_btn.setToolTip("ピンで関節を補正してベース層を作り直します（手塗り・AI採用分は保持）。")
        self.rebuild_template_btn.clicked.connect(self._rebuild_template)
        layout.addWidget(self.rebuild_template_btn)

        self.ai_interpret_btn = QtWidgets.QPushButton("AIに手塗りを解釈させる")
        self.ai_interpret_btn.clicked.connect(self._ai_interpret_paint)
        layout.addWidget(self.ai_interpret_btn)

        self.focus_paint_btn = QtWidgets.QPushButton("塗った所を中心にAIで仕上げる（画像を送信）")
        self.focus_paint_btn.clicked.connect(self._run_focus)
        layout.addWidget(self.focus_paint_btn)

        self.critique_btn = QtWidgets.QPushButton("LODを評価してAI批評")
        self.critique_btn.setToolTip("Maya で選択中のメッシュ（元メッシュ以外）をLODとして評価します。")
        self.critique_btn.clicked.connect(self._critique_lod)
        layout.addWidget(self.critique_btn)

        layout.addWidget(QtWidgets.QLabel("AI提案（チェックしたものを採用）:"))
        self.suggestion_list = QtWidgets.QListWidget()
        self.suggestion_list.setMinimumHeight(110)
        layout.addWidget(self.suggestion_list)
        sug_row = QtWidgets.QHBoxLayout()
        self.accept_suggestions_btn = QtWidgets.QPushButton("選択した提案を採用")
        self.accept_suggestions_btn.clicked.connect(self._accept_suggestions)
        self.reject_suggestions_btn = QtWidgets.QPushButton("全て却下")
        self.reject_suggestions_btn.clicked.connect(self._reject_suggestions)
        sug_row.addWidget(self.accept_suggestions_btn)
        sug_row.addWidget(self.reject_suggestions_btn)
        layout.addLayout(sug_row)

        self.critique_text = QtWidgets.QPlainTextEdit()
        self.critique_text.setReadOnly(True)
        self.critique_text.setMaximumHeight(120)
        self.critique_text.setPlaceholderText("LOD評価の結果（誤差サマリ・問題点）がここに表示されます。")
        layout.addWidget(self.critique_text)

        layout.addStretch(1)
        return widget

    def _select_preset(self, preset: Mapping[str, Any]) -> None:
        self._active_preset = dict(preset)
        self.custom_label_edit.clear()
        self.landmark_imp_spin.setValue(float(preset["importance"]))

    def _current_channel(self) -> str:
        return str(self.channel_combo.currentData() or "combined")

    def _current_view_layer(self) -> str:
        return str(self.view_layer_combo.currentData() or "final")

    def _set_status(self, text: str, busy: bool = False) -> None:
        self.status_label.setText(text)
        if busy:
            QtWidgets.QApplication.processEvents()

    # ------------------------------------------------------------------
    # 重要度レイヤー管理
    # ------------------------------------------------------------------
    def _pins(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self.landmarks if int(item.get("face_id", -1)) >= 0]

    def _bump(self) -> None:
        self._rev += 1
        self._comp_cache = {}
        self._render_state = None

    def _context(self) -> Dict[str, Any]:
        """ブラシ用の隣接・重心・ミラー対応（メッシュ単位でキャッシュ）."""
        self._set_status("面グラフ・左右対応を準備中…", busy=True)
        return importance_pipeline.layer_context(self.mesh_data, self.up_axis)

    def _ensure_layers(self) -> Dict[str, Any]:
        """レイヤーが無ければテンプレート（ピン使用）から作る。旧レポートの手動上書きは手塗り差分へ移行する."""
        if self.layers is not None:
            return self.layers
        self._set_status("テンプレートから重要度のベース層を計算中…", busy=True)
        report = self.working_report or {}
        region_contract = report.get("region_contract") or None
        if region_contract and len(region_contract.get("face_region") or []) != self.face_count:
            region_contract = None
        layers, info = importance_pipeline.build_layers(
            self.mesh_data,
            self.up_axis,
            region_contract=region_contract,
            skin_deformation=(report.get("skin_analysis") or {}).get("deformation_importance"),
            pins=self._pins(),
            base_only=True,
        )
        groups: Dict[Any, List[int]] = {}
        for item in (report.get("semantic_map") or {}).get("manual_overrides") or []:
            groups.setdefault((str(item["channel"]), round(float(item["value"]), 4)), []).append(int(item["face"]))
        for (channel, value), faces in groups.items():
            layers = importance_layers.paint(layers, channel, faces, value, mode="set")
        self.layers = layers
        self._layer_info = info
        self._bump()
        template = "ヒューマノイドテンプレート" if info.get("template_used") else "領域/中立値"
        self._set_status("ベース層を計算しました（%s）。" % template)
        return layers

    def _ensure_report_for_painting(self) -> bool:
        self._ensure_layers()
        if self.working_report is None:
            self.working_report = {
                "source": self.source,
                "source_stats": {
                    "faces": self.face_count,
                    "vertices": len(self.mesh_data.get("vertices") or []),
                    "edges": int(self.mesh_data.get("edge_count", 0)),
                },
                "semantic_map": {},
                "regions": [],
            }
            self._sync_report()
        return True

    def _sync_report(self) -> None:
        """レイヤーから ``semantic_map``（legacy 形式＋combined）を作り直してレポートへ書き込む."""
        if self.layers is None or self.working_report is None:
            return
        old = self.working_report.get("semantic_map") or {}
        self.working_report["importance_layers"] = self.layers
        if getattr(self, "_layer_info", None) and "importance_info" not in self.working_report:
            self.working_report["importance_info"] = self._layer_info
        self.working_report["semantic_map"] = importance_layers.to_semantic_map(
            self.layers, old.get("region_assignments") or (), old.get("unresolved_region_ids") or ())

    def _composite_views(self) -> Dict[str, Any]:
        cache = self._comp_cache
        if "final" not in cache and self.layers is not None:
            no_user = dict(self.layers)
            no_user["user"] = {"deltas": {}, "strokes": []}
            cache["final"] = importance_layers.composite(self.layers)
            cache["no_user"] = importance_layers.composite(no_user)
            cache["base"] = self.layers["base"]
            cache["mix"] = (self.layers.get("ai") or {}).get("channel_mix") or importance_layers.DEFAULT_CHANNEL_MIX
        return cache

    def _view_values(self, channel: str, view_layer: str):
        """(face_values, is_delta) を返す。AI調整 = (ユーザ差分なし合成 - ベース), 手塗り差分 = (最終 - ユーザ差分なし)."""
        cache = self._composite_views()
        if not cache:
            return [], False

        def pick(name: str) -> List[float]:
            key = (name, channel)
            if key not in cache:
                if channel == "combined":
                    cache[key] = (
                        importance_layers.combined_map(self.layers, cache[name], cache["mix"])
                        if name == "final" else importance_layers.combined(cache[name], cache["mix"])
                    )
                else:
                    cache[key] = list(cache[name][channel])
            return cache[key]

        if view_layer == "base":
            return pick("base"), False
        if view_layer == "ai":
            return [a - b for a, b in zip(pick("no_user"), pick("base"))], True
        if view_layer == "user":
            return [a - b for a, b in zip(pick("final"), pick("no_user"))], True
        return pick("final"), False

    def _on_mode_changed(self, _index=None) -> None:
        if not hasattr(self, "canvases"):
            return
        if self.mode_tabs.currentIndex() == 0:
            mode = "landmarks"
        else:
            mode = str(self.paint_mode_combo.currentData() or "brush")
            if self.layers is None:
                try:
                    self._ensure_layers()
                except Exception as exc:
                    self._set_status("ベース層の計算に失敗しました: %s" % exc)
        radius = self.brush_radius_spin.value()
        for canvas in self.canvases.values():
            canvas.set_interaction_mode(mode, brush_radius=radius)
        self._refresh_canvases()

    def _on_paint_op_changed(self, _index=None) -> None:
        add_mode = str(self.paint_op_combo.currentData()) == "add"
        if add_mode:
            self.paint_value_spin.setRange(-1.0, 1.0)
            self.paint_value_spin.setValue(0.20)
            self.paint_value_label.setText("加算する量（±）:")
        else:
            self.paint_value_spin.setRange(0.0, 1.0)
            self.paint_value_spin.setValue(0.95)
            self.paint_value_label.setText("設定する重要度:")
        for btn, set_label, _set_val, add_label, _add_val in self._quick_buttons:
            btn.setText(add_label if add_mode else set_label)

    def _quick_value(self, index: int) -> None:
        _btn, _sl, set_val, _al, add_val = self._quick_buttons[index]
        add_mode = str(self.paint_op_combo.currentData()) == "add"
        self.paint_value_spin.setValue(add_val if add_mode else set_val)

    def _region_faces(self, face_id: int):
        """クリックした Face が属するラベル（テンプレート/領域）の全 Face。全体を覆う場合は領域→単一 Face へフォールバック."""
        labels = (self.layers or {}).get("face_labels") or []
        label = labels[face_id] if 0 <= face_id < len(labels) else ""
        if label:
            faces = [i for i, name in enumerate(labels) if name == label]
            if len(faces) < self.face_count:
                return faces, label
        face_region = ((self.working_report or {}).get("region_contract") or {}).get("face_region") or []
        if 0 <= face_id < len(face_region):
            rid = face_region[face_id]
            faces = [i for i, name in enumerate(face_region) if name == rid]
            if len(faces) < self.face_count:
                return faces, str(rid)
        return [face_id], "Face %d" % face_id

    def _on_canvas_clicked(self, view_name: str, bx: int, by: int) -> None:
        buf = self.buffers[view_name]
        face_id = landmark_utils.pick_face_at_pixel(buf, bx, by)
        if face_id < 0:
            self.status_label.setText("メッシュの背景部分です。モデル本体の上をクリックしてください。")
            return

        if self.mode_tabs.currentIndex() == 0:
            custom_text = self.custom_label_edit.text().strip()
            label = custom_text or str(self._active_preset["label"])
            category = "custom" if custom_text else str(self._active_preset["category"])
            side = "unknown" if custom_text else str(self._active_preset["side"])
            pin = {
                "pin_number": len(self.landmarks) + 1,
                "key": "" if custom_text else str(self._active_preset.get("key", "")),
                "label": label,
                "category": category,
                "side": side,
                "protection_policy": str(self._active_preset["protection_policy"]),
                "importance": float(self.landmark_imp_spin.value()),
                "view": view_name,
                "x": float(bx),
                "y": float(by),
                "face_id": face_id,
                "color": list(self._active_preset["color"]),
            }
            self.landmarks.append(pin)
            self._renumber_landmarks()
            self._refresh_all()
            self.status_label.setText(
                "ピン #%d「%s」を配置しました（Face %d）。" % (pin["pin_number"], label, face_id)
            )
            return

        # 部位全体クリックモード（ラベル単位）
        self._ensure_report_for_painting()
        faces, name = self._region_faces(face_id)
        self._push_undo()
        self._paint_faces(faces, use_falloff=False)
        self.status_label.setText(
            "部位 %s（%d Face）の %s を %s しました。" % (name, len(faces), self._channel_text(), self._value_text())
        )

    def _channel_text(self) -> str:
        return str(self.channel_combo.currentText())

    def _value_text(self) -> str:
        value = self.paint_value_spin.value()
        return ("%+.2f 加算" % value) if str(self.paint_op_combo.currentData()) == "add" else ("%.2f に設定" % value)

    def _on_canvas_painted(self, view_name: str, bx: int, by: int) -> None:
        buf = self.buffers[view_name]
        faces = landmark_utils.pick_faces_in_brush(buf, bx, by, self.brush_radius_spin.value())
        if not faces:
            return
        self._ensure_report_for_painting()
        self._paint_faces(faces)

    def _brush_world_radius(self) -> float:
        """ブラシ半径(px) → ワールド距離の近似（3面図の描画スパン 2.2 * 最大extent / 解像度）."""
        extent = self.render_frame.get("extent") or [1.0, 1.0, 1.0]
        return self.brush_radius_spin.value() * 2.2 * max(extent) / float(max(1, self.render_size))

    def _paint_faces(self, faces: Sequence[int], use_falloff: bool = True) -> bool:
        """``importance_layers.paint`` でユーザ差分レイヤーへ書き込む（ミラー / なめらか / set|add 対応）."""
        faces = [int(f) for f in faces]
        if not faces:
            return False
        layers = self._ensure_layers()
        op = str(self.paint_op_combo.currentData() or "set")
        if op == "add" and self._stroke_faces:  # ドラッグ中の同一Faceへ二重加算しない
            faces = [f for f in faces if f not in self._stroke_faces]
            if not faces:
                return False
        mirror = None
        falloff = None
        want_smooth = use_falloff and self.smooth_check.isChecked()
        if self.mirror_check.isChecked() or want_smooth:
            ctx = importance_pipeline.layer_context(self.mesh_data, self.up_axis)
            if self.mirror_check.isChecked():
                mirror = ctx["mirror_map"]
            if want_smooth:
                falloff = geometry_channels.geodesic_falloff(
                    ctx["adjacency"], ctx["centroids"], faces, 0.6 * self._brush_world_radius())
                if op == "add" and self._stroke_faces:
                    falloff = {k: v for k, v in falloff.items() if k not in self._stroke_faces}
        touched: set = set()
        # 直前に _push_undo でスナップショット済みなので、全体コピーせずその場で書き込む
        self.layers = importance_layers.paint(
            layers, self._current_channel(), faces, float(self.paint_value_spin.value()), mode=op,
            mirror_map=mirror, falloff=falloff, inplace=True, stroke_id=self._stroke_seq, touched=touched)
        if op == "add":
            self._stroke_faces.update(faces)
            self._stroke_faces.update(falloff or ())
        self._map_modified = True
        self._update_cache_faces(touched)
        self._refresh_canvases(touched=touched)
        return True

    def _update_cache_faces(self, touched: set) -> None:
        """塗った Face だけ合成キャッシュを更新する（ベース/AI 層は不変なので no_user は再計算不要）."""
        cache = self._comp_cache
        if not touched or "final" not in cache or self.layers is None:
            self._bump()
            return
        values = importance_layers.composite_faces(self.layers, touched)
        final = cache["final"]
        for ch, per_face in values.items():
            column = final.get(ch)
            picked = cache.get(("final", ch))
            for f, v in per_face.items():
                if column is not None:
                    column[f] = v
                if picked is not None:
                    picked[f] = v
        picked_combined = cache.get(("final", "combined"))
        if picked_combined is not None:
            targets = (self.layers["user"].get("targets") or {}).get("combined") or {}
            channels = list(values)
            for f in touched:
                single = {ch: [values[ch][f]] for ch in channels if f in values[ch]}
                if single:
                    key = str(f)
                    picked_combined[f] = targets[key] if key in targets else importance_layers.combined(single, cache["mix"])[0]

    def _push_undo(self) -> None:
        self._ensure_report_for_painting()
        self._stroke_faces.clear()
        if self.layers is None:
            return
        self._stroke_seq += 1
        self._undo_stack.append(self._snapshot_layers())
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)

    def _snapshot_layers(self) -> Dict[str, Any]:
        """Undo 用スナップショット。ブラシが書き換えるのは user/ai 層だけなので、
        ベース配列やラベル配列（数万要素）は共有し、可変部分だけ複製する."""
        layers = self.layers or {}
        snap = dict(layers)
        snap["user"] = deepcopy(layers.get("user") or {"deltas": {}, "strokes": []})
        snap["ai"] = deepcopy(layers.get("ai") or {})
        return snap

    def _undo(self) -> None:
        if not self._undo_stack or self.layers is None:
            self.status_label.setText("戻せる操作履歴がありません。")
            return
        self.layers = self._undo_stack.pop()
        self._map_modified = True
        self._bump()
        self._sync_report()
        self._reproject_components()
        self._refresh_canvases()
        self.status_label.setText("直前の重要度マップ編集を元に戻しました。")

    def _reproject_components(self) -> None:
        if self.working_report is None or not (self.working_report.get("semantic_map") or {}).get("channels"):
            return
        adjacency = part_workflow.fast_adjacency(self.mesh_data)
        stats = self.working_report.get("source_stats") or {}
        v_count = int(stats.get("vertices", len(self.mesh_data.get("vertices") or [])))
        e_count = int(stats.get("edges", self.mesh_data.get("edge_count", 0)))
        projected = {}
        for channel, values in self.working_report["semantic_map"]["channels"].items():
            projected[channel] = map_builder.project_faces_to_components(
                values,
                adjacency["face_vertices"],
                adjacency["face_edges"],
                vertex_count=v_count,
                edge_count=e_count,
            )
        self.working_report["semantic_map"]["component_projection"] = projected

    def _apply_to_maya_selection(self) -> None:
        if self._on_select_maya_faces is None:
            self.status_label.setText("Maya 選択連携が利用できません。")
            return
        faces = self._on_select_maya_faces()
        if not faces:
            self.status_label.setText("Maya ビューポートで対象メッシュの Face を選択してください。")
            return
        self._ensure_report_for_painting()
        self._push_undo()
        self._paint_faces(faces, use_falloff=False)
        self.status_label.setText(
            "Maya 選択中の %d Face の %s を %s しました。" % (len(faces), self._channel_text(), self._value_text())
        )

    def _preview_in_maya(self) -> None:
        if self._on_preview_overlay is None or (self.working_report is None and self.layers is None):
            self.status_label.setText("先に重要度マップを生成または編集してください。")
            return
        self._ensure_report_for_painting()
        self._sync_report()
        self._reproject_components()
        try:
            node = self._on_preview_overlay(self.working_report, self._current_channel())
            self.status_label.setText("ビューポート表示（複製）を作成しました: %s" % node)
        except Exception as exc:
            self.status_label.setText("ビューポート表示に失敗しました: %s" % exc)

    # ------------------------------------------------------------------
    # AI 連携（テンプレート再計算 / 手塗り解釈 / LOD批評）
    # ------------------------------------------------------------------
    def _rebuild_template(self) -> None:
        if self.layers is None:
            self._ensure_report_for_painting()
            self._refresh_canvases()
            return
        self._set_status("ピン（%d件）を使ってテンプレートを再計算中…" % len(self._pins()), busy=True)
        report = self.working_report or {}
        region_contract = report.get("region_contract") or None
        if region_contract and len(region_contract.get("face_region") or []) != self.face_count:
            region_contract = None
        try:
            fresh, info = importance_pipeline.build_layers(
                self.mesh_data, self.up_axis, region_contract=region_contract,
                skin_deformation=(report.get("skin_analysis") or {}).get("deformation_importance"),
                pins=self._pins(), base_only=True)
            merged = importance_pipeline.rebuild_base(self.layers, fresh)
        except Exception as exc:
            self._set_status("テンプレート再計算に失敗しました: %s" % exc)
            return
        self._push_undo()
        self.layers = merged
        self._layer_info = info
        self._map_modified = True
        self._bump()
        self._refresh_canvases()
        if info.get("template_used"):
            self._set_status("テンプレートを再計算しました（ピン%d件で関節を補正、手塗り・AI採用は保持）。" % info.get("pins", 0))
        else:
            self._set_status("人型と判定できないため領域ベースで再計算しました（%s）。" % (info.get("reason") or "非ヒューマノイド"))

    def _show_suggestions(self, suggestions: Sequence[Mapping[str, Any]]) -> None:
        self.suggestion_list.clear()
        for item_data in suggestions:
            text = "%s | %s | %+.2f | %s [%s]" % (
                item_data.get("target_label", ""), item_data.get("channel", ""), float(item_data.get("delta", 0.0)),
                item_data.get("reason", ""), item_data.get("source", ""))
            item = QtWidgets.QListWidgetItem(text)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Checked)
            item.setData(QtCore.Qt.UserRole, dict(item_data))
            item.setToolTip(str(item_data.get("reason", "")))
            self.suggestion_list.addItem(item)

    def _ai_interpret_paint(self) -> None:
        if self._on_propose_from_paint is None:
            self._set_status("AI 解釈コールバックが未接続です。")
            return
        if self.layers is None or not importance_layers.user_delta_summary(self.layers):
            self._set_status("解釈する手塗り差分がありません。先に重要度を塗ってください。")
            return
        self._ensure_report_for_painting()
        self._sync_report()
        self._set_status("手塗りの意図をAIが解釈中…", busy=True)
        try:
            result = self._on_propose_from_paint(self.working_report)
        except Exception as exc:
            self._set_status("AI解釈に失敗しました: %s" % exc)
            return
        suggestions = list((result or {}).get("suggestions") or [])
        self._show_suggestions(suggestions)
        self._set_status("手塗り解釈: %d件の提案（方式: %s）。チェックして「選択した提案を採用」を押してください。"
                         % (len(suggestions), (result or {}).get("mode", "fallback")))

    def _critique_lod(self) -> None:
        if self._on_critique_lod is None:
            self._set_status("LOD評価コールバックが未接続です。")
            return
        self._ensure_report_for_painting()
        self._sync_report()
        self._set_status("LODを評価しAIが批評中…（Maya で選択中のLODメッシュを使用）", busy=True)
        try:
            result = self._on_critique_lod(self.working_report)
        except Exception as exc:
            self.critique_text.setPlainText("LOD評価に失敗しました: %s" % exc)
            self._set_status("LOD評価に失敗しました: %s" % exc)
            return
        result = result or {}
        summary = result.get("summary") or {}
        lines = [
            "方式: %s %s" % (result.get("mode", "fallback"), result.get("reason", "")),
            "Face: %s -> %s" % (summary.get("source_faces", "?"), summary.get("lod_faces", "?")),
            "誤差(bbox対角比): 平均 %.4f / p95 %.4f / 最大 %.4f" % (
                float(summary.get("mean_error", 0.0)), float(summary.get("p95_error", 0.0)),
                float(summary.get("max_error", 0.0))),
            "悪化が大きい部位: %s" % ", ".join(str(x) for x in summary.get("worst_labels") or []),
        ]
        for issue in result.get("issues") or []:
            lines.append("- %s: %s" % (issue.get("label", ""), issue.get("problem", "")))
        self.critique_text.setPlainText("\n".join(lines))
        suggestions = list(result.get("suggestions") or [])
        self._show_suggestions(suggestions)
        self._set_status("LOD批評: %d件の提案。チェックして採用すると次回のLOD生成に反映されます。" % len(suggestions))

    def _accept_suggestions(self) -> None:
        chosen = []
        rows = []
        for row in range(self.suggestion_list.count()):
            item = self.suggestion_list.item(row)
            if item.checkState() == QtCore.Qt.Checked:
                chosen.append(item.data(QtCore.Qt.UserRole))
                rows.append(row)
        if not chosen or self.layers is None:
            self._set_status("採用する提案がチェックされていません。")
            return
        self._push_undo()
        self.layers = importance_layers.apply_suggestions(self.layers, chosen)
        self._map_modified = True
        self._bump()
        for row in reversed(rows):
            self.suggestion_list.takeItem(row)
        self._refresh_canvases()
        self._set_status("%d件の提案をAI調整層へ採用しました。" % len(chosen))

    def _reject_suggestions(self) -> None:
        self.suggestion_list.clear()
        self._set_status("提案を全て却下しました。")

    def _run_ai_with_landmarks(self) -> None:
        if self._on_run_ai is None:
            self.status_label.setText("AI 意味付けコールバックが未接続です。")
            return
        self.status_label.setText("ランドマーク（%d件）を使用してAI意味付け・重要度マップを生成中…" % len(self.landmarks))
        QtWidgets.QApplication.processEvents()
        try:
            report = self._on_run_ai(deepcopy(self.landmarks))
            if report is not None:
                previous_user = deepcopy((self.layers or {}).get("user"))
                self.working_report = deepcopy(report)
                new_layers = self.working_report.get("importance_layers")
                self.layers = (deepcopy(new_layers)
                               if new_layers and int(new_layers.get("face_count", -1)) == self.face_count else None)
                if self.layers and previous_user:
                    self.layers["user"] = previous_user
                    self._sync_report()
                self._layer_info = self.working_report.get("importance_info")
                self._undo_stack.clear()
                self._bump()
                self._map_modified = True
                self.mode_tabs.setCurrentIndex(1)
                self._refresh_all()
                ai_info = (self.working_report.get("region_contract") or {}).get("ai") or {}
                self.status_label.setText(
                    "重要度マップを生成しました（方式: %s）。必要に応じてペイントで微調整できます。"
                    % ai_info.get("mode", "unknown")
                )
        except Exception as exc:
            self.status_label.setText("AI意味付けに失敗しました: %s" % exc)

    def _run_focus(self) -> None:
        """ピンと塗りを中心に重要度を作り直す（人型判定なし）。1手戻すで元に戻せる。"""
        if self._on_run_focus is None:
            self._set_status("AI仕上げコールバックが未接続です。")
            return
        pins = self._pins()
        seeds = focus_paint.painted_seeds(self.layers)
        if not pins and not seeds:
            self._set_status("大事にしたい場所をピンか塗りで指定してください。")
            return
        try:
            layers, info = self._on_run_focus(pins, seeds, lambda text: self._set_status(text, busy=True))
            previous = self._snapshot_layers() if self.layers is not None else None
            self.layers = layers
            if previous is not None:
                self.layers["user"] = previous["user"]
            self._ensure_report_for_painting()
            if previous is not None:
                self._undo_stack.append(previous)
            self.working_report["focus_info"] = info
            self._map_modified = True
            self._bump()
            self._sync_report()
            self.mode_tabs.setCurrentIndex(1)
            self._refresh_canvases()
        except Exception as exc:
            self._set_status("AI仕上げに失敗しました: %s" % exc)
            return
        if info["mode"] == "ai":
            self._set_status("AIで仕上げました（%s）。確認: %s" % (info["model"], info["review"] or "OK"))
        else:
            self._set_status("【AI未使用】既定の広げ方で塗りました。理由: %s" % info["reason"])

    def _renumber_landmarks(self) -> None:
        for idx, item in enumerate(self.landmarks):
            item["pin_number"] = idx + 1

    def _remove_selected_landmark(self) -> None:
        row = self.landmark_list.currentRow()
        if 0 <= row < len(self.landmarks):
            self.landmarks.pop(row)
            self._renumber_landmarks()
            self._refresh_all()

    def _clear_landmarks(self) -> None:
        self.landmarks.clear()
        self._refresh_all()

    def _refresh_all(self) -> None:
        self.landmark_list.clear()
        for item in self.landmarks:
            self.landmark_list.addItem(
                "#%d %s (%s / %.2f)" % (item["pin_number"], item["label"], item["view"], item["importance"])
            )
        self._refresh_canvases()

    def _slots(self, view_name: str):
        """視点バッファの可視ピクセル表 [(slot, face, shade)] と Face→[(slot, shade)] 索引（遅延生成）."""
        if view_name not in self._view_slots:
            buf = self.buffers[view_name]
            shade = buf["shade"]
            rows = []
            index: Dict[int, List[Any]] = {}
            for slot, face in enumerate(buf["face_ids"]):
                if face < 0:
                    continue
                sh = float(shade[slot])
                rows.append((slot, face, sh))
                index.setdefault(face, []).append((slot, sh))
            self._view_slots[view_name] = rows
            self._face_slots[view_name] = index
        return self._view_slots[view_name], self._face_slots[view_name]

    @staticmethod
    def _colour_fn(is_delta: bool, scale: float):
        if is_delta:
            return lambda v: landmark_utils.diverging_rgb(v, scale)
        return landmark_utils.heatmap_rgb

    def _render_full(self, view_name: str, face_values: Sequence[float], is_delta: bool, scale: float) -> bytearray:
        size = self.render_size
        raw = bytearray(bytes(_BG_RGB) * (size * size))
        rows, _ = self._slots(view_name)
        colour = self._colour_fn(is_delta, scale)
        count = len(face_values)
        fallback = 0.0 if is_delta else 0.5
        memo: Dict[int, Any] = {}
        for slot, face, sh in rows:
            rgb = memo.get(face)
            if rgb is None:
                rgb = colour(float(face_values[face]) if face < count else fallback)
                memo[face] = rgb
            i = slot * 3
            raw[i] = int(rgb[0] * sh)
            raw[i + 1] = int(rgb[1] * sh)
            raw[i + 2] = int(rgb[2] * sh)
        return raw

    def _render_faces(self, view_name: str, raw: bytearray, faces: Iterable[int], face_values: Sequence[float],
                      is_delta: bool, scale: float) -> bool:
        """塗った Face のピクセルだけ書き換える。画面上で変化があれば True."""
        _, index = self._slots(view_name)
        colour = self._colour_fn(is_delta, scale)
        count = len(face_values)
        changed = False
        for face in faces:
            pixels = index.get(face)
            if not pixels:
                continue
            rgb = colour(float(face_values[face]) if face < count else (0.0 if is_delta else 0.5))
            for slot, sh in pixels:
                i = slot * 3
                raw[i] = int(rgb[0] * sh)
                raw[i + 1] = int(rgb[1] * sh)
                raw[i + 2] = int(rgb[2] * sh)
            changed = True
        return changed

    def _refresh_canvases(self, _index=None, touched: Optional[Iterable[int]] = None) -> None:
        """3面図を再描画する。``touched`` 指定時は表示条件が同じなら塗った Face のピクセルだけ更新する."""
        if not hasattr(self, "canvases"):
            return
        show_heatmap = self.mode_tabs.currentIndex() == 1 and self.layers is not None
        face_values: Sequence[float] = []
        is_delta = False
        scale = 0.5
        if show_heatmap:
            face_values, is_delta = self._view_values(self._current_channel(), self._current_view_layer())
            if is_delta:
                scale = max(0.25, max((abs(v) for v in face_values), default=0.0))
        self.legend_label.setText(self._LEGEND_DELTA if (show_heatmap and is_delta) else self._LEGEND_VALUE)
        state = (show_heatmap and bool(face_values), self._current_channel(), self._current_view_layer(),
                 is_delta, round(scale, 6), self.render_size)
        incremental = (touched is not None and state == self._render_state and state[0]
                       and all(v in self._view_raw for v in self.canvases))
        for view_name, canvas in self.canvases.items():
            if show_heatmap and face_values:
                if incremental:
                    raw = self._view_raw[view_name]
                    if not self._render_faces(view_name, raw, touched, face_values, is_delta, scale):
                        continue  # この視点では塗った Face が見えていない
                else:
                    raw = self._render_full(view_name, face_values, is_delta, scale)
                    self._view_raw[view_name] = raw
                canvas.set_image(_bytes_to_qimage(self.render_size, raw))
            else:
                canvas.set_image(self._base_shaded[view_name])
            if not incremental:
                markers = [m for m in self.landmarks if m.get("view") == view_name]
                canvas.set_markers(markers)
        self._render_state = state if (show_heatmap and face_values) else None

    def final_report(self) -> Optional[Dict[str, Any]]:
        """編集済みの最新レポート（importance_layers 同期・コンポーネント投影再計算済み）を返す."""
        if self.working_report is None:
            return None
        if self._map_modified:
            self._sync_report()
            self._reproject_components()
        return self.working_report


def _selected_lod_node(source: str) -> str:
    """Maya で選択中のメッシュ transform のうち元メッシュ以外の先頭を LOD として返す（Maya 専用）."""
    from maya import cmds  # lazy: only available inside Maya

    source_long = (cmds.ls(source, long=True) or [source])[0]
    for node in cmds.ls(selection=True, objectsOnly=True, long=True) or []:
        if cmds.nodeType(node) == "mesh":
            node = (cmds.listRelatives(node, parent=True, fullPath=True) or [node])[0]
        if node == source_long or not cmds.listRelatives(node, shapes=True, type="mesh", fullPath=True):
            continue
        return node
    raise ValueError("LODとして評価するメッシュ（元メッシュ以外）を Maya で選択してください。")


def open_editor(window, initial_mode: str = "landmarks") -> None:
    """AI LOD ウィンドウから 3面図ランドマーク＆重要度マップ手動修正ダイアログを開く.

    Args:
        window: AI LOD のメインウィンドウ。
        initial_mode: 初期表示タブ（``"landmarks"`` または ``"paint"``）。
    """
    source = window.workflow_map_source.currentData()
    if not source:
        window._show_error("3面図・重要度マップ編集", ValueError("先に対象メッシュを選択してください。"))
        return

    try:
        mesh_data = part_workflow.mesh_data(source)
    except Exception as exc:
        window._show_error("3面図・重要度マップ編集", exc)
        return

    existing_report = window.semantic_reports.get(source)
    up_axis = part_workflow.scene_up_axis()

    def run_ai(user_landmarks: List[Dict[str, Any]]) -> Dict[str, Any]:
        preset = window._preset_labels.get(window.semantic_preset_combo.currentText(), "custom")
        prompt = window.semantic_prompt_edit.toPlainText().strip()
        ai_settings = window._ai_settings() if hasattr(window, "_ai_settings") else {}
        return semantic_workflow.generate_semantic_map(
            transform=source,
            user_prompt=prompt,
            preset_name=preset,
            ai_settings=ai_settings,
            user_landmarks=user_landmarks,
        )

    def select_maya_faces() -> List[int]:
        return region_detector.selected_face_indices(source)

    def preview_overlay(report: Dict[str, Any], channel: str) -> str:
        return visualization.create_overlay(source, report["semantic_map"], channel)

    def _ai_settings() -> Dict[str, Any]:
        return window._ai_settings() if hasattr(window, "_ai_settings") else {}

    def propose_from_paint(report: Dict[str, Any]) -> Dict[str, Any]:
        return semantic_workflow.propose_from_paint(report, _ai_settings())

    def run_focus(pins, seeds, progress):
        # このボタンは画像送信が前提なので VLM を使う（remote の許可設定はそのまま適用される）。
        settings = dict(_ai_settings(), use_vlm=True)
        prompt = window.semantic_prompt_edit.toPlainText().strip()
        return focus_ai.run(mesh_data, pins, seeds, prompt, settings, up_axis=up_axis, progress=progress)

    def critique_lod(report: Dict[str, Any]) -> Dict[str, Any]:
        lod_node = _selected_lod_node(source)
        return semantic_workflow.critique_lod(report, lod_node, _ai_settings())

    dialog = LandmarkAndMapEditorDialog(
        source=source,
        mesh_data=mesh_data,
        report=existing_report,
        on_run_ai=run_ai,
        on_select_maya_faces=select_maya_faces,
        on_preview_overlay=preview_overlay,
        up_axis=up_axis,
        initial_mode=initial_mode,
        parent=window,
        on_propose_from_paint=propose_from_paint,
        on_critique_lod=critique_lod,
        on_run_focus=run_focus,
    )
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return

    updated = dialog.final_report()
    if updated is None:
        return
    # マップ未生成のまま塗った場合は、後段の表示が読むキーを補う。
    stats = updated.setdefault("source_stats", {})
    stats.setdefault("short_name", source.rsplit("|", 1)[-1])
    updated.setdefault("planning", {"mode": "manual_focus", "fallback_used": False, "plan": {}})
    updated.setdefault("production_intent", window.semantic_prompt_edit.toPlainText().strip())
    updated.setdefault("preset", window._preset_labels.get(window.semantic_preset_combo.currentText(), "custom"))
    window.semantic_reports[source] = updated
    if hasattr(window, "_workflow_maps"):
        try:
            from . import source_observation, workflow_state
            obs = source_observation.observe(source)
            intent = window.semantic_prompt_edit.toPlainText().strip()
            preset = window._preset_labels.get(window.semantic_preset_combo.currentText(), "custom")
            basis = workflow_state.map_basis(obs["stamp"], intent, preset, window._generation_settings())
            window._workflow_maps[source] = {"basis": basis, "source_stamp": obs["stamp"], "report": deepcopy(updated)}
        except Exception:
            if source in window._workflow_maps:
                window._workflow_maps[source]["report"] = deepcopy(updated)
    if hasattr(window, "_workflow_sync"):
        window._workflow_sync()
