import sys
import os
import json
from pathlib import Path

# Suppress FFmpeg and Qt multimedia console warnings before any Qt imports
os.environ["QT_LOGGING_RULES"] = "qt.multimedia.*=false;qt.multimedia.ffmpeg.*=false;*.debug=false;*.info=false;*.warning=false"
os.environ["AV_LOG_LEVEL"] = "quiet"

from PyQt6.QtCore import Qt, QUrl, QEvent, QTimer, QPoint, QSize, QSizeF, pyqtSignal, QRectF
from PyQt6.QtGui import QPixmap, QColor, QPalette, QMouseEvent, QCursor, QPainter, QMovie, QPainterPath, QRegion
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QPushButton, QFileDialog, QStackedWidget, QSizePolicy,
    QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QSlider,
    QFrame
)
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem

CONFIG_DIR = Path.home() / ".config" / "vantage_viewer"
CONFIG_FILE = CONFIG_DIR / "config.json"

IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp', '.avif', '.heic', '.heif', '.tiff', '.tif', '.ico'}
VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.webm', '.avi', '.mov', '.ogg'}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

class JumpSlider(QSlider):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.sliderPressed.emit()
            self.update_value_from_pos(event.position().x())
            
    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton:
            event.accept()
            self.update_value_from_pos(event.position().x())
            
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.update_value_from_pos(event.position().x())
            self.sliderReleased.emit()

    def update_value_from_pos(self, x):
        val = self.minimum() + ((self.maximum() - self.minimum()) * x) / self.width()
        val = max(self.minimum(), min(self.maximum(), int(val)))
        self.setValue(val)
        self.sliderMoved.emit(val)

