"""Native PySide6 overlays for 'Circle to Ask' (Screen X-Ray) and 'Guide Me' Spotlight Mode."""

from __future__ import annotations

import base64
import io
import math
import threading
import time
from typing import Any, Callable, Optional

import httpx
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

DARK_CARD_QSS = """
QWidget#card {
    background-color: rgba(24, 24, 27, 246);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 16px;
}
QLabel#title {
    color: #ECECEC;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    font-weight: 600;
}
QLabel#meta {
    color: #9B9B9B;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 11px;
}
QLabel#body {
    color: #E2E2E2;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12.5px;
}
QLineEdit {
    background-color: #2F2F2F;
    color: #ECECEC;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 10px;
    padding: 7px 10px;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12.5px;
}
QPlainTextEdit {
    background-color: #171717;
    color: #ECECEC;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
    padding: 8px;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12.5px;
}
QPushButton#chip {
    background-color: #2F2F2F;
    color: #ECECEC;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
    padding: 5px 10px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#chip:hover {
    background-color: #3D3D40;
}
QPushButton#primary {
    background-color: #ECECEC;
    color: #0D0D0D;
    border: none;
    border-radius: 12px;
    padding: 5px 12px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#primary:hover {
    background-color: #FFFFFF;
}
QPushButton#ghost {
    background-color: transparent;
    color: #9B9B9B;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
    padding: 5px 10px;
    font-size: 11.5px;
}
QPushButton#ghost:hover {
    color: #ECECEC;
    background-color: rgba(255, 255, 255, 0.07);
}
"""


def _capture_region_png_bytes(logical_rect: QRect, screen_geo: QRect, dpr: float) -> bytes:
    """Capture a physical-pixel desktop region cleanly using mss (DPI-aware)."""
    import mss
    from PIL import Image

    with mss.MSS() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        left = mon["left"] + int(round((logical_rect.left() - screen_geo.left()) * dpr))
        top = mon["top"] + int(round((logical_rect.top() - screen_geo.top()) * dpr))
        width = max(16, int(round(logical_rect.width() * dpr)))
        height = max(16, int(round(logical_rect.height() * dpr)))

        # Clamp strictly inside primary monitor bounds
        left = max(mon["left"], min(mon["left"] + mon["width"] - 16, left))
        top = max(mon["top"], min(mon["top"] + mon["height"] - 16, top))
        width = min(width, mon["left"] + mon["width"] - left)
        height = min(height, mon["top"] + mon["height"] - top)

        raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


