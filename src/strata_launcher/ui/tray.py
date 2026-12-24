"""Tray controls use the window's existing readings and actions; no extra polling."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME

SERVING_COLOUR = "#22a447"
STOPPED_COLOUR = "#2878df"


def status_icon(colour: str) -> QIcon:
    """The launcher's play symbol on a solid, clearly coloured background, at common tray sizes."""
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        image = QPixmap(size, size)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(size / 256, size / 256)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(QRectF(14, 14, 228, 228), 54, 54)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#bfffffff"), 15, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(QRectF(52, 52, 152, 152), 135 * 16, 270 * 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(Qt.white)
        play = QPainterPath()
        play.moveTo(106, 86)
        play.lineTo(178, 128)
        play.lineTo(106, 170)
        play.closeSubpath()
        painter.drawPath(play)
        painter.end()
        icon.addPixmap(image)
    return icon


class ServerTray(QSystemTrayIcon):
    open_requested = Signal()
    start_requested = Signal()
    stop_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.icons = {True: status_icon(SERVING_COLOUR), False: status_icon(STOPPED_COLOUR)}
        self.serving = False
        self.setIcon(self.icons[False])
        self.setToolTip(f"{APP_NAME} — Stopped")
        self.menu = QMenu(parent)
        self.status = self.menu.addAction("Stopped")
        self.status.setEnabled(False)
        self.menu.addSeparator()
        self.open_action = self.menu.addAction("Open launcher")
        self.open_action.triggered.connect(self.open_requested.emit)
        self.menu.setDefaultAction(self.open_action)
        self.start_action = self.menu.addAction("Start")
        self.start_action.triggered.connect(self.start_requested.emit)
        self.stop_action = self.menu.addAction("Stop")
        self.stop_action.triggered.connect(self.stop_requested.emit)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit launcher")
        self.quit_action.triggered.connect(self.quit_requested.emit)
        self.setContextMenu(self.menu)
        self.activated.connect(self.on_activated)
        self.show()                                           # Qt registers it later if the tray starts after the app

    def available(self) -> bool:
        return self.isVisible() and self.isSystemTrayAvailable()

    def on_activated(self, reason):
        # Some Linux trays send only a single Activate, even for a double-click.
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.open_requested.emit()

    def update_status(self, serving: bool, text: str, can_start: bool, can_stop: bool, busy: bool):
        if serving != self.serving:
            self.serving = serving
            self.setIcon(self.icons[serving])
        self.status.setText(text)
        self.setToolTip(f"{APP_NAME} — {text}")
        self.start_action.setEnabled(can_start)
        self.stop_action.setEnabled(can_stop)
        self.quit_action.setEnabled(not busy)