class PlaybackControlWidget(QWidget):
    play_pause_clicked = pyqtSignal()
    slider_moved = pyqtSignal(int)
    slider_pressed = pyqtSignal()
    slider_released = pyqtSignal(int)
    mute_clicked = pyqtSignal()
    volume_moved = pyqtSignal(int)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            QWidget {
                background-color: rgba(0, 0, 0, 150);
                border-radius: 12px;
            }
            QPushButton {
                background-color: transparent;
                color: white;
                font-size: 30px;
                border: none;
                padding: 6px;
            }
            QPushButton:hover {
                color: #ddd;
            }
            QSlider::groove:horizontal {
                border-radius: 3px;
                height: 6px;
                margin: 0px;
                background-color: rgba(255, 255, 255, 50);
            }
            QSlider::handle:horizontal {
                background-color: white;
                border: none;
                height: 24px;
                width: 24px;
                margin: -9px 0;
                border-radius: 12px;
            }
            QSlider::sub-page:horizontal {
                background-color: rgba(255, 255, 255, 200);
                border-radius: 3px;
            }
        """)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(18)
        
        self.play_btn = QPushButton("⏸")
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self.play_pause_clicked.emit)
        
        self.slider = JumpSlider(Qt.Orientation.Horizontal)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.sliderMoved.connect(self.slider_moved.emit)
        
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.play_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        
        self.is_dragging = False
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderReleased.connect(self._on_slider_released)
        
        self.mute_btn = QPushButton("🔇")
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.clicked.connect(self.mute_clicked.emit)
        self.mute_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        
        self.volume_slider = JumpSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(0)
        self.volume_slider.setFixedWidth(80)
        self.volume_slider.sliderMoved.connect(self.volume_moved.emit)
        
        layout.addWidget(self.play_btn)
        layout.addWidget(self.slider)
        layout.addWidget(self.mute_btn)
        layout.addWidget(self.volume_slider)
        
        self.setFixedWidth(550)
        self.setFixedHeight(72)
        
    def _on_slider_pressed(self):
        self.is_dragging = True
        self.slider_pressed.emit()
        
    def _on_slider_released(self):
        self.is_dragging = False
        self.slider_released.emit(self.slider.value())

    def set_playing(self, is_playing):
        self.play_btn.setText("⏸" if is_playing else "▶")
        
    def set_range(self, minimum, maximum):
        self.slider.setRange(minimum, maximum)
        
    def set_position(self, pos):
        if not self.is_dragging:
            self.slider.blockSignals(True)
            self.slider.setValue(pos)
            self.slider.blockSignals(False)

    def set_muted(self, is_muted):
        self.mute_btn.setText("🔇" if is_muted else "🔊")
        
    def set_volume(self, volume):
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(volume)
        self.volume_slider.blockSignals(False)

class Config:
    def __init__(self):
        self.sort_by = "name" # name, date, filetype
        self.load()
    
    def load(self):
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, 'r') as f:
                    data = json.load(f)
                    self.sort_by = data.get("sort_by", "name")
            except Exception as e:
                pass
                
    def save(self):
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            with open(CONFIG_FILE, 'w') as f:
                json.dump({"sort_by": self.sort_by}, f)
        except Exception as e:
            pass

class UnifiedGraphicsView(QGraphicsView):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setStyleSheet("background-color: transparent;")
        
        self.pixmap_item = QGraphicsPixmapItem()
        self.pixmap_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        
        self.video_item = QGraphicsVideoItem()
        self.video_item.nativeSizeChanged.connect(self.on_video_size_changed)
        
        self.scene.addItem(self.pixmap_item)
        self.scene.addItem(self.video_item)
        
        self.movie = QMovie()
        self.movie.setCacheMode(QMovie.CacheMode.CacheAll)
        self.movie.frameChanged.connect(self.on_movie_frame_changed)
        
        self.setMouseTracking(True)
        self.current_item = None
        self.base_scale = 1.0

    def on_movie_frame_changed(self, frameNumber):
        if self.current_item == self.pixmap_item:
            self.pixmap_item.setPixmap(self.movie.currentPixmap())
            if hasattr(self.main_window, 'controls'):
                frames = self.movie.frameCount()
                if frames > 0:
                    self.main_window.controls.set_range(0, frames - 1)
                self.main_window.controls.set_position(frameNumber)

    def on_video_size_changed(self, size: QSizeF):
        if self.current_item == self.video_item and size.isValid() and size.width() > 0:
            self.video_item.setSize(size)
            self.fit_to_window(size.width(), size.height())

    def paintEvent(self, event):
        super().paintEvent(event)
        
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        
        path = QPainterPath()
        path.addRect(QRectF(self.rect()))
        
        inner_path = QPainterPath()
        inner_path.addRoundedRect(QRectF(self.rect()), 24, 24)
        
        path = path.subtracted(inner_path)
        painter.fillPath(path, Qt.GlobalColor.transparent)

    def wheelEvent(self, event):
        if not self.current_item:
            return
            
        zoom_in_factor = 1.15
        zoom_out_factor = 1.0 / zoom_in_factor
        
        if event.angleDelta().y() > 0:
            factor = zoom_in_factor
        else:
            factor = zoom_out_factor
            
        current_scale = self.transform().m11()
        if current_scale * factor < self.base_scale * 0.1:
            factor = (self.base_scale * 0.1) / current_scale
        if current_scale * factor > self.base_scale * 50.0:
            factor = (self.base_scale * 50.0) / current_scale
            
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.main_window.close()
            return
            
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            margin = 16
            edge = Qt.Edge(0)
            if pos.x() < margin: edge |= Qt.Edge.LeftEdge
            if pos.x() > self.width() - margin: edge |= Qt.Edge.RightEdge
            if pos.y() < margin: edge |= Qt.Edge.TopEdge
            if pos.y() > self.height() - margin: edge |= Qt.Edge.BottomEdge
            
            if edge != Qt.Edge(0) and self.window().windowHandle():
                self.window().windowHandle().startSystemResize(edge)
                return
                
            self.click_start_pos = event.globalPosition().toPoint()
            
            self.in_titlebar_drag = (pos.y() < 60)
            
            if self.in_titlebar_drag:
                self.setDragMode(QGraphicsView.DragMode.NoDrag)
                event.accept()
                return
            else:
                current_scale = self.transform().m11()
                if current_scale > self.base_scale * 1.05:
                    self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
                else:
                    self.setDragMode(QGraphicsView.DragMode.NoDrag)
                    
            super().mousePressEvent(event)
        elif event.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton, Qt.MouseButton.ExtraButton1, Qt.MouseButton.ExtraButton2):
            event.accept()
            return
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        margin = 16
        edge = Qt.Edge(0)
        
        if pos.x() < margin: edge |= Qt.Edge.LeftEdge
        if pos.x() > self.width() - margin: edge |= Qt.Edge.RightEdge
        if pos.y() < margin: edge |= Qt.Edge.TopEdge
        if pos.y() > self.height() - margin: edge |= Qt.Edge.BottomEdge
        
        if edge == Qt.Edge.TopEdge or edge == Qt.Edge.BottomEdge:
            self.viewport().setCursor(Qt.CursorShape.SizeVerCursor)
        elif edge == Qt.Edge.LeftEdge or edge == Qt.Edge.RightEdge:
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
        elif edge == (Qt.Edge.TopEdge | Qt.Edge.LeftEdge) or edge == (Qt.Edge.BottomEdge | Qt.Edge.RightEdge):
            self.viewport().setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif edge == (Qt.Edge.TopEdge | Qt.Edge.RightEdge) or edge == (Qt.Edge.BottomEdge | Qt.Edge.LeftEdge):
            self.viewport().setCursor(Qt.CursorShape.SizeBDiagCursor)
        else:
            self.viewport().unsetCursor()

        if getattr(self, 'in_titlebar_drag', False) and event.buttons() == Qt.MouseButton.LeftButton:
            window = self.main_window.windowHandle()
            if window:
                window.startSystemMove()
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            w = self.width()
            
            # Double click in the middle of the top 60px to toggle maximize
            if pos.y() < 60 and w * 0.30 <= pos.x() <= w * 0.70:
                if self.main_window.isFullScreen():
                    self.main_window.showNormal()
                else:
                    self.main_window.showFullScreen()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            release_pos = event.globalPosition().toPoint()
            
            is_click = False
            if hasattr(self, 'click_start_pos'):
                distance = (release_pos - self.click_start_pos).manhattanLength()
                if distance < 5:
                    is_click = True
                del self.click_start_pos
                
            if self.dragMode() == QGraphicsView.DragMode.ScrollHandDrag:
                self.setDragMode(QGraphicsView.DragMode.NoDrag)
                
            if hasattr(self, 'in_titlebar_drag'):
                del self.in_titlebar_drag
                
            if is_click:
                self.handle_zone_click(event.position().toPoint())
                
        elif event.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ExtraButton1):
            self.main_window.prev_file()
            event.accept()
            return
        elif event.button() in (Qt.MouseButton.ForwardButton, Qt.MouseButton.ExtraButton2):
            self.main_window.next_file()
            event.accept()
            return
            
        super().mouseReleaseEvent(event)

    def handle_zone_click(self, pos):
        w = self.width()
        h = self.height()
        
        # Top Zone (Fixed 60px)
        if pos.y() < 60:
            if pos.x() > w * 0.70:
                self.main_window.close()
                
        # Bottom Zone (Fixed 60px)
        elif pos.y() > h - 60:
            if pos.x() < w * 0.30:
                self.main_window.toggle_sort()
        
        # Content Zone
        else:
            if not self.main_window.playlist: return
            
            if pos.x() < w * 0.30:
                self.main_window.prev_file()
            elif pos.x() > w * 0.70:
                self.main_window.next_file()
            else:
                ext = self.main_window.playlist[self.main_window.current_index].suffix.lower()
                if ext in VIDEO_EXTENSIONS or ext in ('.gif', '.webp'):
                    self.main_window.toggle_playback()

    def fit_to_window(self, item_width, item_height):
        if item_width == 0 or item_height == 0:
            return
        w_ratio = self.width() / item_width
        h_ratio = self.height() / item_height
        self.base_scale = min(w_ratio, h_ratio)
        self.resetTransform()
        self.scale(self.base_scale, self.base_scale)
        self.scene.setSceneRect(0, 0, item_width, item_height)
        self.centerOn(item_width / 2, item_height / 2)

    def show_image(self, file_path):
        self.video_item.hide()
        self.movie.stop()
        
        if file_path.lower().endswith(('.gif', '.webp')):
            self.movie.setFileName(file_path)
            self.movie.jumpToFrame(0)
            first_frame = self.movie.currentPixmap()
            self.pixmap_item.setPixmap(first_frame)
            self.movie.start()
        else:
            first_frame = QPixmap(file_path)
            self.pixmap_item.setPixmap(first_frame)
            
        self.pixmap_item.show()
        self.current_item = self.pixmap_item
        
        if not first_frame.isNull():
            self.fit_to_window(first_frame.width(), first_frame.height())

    def show_video(self):
        self.pixmap_item.hide()
        self.video_item.show()
        self.current_item = self.video_item
        size = self.video_item.nativeSize()
        if size.isValid() and size.width() > 0:
            self.video_item.setSize(size)
            self.fit_to_window(size.width(), size.height())
        
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.current_item == self.pixmap_item and not self.pixmap_item.pixmap().isNull():
            self.fit_to_window(self.pixmap_item.pixmap().width(), self.pixmap_item.pixmap().height())
        elif self.current_item == self.video_item:
            size = self.video_item.nativeSize()
            if size.isValid() and size.width() > 0:
                self.fit_to_window(size.width(), size.height())

class MediaViewer(QWidget):
    def __init__(self, initial_file=None):
        super().__init__()
        self.config = Config()
        self.current_folder = None
        self.playlist = []
        self.current_index = -1
        
        self.init_ui()
        self.setup_media_players()
        
        if initial_file:
            self.load_directory(initial_file)
        else:
            QTimer.singleShot(0, self.open_file_dialog)

    def init_ui(self):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(1024, 768)
        self.setMinimumSize(400, 300)
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        self.container = QWidget(self)
        self.container.setObjectName("MainContainer")
        self.container.setStyleSheet("""
            QWidget#MainContainer {
                background-color: #121212;
                border-radius: 24px;
                border: 1px solid #333333;
            }
        """)
        container_layout = QVBoxLayout(self.container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        
        self.view = UnifiedGraphicsView(self)
        container_layout.addWidget(self.view)
        
        self.layout.addWidget(self.container)
        
        # Titlebar overlay (transparent to clicks so UnifiedGraphicsView can handle them)
        self.titlebar_bg = QWidget(self)
        self.titlebar_bg.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.titlebar_bg.setStyleSheet("background-color: rgba(255, 255, 255, 25); border-top-left-radius: 24px; border-top-right-radius: 24px;")
        
        self.close_label = QLabel("✕", self)
        self.close_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.close_label.setStyleSheet("color: white; font-weight: bold; font-size: 24px;")
        
        self.filter_label = QLabel(self.get_sort_text(), self)
        self.filter_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.filter_label.setStyleSheet("color: rgba(255, 255, 255, 128); font-size: 16px; font-weight: bold;")
        
        self.title_widget = QWidget(self)
        self.title_widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_layout = QHBoxLayout(self.title_widget)
        title_layout.setContentsMargins(0, 0, 0, 0)
        line1 = QFrame()
        line1.setFixedHeight(1)
        line1.setStyleSheet("background-color: rgba(255, 255, 255, 64);")
        title_label = QLabel("VANTAGE")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setStyleSheet("color: rgba(255, 255, 255, 64); font-weight: bold; letter-spacing: 2px;")
        line2 = QFrame()
        line2.setFixedHeight(1)
        line2.setStyleSheet("background-color: rgba(255, 255, 255, 64);")
        title_layout.addWidget(line1)
        title_layout.addWidget(title_label)
        title_layout.addWidget(line2)
        
        self.prev_icon = QLabel("❮", self)
        self.prev_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.prev_icon.setStyleSheet("color: rgba(255, 255, 255, 64); font-size: 32px;")
        
        self.next_icon = QLabel("❯", self)
        self.next_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.next_icon.setStyleSheet("color: rgba(255, 255, 255, 64); font-size: 32px;")
        
        self.osd_label = QLabel(self)
        self.osd_label.setStyleSheet("color: rgba(255, 255, 255, 128); font-size: 16px; font-weight: bold;")
        self.osd_label.hide()
        
        self.filename_label = QLabel(self)
        self.filename_label.setStyleSheet("color: rgba(255, 255, 255, 128); font-size: 14px; font-weight: bold;")
        self.filename_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.filename_label.hide()
        
        self.controls = PlaybackControlWidget(self)
        self.controls.hide()
        self.controls.play_pause_clicked.connect(self.toggle_playback)
        self.controls.slider_moved.connect(self.seek_media)
        self.controls.slider_pressed.connect(self.on_slider_pressed)
        self.controls.slider_released.connect(self.on_slider_released)
        self.controls.mute_clicked.connect(self.toggle_mute)
        self.controls.volume_moved.connect(self.set_volume)

        self.osd_timer = QTimer(self)
        self.osd_timer.setInterval(2000)
        self.osd_timer.timeout.connect(self.osd_label.hide)

    def setup_media_players(self):
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.audio_output.setMuted(True)
        self.audio_output.setVolume(0.0)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoOutput(self.view.video_item)
        self.media_player.mediaStatusChanged.connect(self.check_video_status)
        self.media_player.positionChanged.connect(self.controls.set_position)
        self.media_player.durationChanged.connect(lambda d: self.controls.set_range(0, d))
        self.view.movie.frameChanged.connect(self.controls.set_position)
        self.view.movie.updated.connect(lambda r: self.controls.set_range(0, self.view.movie.frameCount()))
        
    def check_video_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.media_player.setPosition(0)
            self.media_player.play()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        margin = 16
        
        titlebar_height = 60
        self.titlebar_bg.setGeometry(0, 0, self.width(), titlebar_height)
        
        w = self.width()
        h = self.height()
        
        self.close_label.adjustSize()
        self.close_label.move(w - self.close_label.width() - margin, (titlebar_height - self.close_label.height()) // 2)
        
        self.filter_label.adjustSize()
        self.filter_label.move(margin, h - self.filter_label.height() - margin)
        
        self.title_widget.setGeometry(int(w * 0.30), 0, int(w * 0.40), titlebar_height)
        
        self.prev_icon.adjustSize()
        self.prev_icon.move(margin, (h - self.prev_icon.height()) // 2)
        
        self.next_icon.adjustSize()
        self.next_icon.move(w - self.next_icon.width() - margin, (h - self.next_icon.height()) // 2)
        
        # Position OSD in the center of the screen
        self.osd_label.move((w - self.osd_label.width()) // 2, (h - self.osd_label.height()) // 2)
        
        if hasattr(self, 'filename_label') and self.filename_label.isVisible():
            if hasattr(self, 'current_filename'):
                max_w = int(w * 0.30) - margin * 2
                metrics = self.filename_label.fontMetrics()
                elided = metrics.elidedText(self.current_filename, Qt.TextElideMode.ElideRight, max_w)
                self.filename_label.setText(elided)
                self.filename_label.adjustSize()
            self.filename_label.move(margin, (titlebar_height - self.filename_label.height()) // 2)
            
        if hasattr(self, 'controls') and self.controls.isVisible():
            self.controls.move(self.width() - self.controls.width() - margin, self.height() - self.controls.height() - margin)

    def open_file_dialog(self):
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Open Media", "", "Media Files (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.avif *.heic *.heif *.tiff *.tif *.ico *.mp4 *.mkv *.webm *.avi *.mov *.ogg)"
        )
        if file_name:
            self.load_directory(file_name)
        else:
            sys.exit(0)

    def load_directory(self, file_path):
        path = Path(file_path).resolve()
        if not path.exists():
            return
            
        if path.is_file():
            self.current_folder = path.parent
            target_file = path
        else:
            self.current_folder = path
            target_file = None
            
        self.refresh_playlist()
        
        if target_file and target_file in self.playlist:
            self.current_index = self.playlist.index(target_file)
        elif self.playlist:
            self.current_index = 0
            
        self.play_current()

    def refresh_playlist(self):
        if not self.current_folder: return
        
        files = [p for p in self.current_folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS]
        
        if self.config.sort_by == "name":
            self.playlist = sorted(files, key=lambda p: p.name.lower())
        elif self.config.sort_by == "date":
            self.playlist = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)
        elif self.config.sort_by == "filetype":
            self.playlist = sorted(files, key=lambda p: (p.suffix.lower(), p.name.lower()))

    def toggle_mute(self):
        is_muted = not self.audio_output.isMuted()
        self.audio_output.setMuted(is_muted)
        self.controls.set_muted(is_muted)
        if is_muted:
            self.controls.set_volume(0)
        else:
            vol = int(self.audio_output.volume() * 100)
            if vol == 0:
                self.audio_output.setVolume(0.5)
                vol = 50
            self.controls.set_volume(vol)

    def set_volume(self, vol):
        self.audio_output.setVolume(vol / 100.0)
        if vol > 0 and self.audio_output.isMuted():
            self.audio_output.setMuted(False)
            self.controls.set_muted(False)
        elif vol == 0 and not self.audio_output.isMuted():
            self.audio_output.setMuted(True)
            self.controls.set_muted(True)

    def toggle_playback(self):
        if not self.playlist: return
        file_path = self.playlist[self.current_index]
        ext = file_path.suffix.lower()
        if ext in VIDEO_EXTENSIONS:
            if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.media_player.pause()
                self.controls.set_playing(False)
            else:
                self.media_player.play()
                self.controls.set_playing(True)
        elif ext in ('.gif', '.webp'):
            if self.view.movie.state() == QMovie.MovieState.Running:
                self.view.movie.setPaused(True)
                self.controls.set_playing(False)
            else:
                self.view.movie.setPaused(False)
                self.controls.set_playing(True)

    def seek_media(self, pos):
        if not self.playlist: return
        self.pending_seek_pos = pos
        if not hasattr(self, 'seek_timer'):
            self.seek_timer = QTimer(self)
            self.seek_timer.setSingleShot(True)
            self.seek_timer.setInterval(150)
            self.seek_timer.timeout.connect(self._perform_seek)
            
        if not self.seek_timer.isActive():
            self.seek_timer.start()

    def _perform_seek(self):
        if not hasattr(self, 'pending_seek_pos'): return
        pos = self.pending_seek_pos
        file_path = self.playlist[self.current_index]
        ext = file_path.suffix.lower()
        if ext in VIDEO_EXTENSIONS:
            self.media_player.setPosition(pos)
        elif ext in ('.gif', '.webp'):
            self.view.movie.jumpToFrame(pos)

    def on_slider_pressed(self):
        if not self.playlist: return
        self.was_playing = False
        file_path = self.playlist[self.current_index]
        ext = file_path.suffix.lower()
        if ext in VIDEO_EXTENSIONS:
            if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.was_playing = True
                self.media_player.pause()
                self.controls.set_playing(False)
        elif ext in ('.gif', '.webp'):
            if self.view.movie.state() == QMovie.MovieState.Running:
                self.was_playing = True
                self.view.movie.setPaused(True)
                self.controls.set_playing(False)

    def on_slider_released(self, pos):
        if not self.playlist: return
        
        if hasattr(self, 'seek_timer'):
            self.seek_timer.stop()
        self.pending_seek_pos = pos
        self._perform_seek()
        
        if getattr(self, 'was_playing', False):
            file_path = self.playlist[self.current_index]
            ext = file_path.suffix.lower()
            if ext in VIDEO_EXTENSIONS:
                self.media_player.play()
                self.controls.set_playing(True)
            elif ext in ('.gif', '.webp'):
                self.view.movie.setPaused(False)
                self.controls.set_playing(True)

    def play_current(self):
        if not self.playlist or self.current_index < 0 or self.current_index >= len(self.playlist):
            self.view.pixmap_item.hide()
            self.view.video_item.hide()
            return
            
        file_path = self.playlist[self.current_index]
        
        # Update and position the filename label
        self.current_filename = file_path.name
        margin = 16
        max_w = int(self.width() * 0.30) - margin * 2
        metrics = self.filename_label.fontMetrics()
        elided = metrics.elidedText(self.current_filename, Qt.TextElideMode.ElideRight, max_w)
        self.filename_label.setText(elided)
        self.filename_label.adjustSize()
        self.filename_label.show()
        self.filename_label.move(margin, (60 - self.filename_label.height()) // 2)
        
        ext = file_path.suffix.lower()
        
        if ext in IMAGE_EXTENSIONS:
            self.media_player.stop()
            self.view.show_image(str(file_path))
            if ext in ('.gif', '.webp'):
                self.controls.set_playing(True)
                self.controls.show()
                self.controls.move(self.width() - self.controls.width() - margin, self.height() - self.controls.height() - margin)
            else:
                self.controls.hide()
            
        elif ext in VIDEO_EXTENSIONS:
            self.view.show_video()
            self.media_player.setSource(QUrl.fromLocalFile(str(file_path)))
            self.media_player.play()
            self.controls.set_playing(True)
            self.controls.show()
            self.controls.move(self.width() - self.controls.width() - margin, self.height() - self.controls.height() - margin)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif event.key() == Qt.Key.Key_Right:
            self.next_file()
        elif event.key() == Qt.Key.Key_Left:
            self.prev_file()
        elif event.key() == Qt.Key.Key_Space:
            if self.view.current_item == self.view.video_item:
                if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                    self.media_player.pause()
                else:
                    self.media_player.play()
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_current_file()
                    
    def delete_current_file(self):
        if not self.playlist or self.current_index < 0 or self.current_index >= len(self.playlist):
            return
            
        file_path = self.playlist[self.current_index]
        self.media_player.stop()
        self.view.movie.stop()
        
        try:
            file_path.unlink()
        except Exception as e:
            self.osd_label.setText("Failed to delete file")
            self.osd_label.adjustSize()
            self.osd_label.move((self.width() - self.osd_label.width()) // 2, (self.height() - self.osd_label.height()) // 2)
            self.osd_label.show()
            self.osd_timer.start(2000)
            print(f"Delete failed: {e}")
            return
            
        self.osd_label.setText("File deleted")
        self.osd_label.adjustSize()
        self.osd_label.move((self.width() - self.osd_label.width()) // 2, (self.height() - self.osd_label.height()) // 2)
        self.osd_label.show()
        self.osd_timer.start(2000)
            
        self.playlist.pop(self.current_index)
        
        if not self.playlist:
            self.view.pixmap_item.hide()
            self.view.video_item.hide()
            if hasattr(self, 'filename_label'):
                self.filename_label.hide()
            if hasattr(self, 'controls'):
                self.controls.hide()
            return
            
        if self.current_index >= len(self.playlist):
            self.current_index = len(self.playlist) - 1
            
        self.play_current()

    def next_file(self):
        if not self.playlist: return
        self.current_index = (self.current_index + 1) % len(self.playlist)
        self.play_current()
        
    def prev_file(self):
        if not self.playlist: return
        self.current_index = (self.current_index - 1) % len(self.playlist)
        self.play_current()
        
    def get_sort_text(self):
        mapping = {
            "name": "Filename",
            "date": "Modified Date",
            "filetype": "File Type"
        }
        return f"▼ Sort by {mapping.get(self.config.sort_by, self.config.sort_by.title())}"

    def toggle_sort(self):
        modes = ["name", "date", "filetype"]
        try:
            idx = modes.index(self.config.sort_by)
        except ValueError:
            idx = 0
            
        self.config.sort_by = modes[(idx + 1) % len(modes)]
        self.config.save()
        
        self.filter_label.setText(self.get_sort_text())
        self.filter_label.adjustSize()
        
        if 0 <= self.current_index < len(self.playlist):
            current_file = self.playlist[self.current_index]
        else:
            current_file = None
            
        self.refresh_playlist()
        
        if current_file and current_file in self.playlist:
            self.current_index = self.playlist.index(current_file)

def main():
    app = QApplication(sys.argv)
    initial_file = sys.argv[1] if len(sys.argv) > 1 else None
    viewer = MediaViewer(initial_file)
    viewer.show()
    sys.exit(app.exec())

if __name__ == '__main__':
    main()