class CircleResultPopup(QWidget):
    """Calm dark floating popup showing the prompt input and instant 'Circle to Ask' answer."""

    result_ready = Signal(dict)

    def __init__(self, api_url: str, on_close: Callable[[], None]) -> None:
        super().__init__()
        self._api_url = api_url
        self._on_close = on_close
        self._image_bytes = b""
        self._code_fix = ""
        self._anchor_rect = QRect()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_CARD_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QWidget()
        card.setObjectName("card")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        self._lbl_title = QLabel("Circle to Ask")
        self._lbl_title.setObjectName("title")
        btn_x = QPushButton("Close")
        btn_x.setObjectName("ghost")
        btn_x.clicked.connect(self._dismiss)
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()
        hdr.addWidget(btn_x)
        layout.addLayout(hdr)

        # Prompt input
        row_in = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask about this area...")
        self._input.returnPressed.connect(lambda: self._ask(self._input.text()))
        btn_ask = QPushButton("Ask")
        btn_ask.setObjectName("primary")
        btn_ask.clicked.connect(lambda: self._ask(self._input.text()))
        row_in.addWidget(self._input)
        row_in.addWidget(btn_ask)
        layout.addLayout(row_in)

        # Quick 1-click pills
        pills = QHBoxLayout()
        for label, prompt in (
            ("Explain in Hindi", "इसको आसान हिंदी में समझाओ।"),
            ("Fix Error", "इस एरर/कोड को ठीक करो और सिर्फ सही कोड दो।"),
            ("Summarize", "Summarize this clearly in 2-3 short lines."),
        ):
            b = QPushButton(label)
            b.setObjectName("chip")
            b.clicked.connect(lambda _checked=False, p=prompt: self._ask(p))
            pills.addWidget(b)
        pills.addStretch()
        layout.addLayout(pills)

        # Answer view (hidden until asked)
        self._answer_box = QPlainTextEdit()
        self._answer_box.setReadOnly(True)
        self._answer_box.setMaximumHeight(220)
        self._answer_box.hide()
        layout.addWidget(self._answer_box)

        # Action row
        self._actions_row = QWidget()
        ar = QHBoxLayout(self._actions_row)
        ar.setContentsMargins(0, 0, 0, 0)
        self._btn_copy = QPushButton("Copy")
        self._btn_copy.setObjectName("ghost")
        self._btn_copy.clicked.connect(self._copy_answer)
        self._btn_type_fix = QPushButton("Type Fix")
        self._btn_type_fix.setObjectName("primary")
        self._btn_type_fix.clicked.connect(self._type_fix)
        self._btn_type_fix.hide()
        ar.addStretch()
        ar.addWidget(self._btn_copy)
        ar.addWidget(self._btn_type_fix)
        self._actions_row.hide()
        layout.addWidget(self._actions_row)

        self.result_ready.connect(self._on_result)

    def open_for_region(self, image_bytes: bytes, anchor_rect: QRect) -> None:
        self._image_bytes = image_bytes
        self._anchor_rect = anchor_rect
        self._code_fix = ""
        self._answer_box.hide()
        self._actions_row.hide()
        self._btn_type_fix.hide()
        self._input.clear()
        self.resize(390, 128)
        self._position_near(anchor_rect)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def _position_near(self, anchor: QRect) -> None:
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        x = anchor.right() + 14
        if x + self.width() > geo.right() - 12:
            x = anchor.left() - self.width() - 14
        if x < geo.left() + 12:
            x = max(geo.left() + 12, min(geo.right() - self.width() - 12, anchor.center().x() - self.width() // 2))
        y = max(geo.top() + 12, min(geo.bottom() - self.height() - 12, anchor.top()))
        self.move(x, y)

    def _ask(self, question: str) -> None:
        q = (question or "").strip() or "Explain clearly what is shown here."
        self._input.setText(q)
        self._answer_box.setPlainText("Analyzing selection...")
        self._answer_box.show()
        self._actions_row.hide()
        self.resize(410, 260)
        self._position_near(self._anchor_rect)

        img_b64 = base64.b64encode(self._image_bytes).decode("ascii")

        def _worker() -> None:
            try:
                resp = httpx.post(
                    f"{self._api_url}/api/vision/ask",
                    json={"image_b64": img_b64, "question": q},
                    timeout=45.0,
                )
                data = resp.json() if resp.status_code == 200 else {"ok": False, "answer": "Could not analyze right now."}
            except Exception:
                data = {"ok": False, "answer": "Could not reach assistant."}
            self.result_ready.emit(data)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_result(self, data: dict[str, Any]) -> None:
        answer = str(data.get("answer", "No response.")).strip()
        self._code_fix = str(data.get("code_fix", "") or "").strip()
        self._answer_box.setPlainText(answer)
        self._answer_box.show()
        self._actions_row.show()
        self._btn_type_fix.setVisible(bool(self._code_fix))
        self.resize(420, 340)
        self._position_near(self._anchor_rect)

    def _copy_answer(self) -> None:
        text = self._code_fix or self._answer_box.toPlainText()
        QApplication.clipboard().setText(text)
        self._btn_copy.setText("Copied")
        QTimer.singleShot(1400, lambda: self._btn_copy.setText("Copy"))

    def _type_fix(self) -> None:
        fix = self._code_fix
        if not fix:
            return
        self._dismiss()

        def _send() -> None:
            time.sleep(0.25)
            try:
                httpx.post(f"{self._api_url}/api/action/type", json={"text": fix}, timeout=10.0)
            except Exception:
                pass

        threading.Thread(target=_send, daemon=True).start()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._dismiss()
            return
        super().keyPressEvent(event)

    def _dismiss(self) -> None:
        self.hide()
        self._on_close()


class CircleAskOverlay(QWidget):
    """Full-screen translucent selector allowing freehand loop OR rectangle drag ('Circle to Ask')."""

    def __init__(self, api_url: str) -> None:
        super().__init__()
        self._api_url = api_url
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._points: list[QPoint] = []
        self._selecting = False
        self._popup = CircleResultPopup(api_url, on_close=lambda: self.hide())

    def start_selection(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
        self.setGeometry(geo)
        self._points = []
        self._selecting = False
        self._popup.hide()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._selecting = True
            self._points = [event.position().toPoint()]
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self.hide()

    def mouseMoveEvent(self, event) -> None:
        if self._selecting:
            pt = event.position().toPoint()
            if not self._points or (pt - self._points[-1]).manhattanLength() >= 4:
                self._points.append(pt)
                self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._selecting:
            return
        self._selecting = False
        if len(self._points) < 2:
            self.hide()
            return

        xs = [p.x() for p in self._points]
        ys = [p.y() for p in self._points]
        local_rect = QRect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).normalized()
        if local_rect.width() < 18 or local_rect.height() < 18:
            self.hide()
            return

        global_rect = QRect(
            self.geometry().left() + local_rect.left(),
            self.geometry().top() + local_rect.top(),
            local_rect.width(),
            local_rect.height(),
        )
        screen = self.screen() or QGuiApplication.primaryScreen()
        dpr = float(screen.devicePixelRatio()) if screen else 1.0
        screen_geo = self.geometry()

        # Hide veil briefly so the cropped desktop region has zero tint
        self.hide()
        QApplication.processEvents()
        time.sleep(0.08)

        try:
            png_bytes = _capture_region_png_bytes(global_rect, screen_geo, dpr)
        except Exception:
            return
        self._popup.open_for_region(png_bytes, global_rect)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Gentle matte dark veil
        veil_path = QPainterPath()
        veil_path.addRect(QRectF(self.rect()))

        if len(self._points) >= 2:
            xs = [p.x() for p in self._points]
            ys = [p.y() for p in self._points]
            sel = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            cutout = QPainterPath()
            cutout.addRoundedRect(sel, 10.0, 10.0)
            veil_path.setFillRule(Qt.FillRule.OddEvenFill)
            veil_path.addPath(cutout)
            painter.fillPath(veil_path, QColor(0, 0, 0, 96))

            # Draw crisp warm-white freehand loop + selection box
            painter.setPen(QPen(QColor(242, 242, 240, 210), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            stroke = QPainterPath(QPointF(self._points[0]))
            for p in self._points[1:]:
                stroke.lineTo(QPointF(p))
            painter.drawPath(stroke)
        else:
            painter.fillPath(veil_path, QColor(0, 0, 0, 82))
            # Subtle top helper pill
            hint_rect = QRectF(self.width() / 2.0 - 155, 28, 310, 34)
            painter.setBrush(QColor(24, 24, 27, 238))
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            painter.drawRoundedRect(hint_rect, 17.0, 17.0)
            font = QFont("Segoe UI", 9)
            font.setWeight(QFont.Weight.Medium)
            painter.setFont(font)
            painter.setPen(QColor(238, 238, 236))
            painter.drawText(hint_rect, Qt.AlignmentFlag.AlignCenter, "Circle or drag any area  ·  Esc to cancel")


class SpotlightCoachCard(QWidget):
    """Separate clickable floating step card accompanying the click-through Spotlight ring."""

    def __init__(
        self,
        *,
        on_prev: Callable[[], None],
        on_next: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_CARD_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QWidget()
        card.setObjectName("card")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        top = QHBoxLayout()
        self._lbl_step = QLabel("Step 1 of 1")
        self._lbl_step.setObjectName("meta")
        btn_close = QPushButton("Close")
        btn_close.setObjectName("ghost")
        btn_close.clicked.connect(on_close)
        top.addWidget(self._lbl_step)
        top.addStretch()
        top.addWidget(btn_close)
        layout.addLayout(top)

        self._lbl_title = QLabel("")
        self._lbl_title.setObjectName("title")
        self._lbl_title.setWordWrap(True)
        layout.addWidget(self._lbl_title)

        self._lbl_body = QLabel("")
        self._lbl_body.setObjectName("body")
        self._lbl_body.setWordWrap(True)
        layout.addWidget(self._lbl_body)

        nav = QHBoxLayout()
        self._btn_prev = QPushButton("Back")
        self._btn_prev.setObjectName("ghost")
        self._btn_prev.clicked.connect(on_prev)
        self._btn_next = QPushButton("Next")
        self._btn_next.setObjectName("primary")
        self._btn_next.clicked.connect(on_next)
        nav.addWidget(self._btn_prev)
        nav.addStretch()
        nav.addWidget(self._btn_next)
        layout.addLayout(nav)

    def show_step(self, index: int, total: int, label: str, instruction: str, target_pt: QPoint, radius: int, screen_geo: QRect) -> None:
        self._lbl_step.setText(f"Step {index + 1} of {total}")
        self._lbl_title.setText(label)
        self._lbl_body.setText(instruction)
        self._btn_prev.setVisible(index > 0)
        self._btn_next.setText("Done" if index >= total - 1 else "Next")
        self.resize(280, 148)

        # Position cleanly beside the spotlight ring without covering the target button
        x = target_pt.x() + radius + 22
        if x + self.width() > screen_geo.right() - 12:
            x = target_pt.x() - radius - self.width() - 22
        y = target_pt.y() - self.height() // 2
        if x < screen_geo.left() + 12:
            x = max(screen_geo.left() + 12, min(screen_geo.right() - self.width() - 12, target_pt.x() - self.width() // 2))
            y = target_pt.y() + radius + 20
            if y + self.height() > screen_geo.bottom() - 12:
                y = target_pt.y() - radius - self.height() - 20
        y = max(screen_geo.top() + 12, min(screen_geo.bottom() - self.height() - 12, y))
        self.move(x, y)
        self.show()
        self.raise_()


class SpotlightOverlay(QWidget):
    """Click-through full-screen 'Guide Me' teacher spotlight with smooth breathing ring."""

    def __init__(self, on_step_changed: Optional[Callable[[str], None]] = None) -> None:
        super().__init__()
        self._on_step_changed = on_step_changed
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._steps: list[dict[str, Any]] = []
        self._index = 0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

        self._coach = SpotlightCoachCard(
            on_prev=self.prev_step,
            on_next=self.next_step,
            on_close=self.stop_guide,
        )

    def start_guide(self, steps: list[dict[str, Any]]) -> None:
        if not steps:
            return
        screen = QGuiApplication.primaryScreen()
        geo = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
        self.setGeometry(geo)
        self._steps = steps
        self._index = 0
        self._phase = 0.0
        self.show()
        self._timer.start()
        self._sync_coach()

    def next_step(self) -> None:
        if not self._steps:
            return
        if self._index >= len(self._steps) - 1:
            self.stop_guide()
            return
        self._index += 1
        self._sync_coach()

    def prev_step(self) -> None:
        if self._index > 0:
            self._index -= 1
            self._sync_coach()

    def stop_guide(self) -> None:
        self._timer.stop()
        self._steps = []
        self._coach.hide()
        self.hide()

    def _current_target(self) -> tuple[QPointF, float]:
        step = self._steps[self._index]
        nx = float(step.get("x", 500))
        ny = float(step.get("y", 500))
        radius = float(step.get("radius", 42))
        px = (nx / 1000.0) * max(1, self.width() - 1)
        py = (ny / 1000.0) * max(1, self.height() - 1)
        return QPointF(px, py), radius

    def _sync_coach(self) -> None:
        if not self._steps:
            return
        step = self._steps[self._index]
        local_pt, radius = self._current_target()
        global_pt = QPoint(self.geometry().left() + int(local_pt.x()), self.geometry().top() + int(local_pt.y()))
        self._coach.show_step(
            self._index,
            len(self._steps),
            str(step.get("label", "Look here")),
            str(step.get("instruction", "")),
            global_pt,
            int(radius),
            self.geometry(),
        )
        if self._on_step_changed is not None:
            self._on_step_changed(str(step.get("instruction") or step.get("label") or ""))
        self.update()

    def _tick(self) -> None:
        self._phase += 0.016
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._steps:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        center, base_r = self._current_target()
        breathe = math.sin(self._phase * 3.8) * 4.5
        hole_r = base_r + breathe * 0.4

        # Matte dimmed backdrop with circular spotlight punch-out
        path = QPainterPath()
        path.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addEllipse(center, hole_r, hole_r)
        path.setFillRule(Qt.FillRule.OddEvenFill)
        path.addPath(hole)
        painter.fillPath(path, QColor(0, 0, 0, 128))

        # Crisp breathing outer halo + primary ring
        outer_r = hole_r + 8.0 + breathe
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(244, 244, 241, 80), 1.8))
        painter.drawEllipse(center, outer_r, outer_r)

        painter.setPen(QPen(QColor(244, 244, 241, 240), 2.6))
        painter.drawEllipse(center, hole_r, hole_r)


class GuidePromptBar(QWidget):
    """Tiny floating input bar to trigger 'Guide Me' directly from the Companion Dot."""

    def __init__(self, on_submit: Callable[[str], None]) -> None:
        super().__init__()
        self._on_submit = on_submit
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_CARD_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QWidget()
        card.setObjectName("card")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        lbl = QLabel("Guide Me — what do you want to find?")
        lbl.setObjectName("title")
        layout.addWidget(lbl)

        row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("e.g. Where is Dark mode or Export?")
        self._input.returnPressed.connect(self._go)
        btn = QPushButton("Show")
        btn.setObjectName("primary")
        btn.clicked.connect(self._go)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.hide)
        row.addWidget(self._input)
        row.addWidget(btn)
        row.addWidget(cancel)
        layout.addLayout(row)

    def open_near(self, anchor: QRect) -> None:
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        self.resize(390, 92)
        x = max(geo.left() + 12, min(geo.right() - self.width() - 12, anchor.right() - self.width()))
        y = max(geo.top() + 12, anchor.top() - self.height() - 10)
        self.move(x, y)
        self._input.clear()
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def _go(self) -> None:
        q = self._input.text().strip()
        self.hide()
        if q:
            self._on_submit(q)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)


class ClickRippleOverlay(QWidget):
    """Click-through expanding silky ring at exact desktop coordinates when AI clicks."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._size = 96
        self.resize(self._size, self._size)
        self._progress = 1.0
        self._accent = QColor(124, 92, 252)
        self._double_ring = False
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)
        self._started_at = 0.0
        self._duration = 0.56

    def trigger(
        self,
        x: float,
        y: float,
        *,
        normalized: bool = True,
        button: str = "left",
        accent_hex: str = "#9B87F5",
    ) -> None:
        screen = QGuiApplication.primaryScreen()
        geo = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
        if normalized:
            lx = geo.left() + (max(0.0, min(1000.0, float(x))) / 1000.0) * geo.width()
            ly = geo.top() + (max(0.0, min(1000.0, float(y))) / 1000.0) * geo.height()
        else:
            dpr = screen.devicePixelRatio() if screen else 1.0
            lx = float(x) / max(1.0, dpr)
            ly = float(y) / max(1.0, dpr)

        self._accent = QColor(accent_hex) if QColor.isValidColor(accent_hex) else QColor(155, 135, 245)
        self._double_ring = (button == "right")
        self.move(int(round(lx - self._size / 2.0)), int(round(ly - self._size / 2.0)))
        self._started_at = time.monotonic()
        self._progress = 0.0
        if not self.isVisible():
            self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _step(self) -> None:
        elapsed = time.monotonic() - self._started_at
        self._progress = min(1.0, elapsed / self._duration)
        if self._progress >= 1.0:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, _event) -> None:
        if self._progress >= 1.0:
            return
        p = self._progress
        ease = 1.0 - (1.0 - p) ** 3
        cx = self._size / 2.0
        cy = self._size / 2.0

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Outer expanding ring
        alpha = int((1.0 - p) * 230)
        col = QColor(self._accent)
        col.setAlpha(alpha)
        radius = 8.0 + ease * 34.0
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(col, 3.0 * (1.0 - p * 0.6)))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

        # Optional soft second echo ring
        if p > 0.12 or self._double_ring:
            p2 = max(0.0, (p - 0.12) / 0.88)
            ease2 = 1.0 - (1.0 - p2) ** 3
            col2 = QColor(255, 255, 255, int((1.0 - p2) * 165))
            r2 = 5.0 + ease2 * 24.0
            painter.setPen(QPen(col2, 1.8))
            painter.drawEllipse(QPointF(cx, cy), r2, r2)

        # Center pinpoint flash
        if p < 0.35:
            da = int((1.0 - p / 0.35) * 230)
            dot_col = QColor(255, 255, 255, da)
            painter.setBrush(dot_col)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), 4.5 * (1.0 - p), 4.5 * (1.0 - p))
