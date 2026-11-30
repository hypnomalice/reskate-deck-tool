import copy
import json
import math
import os
import queue
import random
import sys
import threading
import time
import uuid
import numpy as np
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Signal, QSettings, QObject, QEvent, QSignalBlocker
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPalette, QImage, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLabel, QPushButton, QToolButton, QLineEdit, QComboBox, QSlider,
    QDoubleSpinBox, QAbstractSpinBox, QCheckBox, QGroupBox, QScrollArea, QSplitter, QSizePolicy,
    QListWidget, QTabBar, QInputDialog, QFileDialog, QColorDialog, QMessageBox, QDialog, QDialogButtonBox, QTextBrowser, QTabWidget)

import creator_engine as engine
import animation
import animation_texture
import image_placement
import preview_depth
import live_placement
import board_preview
import cd_finish
import disc_tattoo
import disc_tattoo_ui
import legacy_effects_ui
import surface_finish
import stock_preview
import shaker_ui
from effect_preview import AtlasPreview
from app_version import APP_VERSION
from studio_ui import MODES, QUOTES, APP_NAME

ROOT = Path(__file__).resolve().parent
THEME = '''
QWidget { color:#e4e7eb; }
QMainWindow,QDialog { background:#24272b; }
QScrollArea { border:0; }
QGroupBox { border:1px solid #41474e; border-radius:4px; margin-top:9px; padding:12px 9px 9px; }
QGroupBox::title { subcontrol-origin:margin; left:9px; padding:0 4px; }
QLineEdit,QComboBox { background:#1d2024; border:1px solid #505860; border-radius:3px; padding:5px; min-height:17px; }
QDoubleSpinBox QLineEdit { padding:0; border:0; min-height:0; background:transparent; }
QDoubleSpinBox { background:#1d2024; color:#e4e7eb; }
QPushButton,QToolButton { background:#30353b; border:1px solid #505860; border-radius:3px; padding:5px 9px; min-height:18px; }
QToolButton { padding:1px; }
QPushButton:hover,QToolButton:hover { border-color:#8cb5ca; }
QPushButton:checked { background:#356b86; border-color:#8cb5ca; }
QPushButton#primary { background:#356b86; border-color:#6e9db6; }
QSlider::groove:horizontal { height:4px; background:#50575f; border-radius:2px; }
QSlider::sub-page:horizontal { background:#8bbbd3; border-radius:2px; }
QSlider::handle:horizontal { width:14px; margin:-5px 0; background:#b8d6e5; border:1px solid #24272b; border-radius:7px; }
QTabBar::tab { padding:8px 18px; background:#2b3036; border:1px solid #41474e; }
QTabBar::tab:selected { background:#3b444e; border-bottom:2px solid #8bbbd3; }
QMenuBar,QMenu { background:#24272b; }
QMenu::item:selected { background:#356b86; }
QLabel#muted { color:#aeb7c1; }
QToolTip { background:#30353b; color:#e4e7eb; border:1px solid #71808e; padding:8px; }
'''


def qt_image(image):
    image = image.convert('RGBA')
    return QImage(image.tobytes(),image.width,image.height,image.width*4,QImage.Format_RGBA8888).copy()


def button(text, action, layout):
    widget = QPushButton(text)
    widget.clicked.connect(action)
    layout.addWidget(widget)
    return widget


def help_button(text, layout):
    widget = QToolButton()
    widget.setText('?')
    widget.setToolTip(text)
    widget.setAccessibleName('Explain this setting')
    widget.clicked.connect(lambda: QMessageBox.information(widget, 'About this setting', text))
    widget.setFixedSize(24,24)
    layout.addWidget(widget)
    return widget


class Adjustment(QWidget):
    changed = Signal(float)

    def __init__(self, title, value=0, low=0, high=100, tip=''):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0,0,0,0)
        box.setSpacing(4)
        top = QHBoxLayout()
        self.title = QLabel(title)
        self.title.setWordWrap(True)
        top.addWidget(self.title)
        top.addStretch()
        if tip:
            help_button(tip,top)
        self.spin = QDoubleSpinBox()
        self.spin.setRange(low,high)
        self.spin.setDecimals(0)
        self.spin.setSuffix(' %')
        self.spin.setFixedWidth(78)
        self.spin.setKeyboardTracking(False)
        self.spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.spin.installEventFilter(self)
        top.addWidget(self.spin)
        for label, delta in [('−',-1),('+',1)]:
            tool = QToolButton()
            tool.setText(label)
            tool.setFixedSize(24,25)
            tool.clicked.connect(lambda checked=False,d=delta:self.spin.setValue(self.spin.value()+d))
            top.addWidget(tool)
        box.addLayout(top)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(low,high)
        self.slider.setPageStep(5)
        self.slider.setMinimumHeight(24)
        box.addWidget(self.slider)
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self._changed)
        self.set_value(value)

    def eventFilter(self,watched,event):
        if watched is self.spin and event.type()==QEvent.Resize:
            # The stylesheet leaves the editor too narrow with spin buttons hidden.
            self.spin.lineEdit().setMinimumWidth(max(0,event.size().width()-14))
        return super().eventFilter(watched,event)

    def _changed(self,value):
        self.slider.blockSignals(True)
        self.slider.setValue(round(value))
        self.slider.blockSignals(False)
        self.changed.emit(value)

    def set_value(self,value):
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(value)
        self.slider.setValue(round(value))
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)

    def value(self):
        return self.spin.value()


class Board(QWidget):
    orbit_changed = Signal(float, float, bool)
    artwork_dragged = Signal(float,float)
    artwork_released = Signal()
    artwork_zoomed = Signal(float)
    artwork_rotated = Signal(float)
    def __init__(self):
        super().__init__()
        self.frame = None
        self.stock_model = None
        self.stock_enabled = True
        self.stock_artwork = None
        self.stock_glass = None
        self.stock_lighting = True
        self.stock_key = None
        self.stock_image = None
        self.wood = '#9a7855'
        self.guides = True
        self.view_mode = '3D'
        self.yaw, self.pitch = 0., 0.
        self.drag_position = None
        self.edit_artwork=False
        self.artwork_rect=None
        self.setMinimumSize(250,180)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('Deck preview')
        self.setAccessibleDescription('In 3D, use arrow keys to orbit and Home to reset. In Artwork, use the placement controls to position the image.')

    def mousePressEvent(self,event):
        if self.edit_artwork and event.button()==Qt.LeftButton:
            self.drag_position=event.position();event.accept();return
        if self.view_mode=='3D' and event.button()==Qt.LeftButton:
            self.drag_position=event.position()
            event.accept()

    def mouseMoveEvent(self,event):
        if self.drag_position is not None:
            delta=event.position()-self.drag_position
            self.drag_position=event.position()
            if self.edit_artwork and self.artwork_rect is not None:
                self.artwork_dragged.emit(delta.x()/max(1,self.artwork_rect.width()),delta.y()/max(1,self.artwork_rect.height()))
                return
            self.yaw=max(-70.,min(70.,self.yaw+delta.x()*.4))
            self.pitch=max(-65.,min(65.,self.pitch+delta.y()*.3))
            self.orbit_changed.emit(self.yaw,self.pitch,True)
            self.update()

    def mouseReleaseEvent(self,event):
        was_dragging = self.drag_position is not None
        self.drag_position=None
        if was_dragging and self.edit_artwork:self.artwork_released.emit()
        if was_dragging and not self.edit_artwork:
            self.orbit_changed.emit(self.yaw,self.pitch,False)

    def wheelEvent(self,event):
        if self.edit_artwork and event.modifiers() & Qt.ControlModifier:
            steps=event.angleDelta().y()/120
            if event.modifiers() & Qt.ShiftModifier:self.artwork_rotated.emit(steps*3)
            else:self.artwork_zoomed.emit(1.08**steps)
            event.accept()
        else:super().wheelEvent(event)

    def mouseDoubleClickEvent(self,event):
        if not self.edit_artwork:
            self.reset_orbit()

    def reset_orbit(self):
        self.yaw,self.pitch=0.,(-4. if self.view_mode=='3D' and
                               (self.stock_artwork is not None or self.stock_glass is not None) else 0.)
        self.orbit_changed.emit(self.yaw,self.pitch,False)
        self.update()

    def keyPressEvent(self,event):
        if self.view_mode=='3D' and not self.edit_artwork and not event.modifiers():
            key=event.key()
            if key==Qt.Key_Home:
                self.reset_orbit()
                event.accept()
                return
            step={Qt.Key_Left:(-5,0),Qt.Key_Right:(5,0),Qt.Key_Up:(0,-5),Qt.Key_Down:(0,5)}.get(key)
            if step is not None:
                self.yaw=max(-70.,min(70.,self.yaw+step[0]))
                self.pitch=max(-65.,min(65.,self.pitch+step[1]))
                self.orbit_changed.emit(self.yaw,self.pitch,False)
                self.update()
                event.accept()
                return
        super().keyPressEvent(event)

    def focusInEvent(self,event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self,event):
        super().focusOutEvent(event)
        self.update()

    def paint_stock(self,painter):
        ratio = min(max(1.5,self.devicePixelRatioF()),1500/max(self.width(),self.height(),1))
        width,height = max(1,int(self.width()*ratio)),max(1,int(self.height()*ratio))
        key = (id(self.stock_model),id(self.stock_artwork),id(self.stock_glass),
               self.yaw,self.pitch,width,height,self.stock_lighting)
        if self.stock_key != key:
            try:
                draw,source = ((self.stock_model.glass_frame,self.stock_glass) if self.stock_glass is not None
                               else (self.stock_model.frame,self.stock_artwork))
                pixels = draw(source,(width,height),self.yaw,self.pitch,lit=self.stock_lighting)
            except (ValueError,OSError):
                return False
            self.stock_image=QImage(pixels.data,width,height,width*4,QImage.Format_RGBA8888).copy()
            self.stock_key=key
        painter.drawImage(self.rect(),self.stock_image)
        if self.guides:
            painter.setPen(QPen(QColor('#bec8d1'),1,Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            for u,v in board_preview.mounting_ports():
                x,y=self.stock_model.project((u-.5)*.26,.5-v,-.004,self.width(),self.height(),
                                             self.yaw,self.pitch)
                painter.drawEllipse(QPointF(x,y),2,2)
        return True

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.fillRect(self.rect(),QColor('#151417'))
        if self.hasFocus():
            painter.setPen(QPen(QColor('#d2bdff'),2))
            painter.drawRect(self.rect().adjusted(1,1,-2,-2))
        if self.view_mode=='3D' and self.stock_enabled and self.stock_model is not None and not self.edit_artwork:
            if (self.frame is None or self.stock_artwork is not None or self.stock_glass is not None) and self.paint_stock(painter):
                return
        if self.view_mode=='3D' and self.frame is not None:
            from board_view import draw_3d
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            draw_3d(painter,self)
            return
        h = min(self.height()-30,(self.width()-45)*board_preview.DECK_LENGTH)
        w = h/board_preview.DECK_LENGTH
        area = QRectF((self.width()-w)/2,(self.height()-h)/2,w,h)
        self.artwork_rect=area
        path = QPainterPath()
        steps=[.5-.5*math.cos(math.pi*j/80) for j in range(81)]
        outline=[(0,v) for v in steps]+[(1,v) for v in reversed(steps)]
        for i,(u,v) in enumerate(outline):
            x,_,_=board_preview.surface(u,v)
            point=QPointF(area.left()+(x+.5)*w,area.top()+v*h)
            if i==0:path.moveTo(point)
            else:path.lineTo(point)
        path.closeSubpath()
        painter.setPen(QPen(QColor(self.wood),2))
        painter.setBrush(QColor('#30353b'))
        painter.drawPath(path)
        if self.frame is not None:
            painter.save()
            painter.setClipPath(path)
            painter.drawPixmap(area,self.frame,QRectF(self.frame.rect()))
            painter.restore()
        elif not hasattr(self,'inline_prompt'):
            painter.setPen(QColor('#aeb7c1'))
            painter.drawText(self.rect(),Qt.AlignCenter,'Choose artwork to preview')
        if self.guides:
            painter.setPen(QPen(QColor('#bec8d1'),1,Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            for axle,centre in zip(board_preview.TRUCK_CENTRES,board_preview.PLATE_CENTRES):
                y = area.top()+h*centre
                painter.drawRoundedRect(QRectF(area.left()+w*(.5-board_preview.PLATE_WIDTH/2),y-h*board_preview.PLATE_LENGTH/2,w*board_preview.PLATE_WIDTH,h*board_preview.PLATE_LENGTH),3,3)
                painter.drawLine(round(area.left()+w*.04),round(area.top()+h*axle),round(area.right()-w*.04),round(area.top()+h*axle))
                for x in (.5-board_preview.BOLT_HALF_WIDTH,.5+board_preview.BOLT_HALF_WIDTH):
                    for offset in (-board_preview.BOLT_HALF_LENGTH,board_preview.BOLT_HALF_LENGTH):
                        painter.drawEllipse(QRectF(area.left()+w*x-2,y+h*offset-2,4,4))



class DetailImage(QWidget):
    def __init__(self):
        super().__init__()
        self.image = None
        self.setFixedHeight(96)
        self.setMinimumWidth(0)

    def setPixmap(self,image):
        self.image = image
        self.update()

    def pixmap(self):
        return self.image

    def paintEvent(self,event):
        if self.image is not None:
            image = self.image.scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation)
            painter = QPainter(self)
            painter.drawPixmap((self.width()-image.width())//2,(self.height()-image.height())//2,image)


def default_deck(name='My Deck'):
    return dict(version=7,name=name,mode='gif',lenticular=False,author='',images=[None,None],fit='Stretch',
        extra_images=[],ghost={kind:dict(selection='all',mask=None,colour='#ffffff',tolerance=.15) for kind in ('silver','holo')},neon=dict(selection='mask',colour='#00dfff',tolerance=.15,brightness=1),middle_image=None,middle_placement=dict(zoom=1,x=0,y=0),layer_depths=[.1,.45,.9],
        background_fit='Crop to fill',background='#ffffff',thumbnail=None,
        placement=[dict(zoom=1,x=0,y=0),dict(zoom=1,x=0,y=0)],
        depth=dict(strength=.04,convergence=.5,bands=1,invert=False),
        animation=dict(quality=2),wood_tint=None,wood_intensity=1)


def artwork_issues(deck, *, for_export=False):
    """Yield missing artwork slots in the order they appear in the editor."""
    mode=deck['mode']
    first,second=deck['images']
    inputs=[('image',0,'Artwork',first)]
    single=(mode in ('gif','metal','glitch','glass','case','crystal','shaker')
            or mode=='neon' and deck.get('neon',{}).get('selection')=='colour')
    if not single and (second or mode not in ('cd','jiggle')
                       or for_export and disc_tattoo.waiting_for_depth(deck)):
        role={'classic':'Second picture','depth':'Depth map','ghost':'Depth map','cd':'Depth map',
              'legacy_cd':'Depth map','jiggle':'Depth map','eink':'Page 2','ink':'Reveal mask',
              'neon':'Glow mask','layers':'Background artwork','window':'Background artwork',
              'liquid':'Background artwork'}.get(mode,'Second image')
        inputs.append(('image',1,role,second))
    if mode in ('layers','window') and deck.get('middle_image'):
        role='Middle layer' if mode=='layers' else 'Object layer'
        inputs.append(('middle',0,role,deck['middle_image']))
    if mode=='classic':
        inputs.extend(('picture',i,f'Picture {i+3}',path)
                      for i,path in enumerate(deck.get('extra_images',[])))
    if mode=='shaker':
        inputs.extend(('piece',i,f'Piece {i+1} PNG',piece.get('image'))
                      for i,piece in enumerate(deck.get('shaker',{}).get('pieces') or [{}]))
    for item in inputs:
        path=item[3]
        try:
            if path and Path(path).is_file():
                continue
        except OSError:
            pass
        yield item


def artwork_issue(deck, *, for_export=False):
    return next(artwork_issues(deck,for_export=for_export),None)


def artwork_message(issue):
    _,_,label,path=issue
    if path:
        return f'Relink {label.lower()} ({Path(path).name} is missing).'
    return f'Add {label.lower()}.'


class Creator(QMainWindow):
    def __init__(self):
        super().__init__()
        self.quote = random.choice(QUOTES)
        self.setWindowTitle(f'{APP_NAME} v{APP_VERSION} — {self.quote}')
        self.setWindowIcon(QIcon(str(ROOT/'assets/app-icon.ico')))
        self.resize(1180,920)
        self.setMinimumSize(960,720)
        self.setStyleSheet(THEME)
        self.decks = [default_deck()]
        self.selected = 0
        self.legacy_effects_enabled = QSettings('hypnomalice','ReSkate Deck Tool').value(
            'effects/enable_legacy', False, type=bool)
        self.loading = self.busy = self.worker = False
        self.events = queue.Queue()
        self.revision = 0
        self.display_revision = -1
        self.lens_source_key = self.clip_path = None
        self.clip_source_key = None
        self.placement_sources = None
        self.placement_source_key = None
        self.live_placement = False
        self.last_detail_key = None
        self.pending = None
        self.frame_worker = False
        self.orbit_dragging = self.camera_sync = self.texture_worker = False
        self.export_renderer = self.export_renderer_key = None
        self.frame_renderer = self.frame_renderer_key = self.frame_request_key = None
        self.renderer = self.detail_renderer = self.clip = None
        self.gif_cache = {}
        self.started = time.monotonic()
        self.last_key = self.large = self.path = self.release = self.placement_index = None
        self.placement_open = False
        self.preview_view_before_placement = '3D'
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(150)
        self.preview_timer.timeout.connect(self.prepare)
        self.build_ui()
        from editor_layout import install
        install(self)
        import viewport_layout
        viewport_layout.install(self)
        self.apply_deck()
        self.baseline = self.workspace()
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll)
        self.poll_timer.start(60)
        self.animation_timer = QTimer(self)
        self.animation_timer.timeout.connect(self.render)
        self.animation_timer.setInterval(42)
        QTimer.singleShot(1000,self.check_updates)
        QApplication.instance().fontChanged.connect(self.refresh_application_font,Qt.QueuedConnection)

    def refresh_application_font(self,_font):
        # Reapply the theme after Qt distributes the new application font.
        self.setStyleSheet(self.styleSheet())

    def hideEvent(self,event):
        if hasattr(self,'animation_timer'):self.animation_timer.stop()
        super().hideEvent(event)

    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,'animation_timer') and (self.clip or self.current()['mode'] in ('glitch','jiggle') or (self.current()['mode']=='glass' and self.current().get('glass',{}).get('finish')=='water')):self.animation_timer.start()

    def save_project(self):
        if self.busy:
            return False
        return self.write_project(self.path) if self.path else self.save_project_as()

    def save_project_as(self):
        if self.busy:
            return False
        path,_ = QFileDialog.getSaveFileName(self,'Save project as',str(self.path or 'Deck project.json'),'Deck project (*.json)')
        return self.write_project(path) if path else False

    def write_project(self,path):
        try:
            data = self.workspace()
            target = Path(path)
            temporary = target.with_suffix(target.suffix+'.tmp')
            temporary.write_text(json.dumps(data,indent=2),encoding='utf8')
            temporary.replace(target)
            self.path = target
            self.project_title.setText(target.stem)
            self.project_title.setToolTip(str(target))
            self.baseline = data
            return True
        except Exception as exc:
            QMessageBox.critical(self,'Cannot save',str(exc))
            return False

    def discard(self):
        if self.workspace()==self.baseline:
            return True
        result = QMessageBox.question(self,'Save changes?','Save this workspace before continuing?',QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
        return self.save_project() if result==QMessageBox.Save else result==QMessageBox.Discard

    def open_project(self):
        if self.busy or not self.discard():
            return
        path,_ = QFileDialog.getOpenFileName(self,'Open project','','Deck project (*.json)')
        if path:
            try:
                self.load_project(path)
            except Exception as exc:
                QMessageBox.critical(self,'Cannot open',str(exc))

    def load_project(self,path):
        data = json.loads(Path(path).read_text(encoding='utf8'))
        decks = data.get('decks',[data])
        if not decks:
            raise ValueError('The project contains no decks.')
        normalized = []
        for source in decks:
            deck = default_deck()
            deck.update(source)
            legacy_effects_ui.normalize_project(deck, Path(path).parent)
            deck['lenticular']=source.get('lenticular',True)
            if deck['mode'] not in (MODES | legacy_effects_ui.MODES) or len(deck['images'])!=2:
                raise ValueError('Invalid deck settings.')
            deck['images'] = [str((Path(path).parent/p).resolve()) if p else None for p in deck['images']]
            deck['extra_images']=[str((Path(path).parent/p).resolve()) for p in deck.get('extra_images',[])]
            if len(deck['extra_images'])>6:raise ValueError('Lenticular supports up to eight pictures.')
            if deck.get('middle_image'):
                deck['middle_image']=str((Path(path).parent/deck['middle_image']).resolve())
            for piece in shaker_ui.stored_pieces(deck.get('shaker',{})):
                if piece.get('image'):piece['image']=str((Path(path).parent/piece['image']).resolve())
            if deck.get('thumbnail'):
                deck['thumbnail'] = str((Path(path).parent/deck['thumbnail']).resolve())
            if deck.get('cd', {}).get('foil_mask'):
                deck['cd']['foil_mask'] = str((Path(path).parent / deck['cd']['foil_mask']).resolve())
            for cfg in deck.get('layer_finishes',{}).values():
                if cfg.get('mask'):cfg['mask']=str((Path(path).parent/cfg['mask']).resolve())
            for cfg in deck.get('ghost',{}).values():
                if cfg.get('mask'):cfg['mask']=str((Path(path).parent/cfg['mask']).resolve())
            for key in ('mask',*__import__('jiggle_layers').FIELDS):
                if deck.get('jiggle',{}).get(key):deck['jiggle'][key]=str((Path(path).parent/deck['jiggle'][key]).resolve())
            for key in ('screw_mask','detail_mask'):
                if deck.get('case',{}).get(key):deck['case'][key]=str((Path(path).parent/deck['case'][key]).resolve())
            normalized.append(deck)
        self.project_library.show_editor()
        self.decks = normalized
        self.selected = max(0,min(data.get('selected',0),len(decks)-1))
        self.path = Path(path)
        self.project_title.setText(self.path.stem)
        self.project_title.setToolTip(str(self.path))
        self.deck_search.clear()
        self.project_library.reset()
        self.apply_deck()
        self.inspector_tabs.setCurrentWidget(self.info_scroll)
        self.baseline = self.workspace()

    def set_busy(self,busy):
        self.busy = busy
        if hasattr(self,'deck_rail'):
            self.deck_rail.setEnabled(not busy)
            self.inspector_tabs.setEnabled(not busy)
            self.project_library.setEnabled(not busy)
        self.library_button.setEnabled(not busy)
        for widget in (self.settings,self.tabs,self.add_button,self.export_button,self.pack_button,self.export_mode,self.export_change,self.strength,self.bands,self.convergence,self.invert,self.placement,self.ghost_box,*self.layer_depth_controls):
            widget.setEnabled(not busy)
        self.update_export_controls()
        self.update_artwork_prompt()
        if not busy:
            self.update_mode()

    def export(self,all_decks):
        if self.busy:
            return
        self.remember()
        projects = copy.deepcopy(self.decks if all_decks else [self.current()])
        mode = self.export_mode.currentData()
        problems = list(self.export_problems(projects,mode))
        if problems:
            self.update_export_controls()
            self.update_artwork_prompt()
            if all_decks:
                self.show_pack_problems(problems)
            else:
                QMessageBox.warning(self,'Check export',problems[0][1])
            return
        title = (self.path.stem if self.path else 'Deck Pack') if all_decks else projects[0]['name']
        folder_export = mode == 'game'
        native = mode != 'fbmod'
        if folder_export:
            folder_name,accepted = QInputDialog.getText(self,'Name your deck pack','Folder name in Mods:',text=title)
            if not accepted:
                return
            if not folder_name.strip():
                QMessageBox.warning(self,'Name your deck pack','Enter a folder name before installing.')
                return
            title = folder_name.strip()
        native_options = None
        if native:
            native_options = self.native_export_options()
            if native_options is None:
                return
            self.update_export_controls()
        if folder_export:
            import native_export
            path = str(Path(native_options['game_root'])/'Mods'/native_export.mod_name(title))
            try:
                native_export.check_folder(path)
            except ValueError as error:
                QMessageBox.warning(self,'Cannot replace this deck pack',str(error))
                return
        else:
            suffix = '.zip' if mode == 'zip' else '.fbmod'
            file_filter = 'Mod ZIP (*.zip)' if mode == 'zip' else 'FBMOD for Studio (*.fbmod)'
            path,_ = QFileDialog.getSaveFileName(self,'Export deck pack',title+suffix,file_filter)
            if not path:
                return
            if not Path(path).suffix:
                path += suffix
        self.set_busy(True)
        self.status.setText('Preparing export…')
        def run():
            try:
                progress = lambda message:self.events.put(('status',0,message))
                if native:
                    import native_export
                    exporter = native_export.export_folder if folder_export else native_export.export_zip
                    result = exporter(projects,path,progress,title=Path(path).name if folder_export else Path(path).stem,author=projects[0].get('author',''),**native_options)
                else:
                    result = engine.export_pack(projects,path,progress,title=title,author=projects[0].get('author',''),shared_runtime=True)
                self.events.put(('export',0,str(result)))
            except Exception as exc:
                self.events.put(('error',0,str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def export_mode_changed(self):
        QSettings('hypnomalice','ReSkate Deck Tool').setValue('export/mode',self.export_mode.currentData())
        self.update_export_controls()

    def export_problems(self,projects,mode):
        names = set()
        for index, deck in enumerate(projects):
            label = deck['name'] or 'Untitled deck'
            if mode=='fbmod' and deck['mode'] in ('jiggle','shaker'):
                yield index, f'“{label}” needs Mod ZIP or Install to game to include movement settings.', ('format',)
            try:
                name=engine.validate_name(deck['name'])
            except ValueError as error:
                yield index, f'“{label}”: {error}', None
            else:
                if name.casefold() in names:
                    yield index, f'“{name}” is used by more than one deck. Give each deck a different name.', None
                names.add(name.casefold())
            for issue in artwork_issues(deck,for_export=True):
                yield index, f'“{label}”: {artwork_message(issue)}', issue

    def export_problem(self,projects,mode):
        first = next(self.export_problems(projects,mode),None)
        return first[1] if first else ''

    def show_pack_problems(self,problems):
        dialog = QDialog(self)
        dialog.setWindowTitle('Check deck pack')
        dialog.resize(590,300)
        layout = QVBoxLayout(dialog)
        title = QLabel('Resolve these issues before exporting the pack.')
        title.setWordWrap(True)
        layout.addWidget(title)
        issues = QListWidget()
        issues.setObjectName('packIssues')
        issues.setAccessibleName('Deck pack export issues')
        issues.setWordWrap(True)
        issues.setTextElideMode(Qt.ElideNone)
        issues.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for _,message,_ in problems:
            issues.addItem(message)
        layout.addWidget(issues)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        layout.addWidget(buttons)
        fix = buttons.addButton('Open deck',QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        issues.itemActivated.connect(lambda _:dialog.accept())
        def update_action(row):
            issue = problems[row][2] if row>=0 else None
            fix.setEnabled(row>=0)
            if issue and issue[0]=='format':
                fix.setText('Choose export format…')
            else:
                fix.setText('Choose artwork…' if issue else 'Open deck')
        issues.currentRowChanged.connect(update_action)
        issues.setCurrentRow(0)
        fix.setDefault(True)
        if dialog.exec() != QDialog.Accepted:
            return
        index,_,issue = problems[issues.currentRow()]
        self.project_library.show_editor()
        self.select_deck(index)
        if issue and issue[0]=='format':
            self.export_mode.setFocus()
            self.export_mode.showPopup()
        elif issue:
            self.relink_artwork(issue)
        else:
            self.inspector_tabs.setCurrentWidget(self.info_scroll)
            self.name.setFocus()
            self.name.selectAll()

    def update_export_controls(self):
        mode = self.export_mode.currentData()
        in_library = hasattr(self,'project_library') and self.project_library.is_open()
        name = self.current()['name'] or 'Untitled deck'
        verb = 'Install' if mode=='game' else 'Export'
        title = f'{verb} deck'
        problem = self.export_problem([self.current()],mode)
        self.export_button.setText(title)
        self.export_button.setAccessibleName(f'{title} for {name}')
        self.export_button.setToolTip(problem or f'{verb} only “{name}”.')
        self.export_button.setEnabled(not self.busy and not problem)
        self.export_button.setVisible(not in_library)
        self.pack_button.setText(f'{verb} pack')
        self.pack_button.setAccessibleName(f'{verb} all {len(self.decks)} project decks')
        self.pack_button.setToolTip(f'{verb} all decks in this project, including decks hidden by search.')
        self.pack_button.setEnabled(not self.busy)
        self.pack_button.setVisible(in_library or len(self.decks)>1)
        deck = self.current()
        issue = artwork_issue(deck,for_export=True) if problem else None
        if issue and not deck.get('effect_chosen') and not any(deck['images']):
            hint = 'Choose an effect, then add artwork.'
        else:
            hint = artwork_message(issue) if issue else problem or f'“{name}” selected'
        self.export_hint.setText(hint if not in_library else f'{len(self.decks)} deck' + ('s' if len(self.decks)!=1 else ''))
        self.export_hint.setToolTip(self.export_hint.text())
        if mode=='game':
            game = str(QSettings('hypnomalice','ReSkate Deck Tool').value('native/game',''))
            destination = str(Path(game)/'Mods') if game else 'Choose your game folder on first install.'
            self.export_destination.setText(destination+' Close the game and launcher before installing.')
        self.export_destination_row.setVisible(mode=='game')
        if hasattr(self,'remove_button'):
            removable = not self.busy and len(self.decks)>1
            tip = f'Remove “{name}” from this project.' if len(self.decks)>1 else 'A project needs at least one deck.'
            self.remove_button.setToolTip(tip)
            self.remove_button.setAccessibleName(f'Remove {name}')
            self.remove_button.setEnabled(removable)
            self.remove_action.setEnabled(removable)

    def change_export_game(self):
        self.native_export_options(True)
        self.update_export_controls()

    def native_export_options(self, force=False):
        import native_export
        preferences = QSettings('hypnomalice','ReSkate Deck Tool')
        game = str(preferences.value('native/game',''))
        compiler = str(preferences.value('native/compiler',''))
        portable=Path(sys.executable).with_suffix('.export.json') if getattr(sys,'frozen',False) else None
        if portable and portable.is_file():
            try:
                setup=json.loads(portable.read_text(encoding='utf-8'))
                game,compiler=setup['game_root'],setup['compiler']
                if setup['schema']!=1:raise ValueError('Unsupported export setup.')
                native_export.validate_inputs(game,compiler)
                if not force:return dict(game_root=game,compiler=compiler)
            except (OSError,ValueError,KeyError,TypeError) as error:
                QMessageBox.warning(self,'Native export setup',str(error));return None
        else:
            portable=None
        if force or not (Path(game)/'Skate.exe').is_file() or not (Path(game)/'Data/layout.toc').is_file():
            QMessageBox.information(self,'Native mod export',
                'Mod ZIP and Install to game need two paths. First choose your Skate folder, then the reskate_cli.exe from a compatible ReSkate Studio build. Deck Tool remembers both paths. You can edit and preview decks before setting this up.')
            game = QFileDialog.getExistingDirectory(self,'Choose your Skate game folder',game)
            if not game:
                return None
        if force or not Path(compiler).is_file():
            candidates = [Path(game)/folder/'reskate_cli.exe' for folder in ('Studio','Studio with Shaders')]
            compiler = '' if force else str(next((p for p in candidates if native_export.supports_shared_core(p)),''))
            if not compiler:
                compiler,_ = QFileDialog.getOpenFileName(self,'Choose Studio reskate_cli.exe',filter='Studio compiler (reskate_cli.exe)')
            if not compiler:
                return None
        try:
            native_export.validate_inputs(game,compiler)
        except ValueError as error:
            QMessageBox.warning(self,'Native export setup',str(error))
            return None
        if portable:
            portable.write_text(json.dumps(dict(schema=1,game_root=game,compiler=compiler),indent=2),encoding='utf-8')
        else:
            preferences.setValue('native/game',game)
            preferences.setValue('native/compiler',compiler)
        return dict(game_root=game,compiler=compiler)

    def update_fbmods(self):
        if self.busy:
            return
        paths,_ = QFileDialog.getOpenFileNames(self,'Convert older packs for SDEC',filter='ReSkate mod (*.fbmod)')
        if not paths:
            return
        folder = QFileDialog.getExistingDirectory(self,'Save SDEC content copies in…')
        if not folder:
            return
        self.set_busy(True)
        self.status.setText('Converting packs for SDEC…')
        def run():
            from effects_runtime import write_content_export
            saved,failed = [],[]
            for path in paths:
                destination = Path(folder)/(Path(path).stem+' - SDEC.fbmod')
                self.events.put(('status',0,'Updating '+Path(path).name+'…'))
                try:
                    if destination.resolve()==Path(path).resolve():
                        raise ValueError('Choose a separate destination for the migrated copy.')
                    decks = write_content_export(Path(path).read_bytes(),destination)['decks']
                    saved.append(str(destination)+f' ({decks} decks)')
                except Exception as exc:
                    failed.append(Path(path).name+': '+str(exc))
            self.events.put(('compatibility',0,(saved,failed)))
        threading.Thread(target=run,daemon=True).start()


    def guide(self):
        from tutorials import GUIDES
        dialog = QDialog(self)
        dialog.setWindowTitle('Deck Tool guide')
        dialog.resize(720,600)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        for title,text in GUIDES.items():
            browser = QTextBrowser()
            browser.setPlainText(text)
            tabs.addTab(browser,title)
        layout.addWidget(tabs)
        button('Close',dialog.accept,layout)
        dialog.exec()

    def auto_depth(self):
        import auto_depth
        source = self.current()['images'][0]
        if not source:
            QMessageBox.information(self,'Choose artwork','Choose the colour image first.')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Generate auto depthmap')
        dialog.setMinimumWidth(480)
        layout = QVBoxLayout(dialog)
        model = QComboBox()
        model.addItems(['Light (Small)','Full (Base)'])
        layout.addWidget(model)
        info = QLabel()
        info.setWordWrap(True)
        layout.addWidget(info)
        link = QLabel('<a href="model" style="color:#9db9c9">Optional component</a>')
        link.setToolTip('Open the selected AI model’s homepage')
        link.linkActivated.connect(lambda _:__import__('webbrowser').open(auto_depth.MODELS['full' if model.currentIndex() else 'light']['homepage']))
        layout.addWidget(link)
        def describe():
            data = auto_depth.MODELS['full' if model.currentIndex() else 'light']
            info.setText(f"Uses the Depth Anything V2 AI model locally. Optional download: {data['size']/1e6:.0f} MB.\n\nLicence: {data['licence']}.\n\nThis is an estimate. Fine details, text, transparency and layered artwork may be wrong. A carefully made depth map is more accurate. Your image stays on this PC.")
        model.currentIndexChanged.connect(describe)
        describe()
        button('Download if needed & generate',dialog.accept,layout)
        button('Cancel',dialog.reject,layout)
        if dialog.exec()!=QDialog.Accepted:
            return
        choice = 'full' if model.currentIndex() else 'light'
        selected = self.selected
        self.set_busy(True)
        self.status.setText('Checking optional component…')
        def run():
            try:
                if not auto_depth.valid_model(choice=choice):
                    auto_depth.download(lambda message:self.events.put(('status',0,message)),threading.Event(),choice=choice)
                self.events.put(('status',0,'Estimating depth locally…'))
                output = auto_depth.DATA/'generated'/f'depth-{uuid.uuid4().hex}.png'
                output.parent.mkdir(parents=True,exist_ok=True)
                auto_depth.estimate(source,output,choice=choice)
                self.events.put(('depth',selected,str(output)))
            except Exception as exc:
                self.events.put(('error',0,str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def check_updates(self):
        def run():
            from updates import check_for_update
            self.events.put(('update',0,check_for_update()))
        threading.Thread(target=run,daemon=True).start()

    def open_update(self):
        if not self.release or self.busy:
            return
        if not getattr(sys,'frozen',False) or not self.release.download_url:
            __import__('webbrowser').open(self.release.url)
            return
        if not self.discard():
            return
        self.set_busy(True)
        self.update_button.setEnabled(False)
        self.update_button.setText('Downloading update…')
        release=self.release
        def run():
            import tempfile
            from updates import download_update
            try:
                folder=tempfile.mkdtemp(prefix='reskate-update-')
                download=download_update(release,folder,lambda done,total:self.events.put(('update_progress',0,round(done*100/total))))
                self.events.put(('update_ready',0,(download,release.sha256)))
            except Exception as exc:
                self.events.put(('update_failed',0,str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def closeEvent(self,event):
        if self.busy:
            QMessageBox.information(self,'Operation in progress','Wait for the current operation to finish before closing.')
            event.ignore()
        elif self.discard():
            event.accept()
        else:
            event.ignore()


    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(12,10,12,8)
        toolbar = QHBoxLayout()
        self.library_button = QPushButton('All decks')
        self.library_button.setToolTip('Browse the decks in this project.')
        toolbar.addWidget(self.library_button)
        heading = QVBoxLayout()
        heading.setSpacing(0)
        self.project_title = QLabel('Untitled project')
        self.project_title.setTextFormat(Qt.PlainText)
        self.project_title.setObjectName('projectTitle')
        self.project_title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        heading.addWidget(self.project_title)
        self.export_hint = QLabel()
        self.export_hint.setTextFormat(Qt.PlainText)
        self.export_hint.setObjectName('muted')
        self.export_hint.setWordWrap(True)
        self.export_hint.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        heading.addWidget(self.export_hint)
        toolbar.addLayout(heading,1)
        button('Save',self.save_project,toolbar)
        self.update_button = button('Update available',self.open_update,toolbar)
        self.update_button.hide()
        self.export_mode = QComboBox()
        self.export_mode.setAccessibleName('Export format')
        for label,key in [('Mod ZIP','zip'),('Install to game','game'),('FBMOD','fbmod')]:
            self.export_mode.addItem(label,key)
        preferences = QSettings('hypnomalice','ReSkate Deck Tool')
        self.export_mode.setCurrentIndex(max(0,self.export_mode.findData(preferences.value('export/mode','zip'))))
        self.export_mode.currentIndexChanged.connect(self.export_mode_changed)
        toolbar.addWidget(self.export_mode)
        self.pack_button = button('Export pack',lambda:self.export(True),toolbar)
        self.export_button = button('Export deck',lambda:self.export(False),toolbar)
        outer.addLayout(toolbar)
        self.export_destination_row = QWidget()
        destination_layout = QHBoxLayout(self.export_destination_row)
        destination_layout.setContentsMargins(0,0,0,0)
        self.export_destination = QLabel()
        self.export_destination.setWordWrap(True)
        destination_layout.addWidget(self.export_destination,1)
        self.export_change = button('Change…',self.change_export_game,destination_layout)
        outer.addWidget(self.export_destination_row)
        self.update_export_controls()
        tabs = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setTabsClosable(True)
        self.tabs.currentChanged.connect(self.select_deck)
        self.tabs.tabCloseRequested.connect(self.remove_deck)
        tabs.addWidget(self.tabs,1)
        self.add_button = button('+ Add deck',self.add_deck,tabs)
        outer.addLayout(tabs)
        splitter = QSplitter(Qt.Horizontal)
        self.settings = QWidget()
        left = QVBoxLayout(self.settings)
        left.setContentsMargins(0,0,5,0)
        form = QFormLayout()
        self.name,self.author = QLineEdit(),QLineEdit()
        self.mode = QComboBox()
        self.refresh_effect_choices(self.current()['mode'])
        self.mode.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.mode.setMinimumContentsLength(12)
        self.name.textEdited.connect(self.rename)
        self.author.textEdited.connect(lambda _:self.remember())
        self.mode.currentIndexChanged.connect(self.mode_changed)
        form.addRow('Deck name',self.name)
        form.addRow('Author',self.author)
        effect = QHBoxLayout()
        effect.addWidget(self.mode)
        help_button('Animated / GIF plays an animation.\nLenticular transitions between two to eight ordered pictures with lens bands. Neon uses a mask PNG or a picked colour.\nDepth Map and Foreground / Background move smoothly unless Enable lenticular is selected.\nGhost Rare combines smooth depth, silver shading and depth-guided holographic sheen.',effect)
        form.addRow('Effect',effect)
        left.addLayout(form)
        group = QGroupBox('Images')
        images = QVBoxLayout(group)
        self.image_labels,self.image_names,self.image_buttons = [],[],[]
        for index in range(2):
            label = QLabel()
            images.addWidget(label)
            self.image_labels.append(label)
            row = QHBoxLayout()
            name = QLineEdit()
            name.setReadOnly(True)
            name.setPlaceholderText('No image selected')
            row.addWidget(name,1)
            browse = button('Browse…',lambda checked=False,i=index:self.choose(i),row)
            self.image_names.append(name)
            self.image_buttons.append(browse)
            if index==1:
                self.clear_disc_depth_button = button('Clear',self.clear_disc_depth,row)
                self.clear_disc_depth_button.setAccessibleName('Clear depth map')
            images.addLayout(row)
        self.multi_panel=QGroupBox('Lenticular pictures · 2–8')
        multi=QVBoxLayout(self.multi_panel)
        self.picture_list=QListWidget();self.picture_list.setMaximumHeight(145);multi.addWidget(self.picture_list)
        row=QHBoxLayout();button('Choose pictures…',self.choose_pictures,row);multi.addLayout(row)
        row=QHBoxLayout();button('Move up',lambda:self.move_picture(-1),row);button('Move down',lambda:self.move_picture(1),row);button('Remove',self.remove_picture,row);multi.addLayout(row)
        images.addWidget(self.multi_panel)
        self.middle_panel=QWidget()
        middle_layout=QVBoxLayout(self.middle_panel);middle_layout.setContentsMargins(0,0,0,0)
        self.middle_label=QLabel('Middle layer (optional · transparency supported)');self.middle_label.setWordWrap(True);middle_layout.addWidget(self.middle_label)
        middle_row=QHBoxLayout();self.middle_name=QLineEdit();self.middle_name.setReadOnly(True);self.middle_name.setMinimumWidth(40)
        self.middle_name.setPlaceholderText('Add a third image for independent parallax')
        middle_row.addWidget(self.middle_name,1)
        button('Browse…',self.choose_middle,middle_row);button('Clear',self.clear_middle,middle_row)
        middle_layout.addLayout(middle_row);images.insertWidget(2,self.middle_panel)
        row = QHBoxLayout()
        self.adjust_button = button('Adjust image…',self.adjust_image,row)
        self.swap_button = button('Swap images',self.swap,row)
        images.addLayout(row)
        row = QHBoxLayout()
        self.auto_button = button('Auto-generate depth map…',self.auto_depth,row)
        self.auto_help = help_button('AI-generated depth is an estimate. A carefully made depth map is more accurate. An optional local component may need downloading.',row)
        images.addLayout(row)
        self.fit = QComboBox()
        self.fit.addItems(['Stretch','Crop to fill','Fit entire image'])
        self.fit.currentTextChanged.connect(self.changed)
        images.addWidget(QLabel('Artwork sizing'))
        images.addWidget(self.fit)
        self.backfit_label = QLabel('Background sizing (independent)')
        images.addWidget(self.backfit_label)
        self.backfit = QComboBox()
        self.backfit.addItems(['Stretch','Crop to fill','Fit entire image'])
        self.backfit.currentTextChanged.connect(self.changed)
        images.addWidget(self.backfit)
        button('Padding colour…',self.padding_colour,images)
        self.quality = QComboBox()
        self.quality.addItems(['Standard · 512 × 4096','High · 1024 × 8192','Ultra · 2048 × 16384'])
        self.quality.currentIndexChanged.connect(lambda _:self.remember())
        images.addWidget(self.quality)
        left.addWidget(group)
        wood = QGroupBox('Wood')
        woodbox = QVBoxLayout(wood)
        row = QHBoxLayout()
        self.wood_mode = QComboBox()
        self.wood_mode.addItems(['Original wood','Custom tint'])
        self.wood_mode.currentIndexChanged.connect(self.wood_changed)
        row.addWidget(self.wood_mode)
        button('Colour…',self.wood_colour,row)
        woodbox.addLayout(row)
        self.intensity = Adjustment('Intensity',100,high=200,tip='Brightness of the tinted wood. The wood grain is preserved in the exported texture.')
        self.intensity.changed.connect(self.wood_changed)
        woodbox.addWidget(self.intensity)
        left.addWidget(wood)
        thumb = QGroupBox('In-game thumbnail')
        thumbbox = QHBoxLayout(thumb)
        self.thumb = QLabel()
        self.thumb.setFixedSize(64,64)
        thumbbox.addWidget(self.thumb)
        thumbactions = QVBoxLayout()
        button('Custom image…',self.choose_thumbnail,thumbactions)
        button('Use automatic',self.reset_thumbnail,thumbactions)
        thumbbox.addLayout(thumbactions)
        left.addWidget(thumb)
        self.thumb_name = QLabel()
        self.thumb_name.setWordWrap(True)
        left.addWidget(self.thumb_name)
        button('Load depth test scene',self.load_study,left)
        left.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.settings)
        scroll.setMinimumWidth(280)
        splitter.addWidget(scroll)
        preview = QWidget()
        right = QVBoxLayout(preview)
        right.setContentsMargins(5,0,0,0)
        row = QHBoxLayout()
        self.preview_title = QLabel('Deck preview')
        row.addWidget(self.preview_title)
        row.addStretch()
        self.view_mode = QComboBox()
        self.view_mode.addItems(['3D','2D'])
        self.view_mode.setToolTip('Drag in 3D to orbit. Double-click to reset. The local stock board uses approximate lighting.')
        self.view_mode.currentTextChanged.connect(self.preview_view_changed)
        row.addWidget(self.view_mode)
        self.export_preview = QPushButton('Export texture')
        self.export_preview.setCheckable(True)
        self.export_preview.setToolTip('Prepare the actual exported BC7 texture in the background. Includes export placement and depth views. Static decks only; lighting and shape remain approximate. Editing returns to fast preview.')
        self.export_preview.toggled.connect(self.export_texture_checked)
        row.addWidget(self.export_preview)
        self.preview_enlarge = button('Enlarge',self.enlarge,row)
        self.preview_enlarge.setToolTip('Open a larger deck preview.')
        right.addLayout(row)
        row = QHBoxLayout()
        self.guides = QCheckBox('Truck guides')
        self.guides.setChecked(True)
        self.guides.toggled.connect(self.guides_changed)
        row.addWidget(self.guides)
        self.studio_light = QCheckBox('Game room light')
        self.studio_light.setChecked(True)
        self.studio_light.setEnabled(True)
        self.studio_light.setToolTip('Colour and light calibrated from the supplied native menu captures. Different maps, HDR settings and effect materials can differ. 2D uses face-on menu light; 3D follows the orbit. Turn off to inspect unlit artwork.')
        self.studio_light.toggled.connect(self.render_reset)
        row.addWidget(self.studio_light)
        self.detail_toggle = QCheckBox('Lens detail')
        self.detail_toggle.setChecked(True)
        self.detail_toggle.toggled.connect(self.render_reset)
        row.addWidget(self.detail_toggle)
        row.addStretch()
        right.addLayout(row)
        self.board = Board()
        self.board.orbit_changed.connect(self.preview_orbit_changed)
        __import__('jiggle_preview_ui').install(self,right)
        inspector_pane = QWidget()
        inspector_layout = QVBoxLayout(inspector_pane)
        inspector_layout.setContentsMargins(5,0,0,0)
        self.detail_box = QGroupBox('Lens detail')
        self.detail_box.setToolTip('Enlarged crop, before game lighting. The comparison selects an area where the lens changes image detail.')
        detail = QHBoxLayout(self.detail_box)
        self.detail_images = []
        for title in ('Lens texture 0%','Current lens texture'):
            col = QVBoxLayout()
            label = QLabel(title)
            label.setAlignment(Qt.AlignCenter)
            col.addWidget(label)
            image = DetailImage()
            col.addWidget(image)
            detail.addLayout(col)
            self.detail_images.append((label,image))
        inspector_layout.addWidget(self.detail_box)
        self.placement = QGroupBox('Image placement · live preview')
        placement = QVBoxLayout(self.placement)
        self.placement_choice = QComboBox()
        self.placement_choice.addItems(['First image','Second image'])
        self.placement_choice.currentIndexChanged.connect(self.choose_placement)
        placement.addWidget(self.placement_choice)
        self.positions = {}
        for key,title,value,low,high in [('zoom','Size',100,1,2000),('x','Horizontal',0,-500,500),('y','Vertical',0,-500,500),('rotation','Rotation',0,-360,360)]:
            control = Adjustment(title,value,low,high)
            control.changed.connect(self.move_image)
            control.slider.sliderReleased.connect(self.finish_placement)
            self.positions[key] = control
            placement.addWidget(control)
        row = QHBoxLayout()
        button('Reset',self.reset_placement,row)
        button('Done',self.close_placement,row)
        placement.addLayout(row)
        self.placement.setMinimumHeight(300)
        self.angle = Adjustment('Viewing angle',0,-100,100,tip='Sweep through the effect. This is a transition range, not a physical camera angle.')
        self.angle.changed.connect(self.preview_angle_changed)
        right.addWidget(self.angle)
        note = QLabel('Fast texture preview · game lighting and shape are approximate')
        self.preview_note = note
        note.setAlignment(Qt.AlignCenter)
        note.setObjectName('muted')
        right.addWidget(note)
        splitter.addWidget(preview)
        effectbox = QWidget()
        effects = QVBoxLayout(effectbox)
        self.case_box=QGroupBox('Plastic shell (simulated)')
        case_layout=QVBoxLayout(self.case_box)
        self.case_style=QComboBox();self.case_style.addItems(['Frosted / hazy','Clear / glossy'])
        self.case_style.currentIndexChanged.connect(self.changed);case_layout.addWidget(self.case_style)
        self.case_grip=QCheckBox('Use equipped grip tape');self.case_grip.setChecked(False)
        self.case_grip.setToolTip('Use the grip item equipped in ReSkate. Off shows the shell artwork on top.')
        self.case_grip.toggled.connect(self.changed);case_layout.addWidget(self.case_grip)
        self.case_tint=QPushButton('Shell tint');self.case_tint.clicked.connect(self.choose_case_tint);case_layout.addWidget(self.case_tint)
        self.case_tint_strength=Adjustment('Tint strength',35,0,100)
        self.case_haze=Adjustment('Internal blur',42,0,100)
        self.case_depth=Adjustment('Internal movement',30,0,100)
        for control in (self.case_tint_strength,self.case_haze,self.case_depth):
            control.changed.connect(self.changed);case_layout.addWidget(control)
        self.case_masks={}
        for kind,label in (('screw_mask','Screw placement'),('detail_mask','Moulded details')):
            row=QHBoxLayout();choose=QPushButton(label+' mask...');clear=QPushButton('Reset')
            choose.clicked.connect(lambda checked=False,k=kind:self.choose_case_mask(k))
            clear.clicked.connect(lambda checked=False,k=kind:self.clear_case_mask(k))
            row.addWidget(choose);row.addWidget(clear);case_layout.addLayout(row)
            name=QLabel();name.setWordWrap(True);case_layout.addWidget(name);self.case_masks[kind]=name
        hint=QLabel('Use full artwork-canvas masks. Screws: up to 16 separate white circles on black. Details: white adds raised plastic, black leaves it clear. A black mask removes the defaults. Actual trucks stay fixed.')
        hint.setWordWrap(True);case_layout.addWidget(hint)
        self.case_help=QLabel('Upload internal artwork. Plastic is simulated; the world is not visible through it.')
        self.case_help.setWordWrap(True)
        self.case_help.setMinimumWidth(0)
        case_layout.addWidget(self.case_help)
        effects.addWidget(self.case_box)
        import transparency_ui
        transparency_ui.install(self,effects,Adjustment)
        import jiggle_ui
        jiggle_ui.install(self,effects,Adjustment)
        shaker_ui.install(self,effects)
        self.crystal_box=QGroupBox('Cut crystal')
        crystal_layout=QVBoxLayout(self.crystal_box)
        self.crystal_tint=QPushButton('Crystal tint');self.crystal_tint.clicked.connect(self.choose_crystal_tint);crystal_layout.addWidget(self.crystal_tint)
        self.crystal_cuts=Adjustment('Cut amount',140,12,400)
        self.crystal_cuts.setToolTip('Fewer large facets or more small facets. Deterministic triangular cuts; the total is approximate.')
        self.crystal_cuts.changed.connect(self.changed);crystal_layout.addWidget(self.crystal_cuts)
        self.crystal_grip=QCheckBox('Use equipped grip tape');self.crystal_grip.setChecked(False);self.crystal_grip.toggled.connect(self.changed);crystal_layout.addWidget(self.crystal_grip)
        crystal_hint=QLabel('Artwork refracted through simulated crystal cuts. Uses the grip item equipped in ReSkate; exposed top artwork is static and mirrored. Requires SDEC 3.5.0 or newer.')
        crystal_hint.setWordWrap(True);crystal_layout.addWidget(crystal_hint);effects.addWidget(self.crystal_box)
        self.digital_box=QGroupBox('Display behaviour')
        digital_layout=QVBoxLayout(self.digital_box)
        self.eink_span=Adjustment('Refresh tilt range',155,20,200,tip='Wider ranges spread the original flash across more tilt. The page switches at full flash in either direction.')
        self.eink_span.spin.setSuffix('%')
        self.eink_span.spin.setSingleStep(5)
        self.eink_ghosting=Adjustment('Previous-page residue',5.5,0,30,tip='Faint pigment left by the previous page after refreshing.')
        self.glitch_style=QComboBox();self.glitch_style.addItems(['Scanline tearing','RGB breakup','Signal dropouts'])
        self.glitch_strength=Adjustment('Glitch intensity',70,0,100,tip='Strength of tearing, colour separation and corrupted lines.')
        self.glitch_density=Adjustment('Line count',180,20,240,tip='Higher values produce finer, smaller glitch lines.')
        self.glitch_speed=Adjustment('Updates per second',15,1,30,tip='How often the digital corruption changes. Does not change game frame rate.')
        for control in (self.eink_span,self.eink_ghosting,self.glitch_style,self.glitch_strength,self.glitch_density,self.glitch_speed):
            digital_layout.addWidget(control)
            (control.currentIndexChanged if control is self.glitch_style else control.changed).connect(self.changed)
        effects.addWidget(self.digital_box)
        self.glitch_colours=QComboBox();self.glitch_colours.addItems(['RGB colours','One colour','Two colours'])
        self.glitch_colours.currentIndexChanged.connect(self.changed);digital_layout.addWidget(self.glitch_colours)
        self.glitch_colour1=QPushButton('First glitch colour');self.glitch_colour2=QPushButton('Second glitch colour')
        self.glitch_colour1.clicked.connect(lambda:self.choose_glitch_colour('colour1'))
        self.glitch_colour2.clicked.connect(lambda:self.choose_glitch_colour('colour2'))
        digital_layout.addWidget(self.glitch_colour1);digital_layout.addWidget(self.glitch_colour2)
        self.strength = Adjustment('Depth strength',4,tip='Amount of parallax. Higher values move surfaces farther and can stretch newly revealed edges.')
        self.bands = Adjustment('Lens texture',100,tip='Fine view variation across the 112 lens bands. It changes edge detail, not a striped overlay. At low depth strength this is subtle; compare the enlarged crop. It does not brighten the material.')
        self.convergence = Adjustment('Stationary depth',50,tip='Depth map: the depth value that stays still. Layers: the share of movement assigned to the background.')
        for control in (self.strength,self.bands,self.convergence):
            effects.addWidget(control,1)
        self.layer_depth_controls=[]
        for title,value in [('Foreground depth',10),('Middle depth',45),('Background depth',90)]:
            control=Adjustment(title,value,0,100,tip='0 is nearest; 100 is farthest. Each image moves at its own depth. 50 is the stationary plane.')
            control.changed.connect(self.changed);effects.addWidget(control)
            self.layer_depth_controls.append(control)
        self.strength.changed.connect(self.changed)
        self.convergence.changed.connect(self.changed)
        self.bands.changed.connect(self.lens_changed)
        self.invert = QCheckBox('Reverse depth')
        self.lenticular = QCheckBox('Enable lenticular')
        self.lenticular.toggled.connect(self.changed)
        lensrow=QHBoxLayout()
        lensrow.addWidget(self.lenticular)
        self.lenticular_help=help_button('Adds lens banding and stepped transitions as the deck tilts. Leave off for smooth depth movement.',lensrow)
        effects.addLayout(lensrow)
        self.invert.toggled.connect(self.changed)
        effects.addWidget(self.invert)
        self.neon_method=QComboBox();self.neon_method.addItems(['Mask PNG','Pick a colour'])
        self.neon_method.currentIndexChanged.connect(self.changed);effects.addWidget(self.neon_method)
        self.neon_colour=button('Choose glow colour…',self.choose_neon_colour,effects)
        self.neon_tolerance=Adjustment('Colour tolerance',15,0,100,tip='Include colours close to the selected glow colour.')
        self.neon_brightness=Adjustment('Neon brightness',100,0,100,tip='100% matches the approved Neon C test. Black areas of the mask never glow.')
        for control in (self.neon_tolerance,self.neon_brightness):effects.addWidget(control);control.changed.connect(self.changed)
        disc_tattoo_ui.install(self, effects, Adjustment)
        legacy_effects_ui.install(self, effects, Adjustment)
        __import__('layer_finish_ui').install(self,effects,Adjustment)
        self.surface_box=QGroupBox('Optional surface finish')
        surface_form=QFormLayout(self.surface_box)
        self.lens_ridges=QCheckBox('Ridged lenticular plastic')
        self.lens_ridges.toggled.connect(self.changed);surface_form.addRow(self.lens_ridges)
        self.lens_ridge_strength=Adjustment('Plastic ridge strength',55,0,90)
        self.lens_ridge_strength.changed.connect(self.changed);surface_form.addRow(self.lens_ridge_strength)
        self.surface_shimmer=QCheckBox('White reflection shimmer')
        self.surface_shimmer.toggled.connect(self.changed);surface_form.addRow(self.surface_shimmer)
        self.surface_holo=QCheckBox('Holographic overlay (optional)')
        self.surface_holo.toggled.connect(self.changed);surface_form.addRow(self.surface_holo)
        self.surface_holo_strength=Adjustment('Holographic strength',35,0,100)
        self.surface_holo_strength.changed.connect(self.changed);surface_form.addRow(self.surface_holo_strength)
        self.surface_strength=Adjustment('Shimmer strength',35,0,100)
        self.surface_strength.changed.connect(self.changed);surface_form.addRow(self.surface_strength)
        self.smooth_depth=QCheckBox('Smooth depth gradients - larger textures')
        self.smooth_depth.toggled.connect(self.changed);surface_form.addRow(self.smooth_depth)
        self.surface_hint=QLabel('White shimmer is optional for every effect and needs the supplied finish renderer. Smooth depth gradients applies to smooth Depth Map and Ghost Rare exports; lenticular bands are preserved.')
        self.surface_hint.setWordWrap(True);surface_form.addRow(self.surface_hint);effects.addWidget(self.surface_box)
        self.ghost_box=QGroupBox('Ghost Rare finish areas')
        ghost_form=QFormLayout(self.ghost_box);self.ghost_area_controls={}
        for kind,title in (('silver','Silver'),('holo','Holo')):
            method=QComboBox();method.addItems(['Whole board','Mask PNG','Pick a colour'])
            method.currentIndexChanged.connect(self.changed);ghost_form.addRow(title+' area',method)
            mask_button=QPushButton('Choose '+kind+' mask...');mask_button.clicked.connect(lambda checked=False,k=kind:self.choose_ghost_mask(k));ghost_form.addRow('',mask_button)
            mask_name=QLabel();mask_name.setWordWrap(True);ghost_form.addRow('',mask_name)
            colour_button=QPushButton('Choose artwork colour...');colour_button.clicked.connect(lambda checked=False,k=kind:self.choose_ghost_colour(k));ghost_form.addRow('',colour_button)
            tolerance=Adjustment('Colour tolerance',15,0,100,tip='Include artwork colours near the selected colour.');tolerance.changed.connect(self.changed);ghost_form.addRow('',tolerance)
            self.ghost_area_controls[kind]=(method,mask_button,mask_name,colour_button,tolerance)
        ghost_help=QLabel('White mask areas receive the finish; black stays as artwork. Grey softens it. Silver and holo are independent. Requires SDEC core 2.1.0 from Thunderstore.')
        ghost_help.setWordWrap(True);ghost_help.setMinimumHeight(100);ghost_form.addRow(ghost_help);effects.addWidget(self.ghost_box)
        self.ink_background=button('Background ink colour...',lambda:self.choose_ink_colour('background_colour'),effects)
        self.ink_revealed=button('Revealed ink colour...',lambda:self.choose_ink_colour('revealed_colour'),effects)
        self.ink_showthrough=Adjustment('Graphic show-through',0,0,100,tip='0% shows only the two ink colours; 100% shows the original graphic. Applies to both ink states.')
        effects.addWidget(self.ink_showthrough);self.ink_showthrough.changed.connect(self.changed)
        self.ink_strength=Adjustment('Mask strength',100,0,100,tip='Reduce how strongly white mask areas receive the ink reveal. Saved into the exported mask.')
        self.ink_contrast=Adjustment('Mask contrast',100,0,400,tip='Increase to sharpen grey mask boundaries; decrease for a softer mask. 100% preserves the original mask.')
        self.ink_invert=QCheckBox('Invert reveal mask')
        for control in (self.ink_strength,self.ink_contrast):
            effects.addWidget(control);control.changed.connect(self.changed)
        effects.addWidget(self.ink_invert);self.ink_invert.toggled.connect(self.changed)
        self.finish_hint=QLabel()
        self.finish_hint.setWordWrap(True)
        self.finish_hint.setAlignment(Qt.AlignTop|Qt.AlignLeft)
        effects.addWidget(self.finish_hint)
        inspector_layout.addWidget(effectbox)
        inspector_layout.addWidget(self.placement)
        inspector_layout.addStretch()
        self.inspectors = QScrollArea()
        self.inspectors.setWidgetResizable(True)
        self.inspectors.setWidget(inspector_pane)
        self.inspectors.setMinimumWidth(310)
        splitter.addWidget(self.inspectors)
        splitter.setSizes([300,480,340])
        splitter.setStretchFactor(0,0)
        splitter.setStretchFactor(1,1)
        splitter.setStretchFactor(2,0)
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter,1)
        footer = QHBoxLayout()
        disclaimer = QLabel('<u>DISCLAIMER</u>')
        disclaimer.setToolTip("If something breaks, please report it.\nIn-game shadows and banding are known issues\nand are being worked on.")
        footer.addWidget(disclaimer)
        dependency=QLabel('In-game effects require <a style="color:#91baff" href="https://thunderstore.io/c/reskate/p/IdolRiot/Sofis_Deck_Effect_Core/">SDEC: Sofis Deck Effect Core</a>.')
        dependency.setTextInteractionFlags(Qt.LinksAccessibleByMouse|Qt.LinksAccessibleByKeyboard)
        dependency.setOpenExternalLinks(True);dependency.setWordWrap(True);outer.addWidget(dependency)

        self.status = QLabel('Choose artwork to begin.')
        self.status.setObjectName('muted')
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        footer.addWidget(self.status,1)
        footer.addWidget(QLabel(self.quote))
        outer.addLayout(footer)
        file_actions = [('Open project…',self.open_project,QKeySequence.StandardKey.Open),
                        ('Save',self.save_project,QKeySequence.StandardKey.Save),
                        ('Save As…',self.save_project_as,QKeySequence.StandardKey.SaveAs),
                        ('Export setup…',lambda:self.native_export_options(True),None),
                        ('Convert older packs for SDEC…',self.update_fbmods,None)]
        for name,items in [('File',file_actions),
                           ('Deck',[('Add deck',self.add_deck,None),('Remove selected',lambda:self.remove_deck(self.selected),None)]),
                           ('View',[('Enlarge preview',self.enlarge,None)]),
                           ('Help',[('Guide',self.guide,None)])]:
            menu = self.menuBar().addMenu(name)
            for text,handler,shortcut in items:
                action = menu.addAction(text,handler)
                if shortcut:
                    action.setShortcuts(shortcut)
                if name=='Deck' and text=='Remove selected':
                    self.remove_action=action
            if name == 'File':
                menu.addSeparator()
                self.legacy_effects_action = menu.addAction('Enable legacy effects')
                self.legacy_effects_action.setCheckable(True)
                self.legacy_effects_action.setChecked(self.legacy_effects_enabled)
                self.legacy_effects_action.toggled.connect(self.toggle_legacy_effects)

    def refresh_effect_choices(self, selected_mode):
        choices = dict(MODES)
        if self.legacy_effects_enabled:
            choices.update(legacy_effects_ui.MODES)
        elif selected_mode in legacy_effects_ui.MODES:
            choices[selected_mode] = legacy_effects_ui.MODES[selected_mode]
        with QSignalBlocker(self.mode):
            self.mode.clear()
            for mode, label in choices.items():
                self.mode.addItem(label, mode)
            self.mode.setCurrentIndex(self.mode.findData(selected_mode))
        if hasattr(self, 'effect_picker'):
            with QSignalBlocker(self.effect_picker):
                self.effect_picker.clear()
                self.effect_picker.addItem('Choose an effect…')
                self.effect_picker.addItems(list(choices.values()))

    def toggle_legacy_effects(self, enabled):
        self.legacy_effects_enabled = enabled
        QSettings('hypnomalice','ReSkate Deck Tool').setValue('effects/enable_legacy', enabled)
        self.refresh_effect_choices(self.current()['mode'])
        self.update_mode()

    def current(self):
        return self.decks[self.selected]

    def remember(self):
        if self.loading:
            return
        d = self.current()
        if self.mode.currentData()=='shaker' and 'shaker' not in d:
            self.fit.blockSignals(True);self.fit.setCurrentText('Crop to fill');self.fit.blockSignals(False)
        d.update(name=self.name.text(),author=self.author.text(),mode=self.mode.currentData(),lenticular=self.lenticular.isChecked(),fit=self.fit.currentText(),background_fit=self.backfit.currentText(),
            depth=dict(strength=self.strength.value()/100,convergence=self.convergence.value()/100,bands=self.bands.value()/100,invert=self.invert.isChecked()),
            animation=dict(quality=(1,2,4)[self.quality.currentIndex()]),wood_tint=d.get('wood_colour',d.get('wood_tint') or '#b98a56') if self.wood_mode.currentIndex() else None,wood_intensity=self.intensity.value()/100)
        disc_tattoo_ui.remember(self, d)
        legacy_effects_ui.remember(self, d)
        d['lenticular_ridges']=self.lens_ridges.isChecked();d['ridge_strength']=self.lens_ridge_strength.value()/100
        __import__('layer_finish_ui').remember(self,d)
        d['surface_finish']=dict(shimmer=self.surface_shimmer.isChecked(),strength=self.surface_strength.value()/100,smooth_depth=self.smooth_depth.isChecked(),holographic=self.surface_holo.isChecked(),holo_strength=self.surface_holo_strength.value()/100)
        d['neon']=dict(selection='colour' if self.neon_method.currentIndex() else 'mask',colour=d.get('neon',{}).get('colour','#00dfff'),tolerance=self.neon_tolerance.value()/100,brightness=self.neon_brightness.value()/100)
        for kind,(method,mask_button,mask_name,colour_button,tolerance) in self.ghost_area_controls.items():
            cfg=d.setdefault('ghost',{}).setdefault(kind,{})
            cfg.update(selection=('all','mask','colour')[method.currentIndex()],tolerance=tolerance.value()/100)
        __import__('jiggle_ui').remember(self,d)
        __import__('shaker_ui').remember(self,d)
        __import__('transparency_ui').remember(self,d)
        d['eink']=dict(span=self.eink_span.value()/100,ghosting=self.eink_ghosting.value()/100)
        d['glitch']=dict(preset=('tearing','rgb','dropout')[self.glitch_style.currentIndex()],strength=self.glitch_strength.value()/100,density=self.glitch_density.value(),speed=self.glitch_speed.value(),colour_mode=('rgb','one','two')[self.glitch_colours.currentIndex()],colour1=d.get('glitch',{}).get('colour1','#ff1744'),colour2=d.get('glitch',{}).get('colour2','#00e5ff'))
        d['ink']=dict(background_colour=d.get('ink',{}).get('background_colour','#242c42'),revealed_colour=d.get('ink',{}).get('revealed_colour','#88c0d3'),showthrough=self.ink_showthrough.value()/100,strength=self.ink_strength.value()/100,contrast=self.ink_contrast.value()/100,invert=self.ink_invert.isChecked())
        d['layer_depths']=[control.value()/100 for control in self.layer_depth_controls]

    def workspace(self):
        self.remember()
        return copy.deepcopy(dict(version=7,selected=self.selected,decks=self.decks))

    def draw_tabs(self):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for d in self.decks:
            self.tabs.addTab(d['name'] or 'Untitled deck')
        self.tabs.setCurrentIndex(self.selected)
        self.tabs.blockSignals(False)
        if hasattr(self,'deck_list'):
            self.deck_list.blockSignals(True)
            self.deck_list.clear();self.deck_list.addItems([d['name'] or 'Untitled deck' for d in self.decks])
            self.deck_list.setCurrentRow(self.selected);self.deck_list.blockSignals(False)
            if hasattr(self,'deck_search'):
                self.refresh_deck_filter()
        self.project_library.sync()
        self.update_export_controls()

    def refresh_deck_filter(self,*args):
        query = self.deck_search.text().strip().casefold()
        matching = []
        for index, deck in enumerate(self.decks):
            item = self.deck_list.item(index)
            name = deck['name'] or 'Untitled deck'
            matches = query in name.casefold()
            if matches:
                matching.append(index)
            pinned = not matches and index == self.selected
            item.setText(f'{name} · Selected' if pinned else name)
            item.setToolTip(f'{name} is selected and outside the search results.' if pinned else name)
            item.setHidden(not matches and not pinned)
        matched,total = len(matching),self.deck_list.count()
        if not query:
            self.deck_count.setText(f'{total} deck' if total==1 else f'{total} decks')
        elif self.selected not in matching:
            count = f'{matched} of {total} match' if matched else 'No matches'
            self.deck_count.setText(f'{count}. Showing the selected deck too.')
        else:
            self.deck_count.setText(f'{matched} of {total} match')

    def update_artwork_prompt(self):
        if not hasattr(self,'preview_prompt'):
            return
        deck=self.current()
        chosen=deck.get('effect_chosen',any(deck['images']))
        issue=artwork_issue(deck,for_export=True)
        if not chosen and not any(deck['images']):
            self.preview_action.setText('Choose an effect…')
            self.preview_prompt_text.setText('')
        elif issue:
            _,_,label,path=issue
            if path:
                self.preview_prompt_text.setText(f'{Path(path).name} is missing.')
                self.preview_action.setText(f'Relink {label.lower()}…')
            else:
                self.preview_prompt_text.setText('Choose a depth map for export, or select Flat artwork in Artwork.'
                                                 if disc_tattoo.waiting_for_depth(deck) and issue[1]==1 else '')
                self.preview_action.setText(f'Add {label.lower()}…')
        self.preview_prompt_text.setVisible(bool(self.preview_prompt_text.text()))
        self.preview_action.setEnabled(not self.busy)
        self.preview_prompt.setVisible(not chosen and not any(deck['images']) or issue is not None)

    def open_artwork_prompt(self):
        deck = self.current()
        if self.busy:
            return
        self.project_library.show_editor()
        if not deck.get('effect_chosen',any(deck['images'])) and not any(deck['images']):
            self.inspector_tabs.setCurrentWidget(self.info_scroll)
            self.effect_picker.setFocus()
            self.effect_picker.showPopup()
            return
        issue=artwork_issue(deck,for_export=True)
        if not issue:
            self.update_artwork_prompt()
            return
        self.relink_artwork(issue)

    def relink_artwork(self,issue):
        deck = self.current()
        kind,index,label,path=issue
        if kind=='piece':
            self.inspector_tabs.setCurrentWidget(self.inspectors)
            control=self.shaker_rows[index]['button']
            self.inspectors.ensureWidgetVisible(control)
            control.click()
            return
        self.inspector_tabs.setCurrentWidget(self.artwork_scroll)
        if kind=='image':
            self.artwork_scroll.ensureWidgetVisible(self.image_buttons[index])
            self.choose(index)
        elif kind=='middle':
            self.artwork_scroll.ensureWidgetVisible(self.middle_panel)
            self.choose_middle()
        else:
            replacement,_=QFileDialog.getOpenFileName(self,f'Relink {label.lower()}',
                str(Path(path).parent) if path else '', 'Images (*.png *.jpg *.jpeg *.webp *.bmp)')
            if replacement:
                deck['extra_images'][index]=replacement
                self.changed()

    def load_stock_cache(self,path,quiet=False):
        try:
            model = stock_preview.StockBoard(path)
        except (OSError, ValueError) as error:
            if not quiet:
                QMessageBox.warning(self,'Stock board cache',str(error))
            return False
        self.board.stock_model = model
        if self.large:
            self.large_board.stock_model = model
        return True

    def choose_stock_cache(self):
        location=QFileDialog.getExistingDirectory(self,'Choose local stock board cache')
        if location and self.load_stock_cache(location):
            self.stock_preview_enabled.setChecked(True)
            self.view_mode.setCurrentText('3D')
            self.render_reset()

    def apply_deck(self):
        if self.placement_open:
            self.close_placement()
        self.loading = True
        d = self.current()
        self.name.setText(d['name'])
        if hasattr(self,'link_transforms'):
            self.link_transforms.setChecked(d.get('link_transforms',d['mode'] in ('depth','ghost','cd','legacy_cd')))
        self.author.setText(d.get('author',''))
        self.refresh_effect_choices(d['mode'])
        self.fit.setCurrentText(d.get('fit','Stretch'))
        self.backfit.setCurrentText(d.get('background_fit','Crop to fill'))
        self.quality.setCurrentIndex({1:0,2:1,4:2}.get(d.get('animation',{}).get('quality',2),1))
        settings = d.get('depth',{})
        for key,default in [('strength',.04),('convergence',.5),('bands',1)]:
            getattr(self,key).set_value(settings.get(key,default)*100)
        self.invert.setChecked(settings.get('invert',False))
        import digital_finish
        import case_finish
        cc=case_finish.settings(d.get('case'));self.case_style.setCurrentIndex(0 if cc['finish']=='frosted' else 1)
        self.case_grip.setChecked(cc['grip_tape'])
        for key,label in self.case_masks.items():label.setText(Path(cc[key]).name if cc.get(key) else 'Default arrangement')
        self.case_tint_strength.set_value(cc['tint_strength']*100);self.case_haze.set_value(cc['haze']*100);self.case_depth.set_value(cc['depth']/.0006)
        self.case_tint.setText('Shell tint '+cc['tint'])
        __import__('jiggle_ui').apply(self,d)
        __import__('shaker_ui').apply(self,d)
        import crystal_finish
        crystal=crystal_finish.settings(d.get('crystal'));self.crystal_tint.setText('Crystal tint '+crystal['tint']);self.crystal_cuts.set_value(crystal['cuts']);self.crystal_grip.setChecked(crystal['grip_tape'])
        __import__('transparency_ui').apply(self,d)
        ec=digital_finish.settings('eink',d.get('eink'));gc=digital_finish.settings('glitch',d.get('glitch'))
        self.eink_span.set_value(ec['span']*100);self.eink_ghosting.set_value(ec['ghosting']*100)
        self.glitch_style.setCurrentIndex(list(digital_finish.PRESETS).index(gc['preset']))
        self.glitch_colours.setCurrentIndex(('rgb','one','two').index(gc['colour_mode']))
        self.glitch_colour1.setText('First colour '+gc['colour1']);self.glitch_colour2.setText('Second colour '+gc['colour2'])
        self.glitch_strength.set_value(gc['strength']*100);self.glitch_density.set_value(gc['density']);self.glitch_speed.set_value(gc['speed'])
        disc_tattoo_ui.apply(self, d)
        legacy_effects_ui.apply(self, d)
        self.lens_ridges.setChecked(d.get('lenticular_ridges',True));self.lens_ridge_strength.set_value(d.get('ridge_strength',.55)*100)
        __import__('layer_finish_ui').apply(self,d)
        surface=surface_finish.settings(d.get('surface_finish'));self.surface_shimmer.setChecked(surface['shimmer']);self.surface_strength.set_value(surface['strength']*100);self.smooth_depth.setChecked(surface['smooth_depth'])
        self.surface_holo.setChecked(surface['holographic']);self.surface_holo_strength.set_value(surface['holo_strength']*100)
        ink=d.get('ink',{})
        self.ink_showthrough.set_value(ink.get('showthrough',0)*100)
        self.ink_strength.set_value(ink.get('strength',1)*100)
        self.ink_contrast.set_value(ink.get('contrast',1)*100)
        self.ink_invert.setChecked(ink.get('invert',False))
        neon=d.get('neon',{})
        self.neon_method.setCurrentIndex(1 if neon.get('selection')=='colour' else 0)
        self.neon_tolerance.set_value(neon.get('tolerance',.15)*100)
        self.neon_brightness.set_value(neon.get('brightness',1)*100)
        for kind,(method,mask_button,mask_name,colour_button,tolerance) in self.ghost_area_controls.items():
            cfg=d.get('ghost',{}).get(kind,{})
            method.setCurrentIndex({'all':0,'mask':1,'colour':2}.get(cfg.get('selection','all'),0))
            tolerance.set_value(cfg.get('tolerance',.15)*100)
        self.lenticular.setChecked(d.get('lenticular',True))
        for control,value in zip(self.layer_depth_controls,d.get('layer_depths',(.1,.45,.9))):control.set_value(value*100)
        self.wood_mode.setCurrentIndex(1 if d.get('wood_tint') else 0)
        self.intensity.set_value(d.get('wood_intensity',1)*100)
        self.placement_index = None
        self.loading = False
        self.draw_tabs()
        self.update_mode()
        self.schedule(clear=True)
        self.wood_changed()

    def update_mode(self):
        mode = self.mode.currentData()
        self.spring_box.setVisible(mode == 'jiggle')
        if hasattr(self,'effect_picker'):
            self.link_transforms.blockSignals(True)
            self.link_transforms.setChecked(self.current().get('link_transforms',mode in ('depth','ghost','cd','legacy_cd')))
            self.link_transforms.blockSignals(False)
            chosen=self.current().get('effect_chosen',any(self.current().get('images',[])))
            self.effect_picker.blockSignals(True)
            self.effect_picker.setCurrentIndex(self.mode.currentIndex()+1 if chosen else 0)
            self.effect_picker.blockSignals(False)
            self.inspector_tabs.setVisible(chosen or hasattr(self,'deck_rail'))
        names = {'shaker':('Background artwork','Unused'),'jiggle':('Artwork','Depth map (optional)'), 'glass':('Bottom label' if self.current().get('glass',{}).get('finish')=='liquid' else 'Embedded artwork','Unused'), 'crystal':('Embedded artwork','Unused'),'case':('Internal artwork','Unused'),'eink':('Page 1','Page 2'),'glitch':('Artwork','Unused'),'classic':('Image A','Image B'),'depth':('Colour image','Depth map'),'ghost':('Colour image','Depth map'),'cd':('Artwork','Depth map'),'legacy_cd':('Artwork','Depth map'),'liquid':('Front image (transparent PNG)','Background'),'layers':('Foreground (transparency supported)','Background'),'gif':('Animation','Unused'),'metal':('Graphic','Unused'),'ink':('Graphic','Reveal mask (white reveals ink)'),'window':('Front frame (transparent PNG)','Background'),'neon':('Artwork','Glow mask (white glows, black stays unlit)')}[mode]
        self.lenticular.setVisible(mode in ('depth','layers'))
        self.lenticular_help.setVisible(mode in ('depth','layers'))
        self.lenticular.setEnabled(not self.busy)
        disc_depth = mode == 'cd' and disc_tattoo.project_settings(self.current())['depth_mode'] == 'mask'
        self.image_buttons[1].setText('Choose depth map…' if mode=='cd' else 'Upload second layer…')
        self.clear_disc_depth_button.setVisible(mode=='cd')
        self.clear_disc_depth_button.setEnabled(bool(self.current()['images'][1]))
        for i,label in enumerate(self.image_labels):
            label.setText('Depth map (optional for flat artwork)' if mode == 'cd' and i == 1 else names[i])
            self.image_names[i].setText(Path(self.current()['images'][i]).name if self.current()['images'][i] else '')
            label.setBuddy(self.image_names[i])
            self.image_buttons[i].setAccessibleName(f'Choose {label.text().lower()}')
            for w in (label,self.image_names[i],self.image_buttons[i]):
                w.setVisible(i==0 or (mode not in ('gif','metal','glitch','glass','case','crystal','shaker') and not (mode=='neon' and self.neon_method.currentIndex()==1)))
        for w in (self.auto_button,self.auto_help):
            w.setVisible(mode in ('depth','ghost','cd','legacy_cd'))
        self.case_box.setVisible(False)
        self.crystal_box.setVisible(False)
        self.transparency_box.setVisible(mode in ('glass','case','crystal','shaker'))
        if mode in ('glass','case','crystal','shaker') and (self._transparency_mode!=('glass' if mode=='shaker' else mode) or getattr(self,'_transparency_is_shaker',False)!=(mode=='shaker')):
            was_loading=self.loading;self.loading=True
            __import__('transparency_ui').apply(self,self.current())
            self.loading=was_loading
        self.jiggle_box.setVisible(mode=='jiggle')
        self.shaker_box.setVisible(mode=='shaker')
        self.shaker_toolbar.setVisible(mode=='shaker')
        if mode=='jiggle' and self.view_mode.currentText()!='3D':self.view_mode.setCurrentText('3D')
        self.case_haze.setEnabled(self.case_style.currentIndex()==0 and not self.busy)
        self.digital_box.setVisible(mode in ('eink','glitch'))
        for control in (self.eink_span,self.eink_ghosting):control.setVisible(mode=='eink')
        for control in (self.glitch_style,self.glitch_strength,self.glitch_density,self.glitch_speed):control.setVisible(mode=='glitch')
        self.multi_panel.setVisible(mode=='classic')
        if mode=='classic':
            selected=self.picture_list.currentRow();self.picture_list.clear()
            for i,path in enumerate([*self.current()['images'],*self.current().get('extra_images',[])]):self.picture_list.addItem(f'{i+1}. '+(Path(path).name if path else 'Choose image'))
            self.picture_list.setCurrentRow(max(0,selected))
        self.neon_method.setVisible(mode=='neon');self.neon_colour.setVisible(mode=='neon' and self.neon_method.currentIndex()==1)
        self.neon_tolerance.setVisible(mode=='neon' and self.neon_method.currentIndex()==1);self.neon_brightness.setVisible(mode=='neon')
        self.quality.setVisible(mode=='gif')
        self.backfit.setVisible(mode=='layers')
        self.backfit_label.setVisible(mode=='layers')
        three=mode=='layers' and bool(self.current().get('middle_image'))
        self.middle_panel.setVisible(mode in ('layers','window'))
        self.middle_label.setText('Object layer (optional · transparent PNG)' if mode=='window' else 'Middle layer (optional · transparency supported)')
        self.middle_name.setText(Path(self.current()['middle_image']).name if self.current().get('middle_image') else '')
        for control in self.layer_depth_controls:control.setVisible(three)
        self.convergence.setVisible(not three)
        count=1 if mode in ('metal','glitch','glass','case','crystal','shaker') else 3 if (three or mode=='window' and self.current().get('middle_image')) else 2
        placement_labels=['Artwork'] if mode in ('glass','case','crystal','shaker') or (mode=='cd' and not disc_depth) else ['Artwork','Depth map'] if mode in ('depth','ghost','cd','legacy_cd') else ['Animation'] if mode=='gif' else ['Graphic'] if mode=='metal' else ['Front frame','Background','Object layer'][:count] if mode=='window' else ['Front image','Background'] if mode=='liquid' else ['Foreground','Background','Middle layer'] if three else ['First image','Second image']
        if [self.placement_choice.itemText(i) for i in range(self.placement_choice.count())]!=placement_labels:
            self.placement_choice.blockSignals(True)
            self.placement_choice.clear();self.placement_choice.addItems(placement_labels)
            self.placement_choice.blockSignals(False)
            self.placement_index=None
        for w in (self.strength,self.bands,self.convergence,self.invert):
            w.setEnabled(mode in ('depth','layers','ghost','cd') and not self.busy)
        self.bands.setEnabled(mode in ('depth','layers') and self.lenticular.isChecked() and not self.busy)
        self.bands.setVisible(mode in ('depth','layers') and self.lenticular.isChecked())
        for w in (self.strength,self.convergence,self.invert):
            w.setVisible(mode in ('depth','layers','ghost') and not (three and w==self.convergence))
        if mode=='legacy_cd':
            self.invert.setVisible(True)
            self.invert.setEnabled(not self.busy)
        for control in (self.ink_background,self.ink_revealed,self.ink_showthrough,self.ink_strength,self.ink_contrast,self.ink_invert):
            control.setVisible(mode=='ink');control.setEnabled(not self.busy)
        self.surface_strength.setEnabled(self.surface_shimmer.isChecked() and not self.busy)
        self.smooth_depth.setVisible(False)
        self.smooth_depth.setEnabled(not self.busy and (mode=='ghost' or mode=='depth' and not self.lenticular.isChecked()))
        cd_on=mode=='cd'
        disc_tattoo_ui.update(self, cd_on)
        legacy_effects_ui.update(self, mode)
        self.surface_box.setVisible(mode not in ('cd','legacy_cd','glass','case','crystal','jiggle','shaker'))
        __import__('layer_finish_ui').update(self)
        holo_supported=mode in ('depth','layers')
        self.surface_holo.setVisible(holo_supported);self.surface_holo_strength.setVisible(holo_supported)
        self.surface_holo_strength.setEnabled(self.surface_holo.isChecked() and not self.busy)
        self.glitch_colours.setVisible(mode=='glitch')
        self.glitch_colour1.setVisible(mode=='glitch' and self.glitch_colours.currentIndex()>0)
        self.glitch_colour2.setVisible(mode=='glitch' and self.glitch_colours.currentIndex()==2)
        self.lens_ridges.setVisible(mode=='classic');self.lens_ridge_strength.setVisible(mode=='classic')
        self.lens_ridge_strength.setEnabled(self.lens_ridges.isChecked() and not self.busy)
        self.ghost_box.setVisible(mode=='ghost' and not cd_on)
        if cd_on:self.preview_title.setText('Disc Tattoo preview · approximate lighting')
        exact_preview=mode not in ('cd','legacy_cd') and not surface_finish.smooth_depth(self.current())
        self.export_preview.setEnabled(exact_preview and not self.busy)
        self.export_preview.setVisible(exact_preview)
        if not exact_preview and self.export_preview.isChecked():self.export_preview.setChecked(False)
        for kind,(method,mask_button,mask_name,colour_button,tolerance) in self.ghost_area_controls.items():
            cfg=self.current().get('ghost',{}).get(kind,{})
            mask_button.setVisible(method.currentIndex()==1);mask_name.setVisible(method.currentIndex()==1)
            mask_name.setText(Path(cfg['mask']).name if cfg.get('mask') else 'No mask selected')
            colour_button.setVisible(method.currentIndex()==2);tolerance.setVisible(method.currentIndex()==2)
        self.finish_hint.setVisible(mode in ('classic','metal','ink','window','neon'))
        self.finish_hint.setText({'classic':'Choose two to eight pictures, then use Move up / Move down to set their viewing order. Fine lens bands and slight overlap match the original lenticular effect.',
            'neon':'White mask areas glow in the artwork colour; black stays unlit. Greys reduce the glow. The colour picker creates a mask automatically. Preview glow is illustrative; game bloom varies.',
            'metal':'Sparkle changes with viewing angle. Choose one graphic image.',
            'ink':'The mask controls the transition between background and revealed ink. Graphic show-through blends your artwork into both colours. Custom colours require SDEC core 1.4.0 or the updated PSDEC package.',
            'window':'Use a transparent front frame to reveal the recessed background. The optional object sits between them.'}.get(mode,''))
        self.convergence.title.setText('Background motion' if mode=='layers' else 'Stationary depth')
        self.swap_button.setEnabled(mode=='classic')
        self.swap_button.setVisible(mode=='classic')
        self.detail_toggle.setEnabled(mode in ('depth','layers') and self.lenticular.isChecked())
        self.detail_toggle.setVisible(mode in ('depth','layers') and self.lenticular.isChecked())
        self.placement_choice.setEnabled(mode not in ('gif','neon'))
        if mode in ('depth','ghost','cd','gif','neon'):
            self.placement_choice.setCurrentIndex(0)

    def choose_ghost_mask(self,kind):
        path,_=QFileDialog.getOpenFileName(self,'Choose '+kind+' finish mask',filter='Mask images (*.png *.webp *.tif *.tiff *.bmp)')
        if path:
            self.current().setdefault('ghost',{}).setdefault(kind,{})['mask']=path
            self.changed()

    def choose_ghost_colour(self,kind):
        cfg=self.current().setdefault('ghost',{}).setdefault(kind,{})
        colour=QColorDialog.getColor(QColor(cfg.get('colour','#ffffff')),self,'Choose artwork colour for '+kind)
        if colour.isValid():cfg['colour']=colour.name();self.changed()

    def choose_ink_colour(self,key):
        defaults={'background_colour':'#242c42','revealed_colour':'#88c0d3'}
        cfg=self.current().setdefault('ink',{})
        colour=QColorDialog.getColor(QColor(cfg.get(key,defaults[key])),self,'Choose '+('background' if key=='background_colour' else 'revealed')+' ink colour')
        if colour.isValid():cfg[key]=colour.name();self.changed()

    def choose_case_mask(self,key):
        path,_=QFileDialog.getOpenFileName(self,'Choose case '+key.replace('_',' '),filter='Mask images (*.png *.webp *.tif *.tiff *.bmp)')
        if path:
            try:
                import case_finish
                if key=='screw_mask':case_finish.screw_positions(path)
                else:
                    with Image.open(path) as im:im.verify()
            except Exception as exc:
                QMessageBox.warning(self,'Cannot use mask',str(exc));return
            self.current().setdefault('case',{})[key]=path
            self.case_masks[key].setText(Path(path).name);self.changed()

    def clear_case_mask(self,key):
        self.current().setdefault('case',{})[key]=None
        self.case_masks[key].setText('Default arrangement');self.changed()

    def choose_crystal_tint(self):
        cfg=self.current().setdefault('crystal',{})
        colour=QColorDialog.getColor(QColor(cfg.get('tint','#c5e4fa')),self,'Crystal tint')
        if colour.isValid():cfg['tint']=colour.name();self.crystal_tint.setText('Crystal tint '+colour.name());self.changed()

    def choose_case_tint(self):
        cfg=self.current().setdefault('case',{})
        colour=QColorDialog.getColor(QColor(cfg.get('tint','#d9e6e7')),self,'Choose shell tint')
        if colour.isValid():cfg['tint']=colour.name();self.case_tint.setText('Shell tint '+colour.name());self.changed()

    def choose_glitch_colour(self,key):
        cfg=self.current().setdefault('glitch',{})
        colour=QColorDialog.getColor(QColor(cfg.get(key,'#ff1744' if key=='colour1' else '#00e5ff')),self,'Choose glitch colour')
        if colour.isValid():
            cfg[key]=colour.name()
            (self.glitch_colour1 if key=='colour1' else self.glitch_colour2).setText(('First colour ' if key=='colour1' else 'Second colour ')+colour.name())
            self.changed()

    def choose_neon_colour(self):
        colour=QColorDialog.getColor(QColor(self.current().get('neon',{}).get('colour','#00dfff')),self,'Choose artwork colour to glow')
        if colour.isValid():self.current().setdefault('neon',{})['colour']=colour.name();self.changed()

    def choose_pictures(self):
        paths,_=QFileDialog.getOpenFileNames(self,'Choose 2–8 lenticular pictures',filter='Images (*.png *.jpg *.jpeg *.webp *.bmp)')
        if not paths:return
        if not 2<=len(paths)<=8:QMessageBox.warning(self,'Picture count','Choose between two and eight pictures.');return
        self.set_pictures(paths)

    def set_pictures(self,paths):
        self.current()['images']=paths[:2];self.current()['extra_images']=paths[2:]
        self.current()['placement']=[dict(zoom=1,x=0,y=0),dict(zoom=1,x=0,y=0)]
        self.changed()

    def move_picture(self,offset):
        paths=[*self.current()['images'],*self.current().get('extra_images',[])]
        index=self.picture_list.currentRow();other=index+offset
        if index<0 or not 0<=other<len(paths):return
        paths[index],paths[other]=paths[other],paths[index];self.set_pictures(paths);self.picture_list.setCurrentRow(other)

    def remove_picture(self):
        paths=[*self.current()['images'],*self.current().get('extra_images',[])]
        index=self.picture_list.currentRow()
        if len(paths)<=2:QMessageBox.information(self,'Two pictures needed','A lenticular deck needs at least two pictures.');return
        if index>=0:paths.pop(index);self.set_pictures(paths)

    def changed(self,*args):
        if self.loading or self.busy:
            return
        self.remember()
        self.update_mode()
        self.schedule()

    def mode_changed(self,*args):
        if self.loading:
            return
        self.remember()
        mode = self.current()['mode']
        if not self.legacy_effects_enabled and mode in MODES and self.mode.count() > len(MODES):
            self.refresh_effect_choices(mode)
        self.update_mode()
        self.schedule(clear=True)

    def rename(self):
        self.remember()
        self.tabs.setTabText(self.selected,self.name.text() or 'Untitled deck')
        if hasattr(self,'deck_search'):
            self.refresh_deck_filter()
        self.project_library.refresh_current()
        self.update_export_controls()

    def add_deck(self):
        if self.busy:
            return
        self.project_library.show_editor()
        self.remember()
        number = len(self.decks)+1
        while any(d['name']==f'My deck {number}' for d in self.decks):
            number += 1
        self.decks.append(default_deck(f'My deck {number}'))
        self.selected = len(self.decks)-1
        if hasattr(self,'deck_search'):
            self.deck_search.clear()
        self.apply_deck()
        self.inspector_tabs.setCurrentWidget(self.info_scroll)

    def select_deck(self,index):
        if index<0 or index==self.selected or self.loading:
            return
        if self.busy:
            self.draw_tabs()
            return
        self.remember()
        self.selected = index
        self.apply_deck()

    def remove_deck(self,index):
        if self.busy or len(self.decks)==1 or not 0<=index<len(self.decks):
            return
        self.remember()
        name = self.decks[index]['name'] or 'Untitled deck'
        if QMessageBox.question(self,'Remove deck',f'Remove “{name}” from this project? Its source images will be kept.')!=QMessageBox.Yes:
            return
        del self.decks[index]
        self.selected = max(0,min(self.selected-(index<self.selected),len(self.decks)-1))
        self.apply_deck()

    def choose(self,index):
        title = 'Choose Disc Tattoo depth map' if index==1 and self.current()['mode']=='cd' else 'Choose image'
        existing = self.current()['images'][index]
        location = str(Path(existing).parent) if existing else ''
        path,_ = QFileDialog.getOpenFileName(self,title,location,'Images (*.gif *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if path:
            self.current()['images'][index] = path
            self.update_mode()
            self.schedule()

    def clear_disc_depth(self):
        self.current()['images'][1] = None
        self.changed()

    def swap(self):
        self.current()['images'].reverse()
        self.current()['placement'].reverse()
        self.update_mode()
        self.schedule()

    def choose_middle(self):
        path,_=QFileDialog.getOpenFileName(self,'Choose middle layer','','Images (*.png *.webp *.tif *.tiff *.jpg *.jpeg *.bmp)')
        if path:
            self.current()['middle_image']=path;self.update_mode();self.schedule(clear=True)

    def clear_middle(self):
        self.current()['middle_image']=None;self.update_mode();self.schedule(clear=True)

    def schedule(self,clear=False):
        self.invalidate_export_preview()
        self.revision += 1
        self.pending = None
        self.gif_cache.clear()
        self.last_key = None
        if clear:
            if hasattr(self,'animation_timer'):self.animation_timer.stop()
            self.frame_renderer = self.frame_renderer_key = None
            self.last_detail_key = None
            self.live_placement = False
            self.placement_sources = self.placement_source_key = None
            self.renderer = self.detail_renderer = self.clip = None
            self.lens_source_key = self.clip_path = None
            self.display_revision = -1
            self.board.frame = None
            self.board.stock_artwork = None
            self.board.stock_glass = None
            self.board.update()
            self.thumb.clear()
            for _,image in self.detail_images:
                image.setPixmap(None)
            if self.large:
                self.large_board.frame = None
                self.large_board.stock_artwork = None
                self.large_board.stock_glass = None
                self.large_board.update()
        self.update_inspectors()
        self.update_artwork_prompt()
        self.update_export_controls()
        self.project_library.refresh_current()
        if self.preview_prompt.isHidden():
            self.status.setText('Updating preview…' if self.board.frame is not None else 'Preparing preview…')
        else:
            self.status.clear()
        self.preview_timer.start()

    def prepare(self):
        if self.live_placement and (self.board.drag_position is not None or any(control.slider.isSliderDown() for control in self.positions.values())):
            self.preview_timer.start(100)
            return
        self.remember()
        d = copy.deepcopy(self.current())
        issue=artwork_issue(d)
        if issue:
            self.update_artwork_prompt()
            self.update_export_controls()
            self.status.clear()
            self.make_thumbnail()
            return
        self.pending = (self.revision,d)
        self.start_worker()

    def start_worker(self):
        if self.worker or self.pending is None:
            return
        revision,d = self.pending
        self.pending = None
        self.worker = True
        cached_sources = self.placement_sources if tuple(d['images'])==self.placement_source_key else None
        clip_key = None
        if d['mode']=='gif':
            path = Path(d['images'][0])
            try:
                stamp = path.stat()
                clip_key = (str(path.resolve()),stamp.st_mtime_ns,stamp.st_size)
            except OSError:
                pass
        cached_clip = self.clip if clip_key is not None and clip_key==self.clip_source_key else None
        def run():
            try:
                if d['mode']=='shaker':
                    import shaker_effect,shaker_preview
                    prepared=shaker_effect.prepare(d)
                    renderer=shaker_preview.ShakerPreview(prepared,d.get('glass'))
                    result=(renderer,copy.copy(renderer),None,[prepared['background'],prepared['background']],[prepared['background']],None)
                    self.events.put(('preview',revision,result));return
                settings = d.get('depth',{})
                if d['mode']=='gif':
                    clip = cached_clip if cached_clip is not None else animation.load(d['images'][0],preview_max_pixels=12_000_000)
                    still = animation_texture.preview_frame(clip,0,d['background'],d['placement'][0],size=(120,480))
                    result = (None,None,clip,[still,still],None,clip_key)
                else:
                    sources = cached_sources
                    if sources is None:
                        sources = []
                        paths=(d['images'][:1] if d['mode'] in ('metal','glitch','glass','case','crystal') or (d['mode']=='neon' and d.get('neon',{}).get('selection')=='colour') else d['images'])+([d['middle_image']] if d['mode'] in ('layers','window') and d.get('middle_image') else [])
                        for path in paths:
                            if not path and d['mode'] in ('jiggle', 'cd'):
                                sources.append(Image.new('RGBA',(512,2048),(0,0,0,255)));continue
                            with Image.open(path) as source:
                                source = ImageOps.exif_transpose(source).convert('RGBA')
                                source.thumbnail((1024,4096),Image.Resampling.LANCZOS)
                                sources.append(source)
                    if d['mode']=='jiggle':d['placement'][1]=dict(d['placement'][0])
                    images = [image_placement.frame(source,d['background_fit'] if d['mode']=='layers' and i==1 else d['fit'],d['background'],d.get('middle_placement',{}) if i==2 else d['placement'][i],alpha=(d['mode'] in ('layers','window','liquid','glass','case','crystal') and i in (0,2)) or (d['mode']=='neon' and i==1),depth=d['mode'] in ('depth','ghost','cd','legacy_cd','ink','jiggle') and i==1) for i,source in enumerate(sources)]
                    if d['mode'] in ('depth','ghost','legacy_cd') and settings.get('invert'):
                        images[1] = ImageOps.invert(images[1].convert('RGB'))
                    strength,convergence,bands = (settings.get(k,v) for k,v in [('strength',.04),('convergence',.5),('bands',1)])
                    def progress(message):
                        if revision!=self.revision:
                            raise InterruptedError()
                    preview_mode=d['mode']
                    if d['mode']=='jiggle':
                        import jiggle_effect
                        mask=jiggle_effect.mask_image(d.get('jiggle'),d['fit'],d['placement'][0])
                        atlas=jiggle_effect.pack(images[0],images[1] if len(images)>1 else None,d.get('jiggle'),mask=mask,layers=__import__('jiggle_layers').images(d.get('jiggle'),d['fit'],d['placement'][0],d['background']));preview_mode='jiggle';thumbs=[images[0],images[0]]
                    elif d['mode'] in ('glass','case','crystal'):
                        import transparency_finish
                        cfg=transparency_finish.settings(d['mode'],d.get(d['mode']))
                        radius=transparency_finish.internal_blur_pixels(d['mode'],cfg)
                        atlas=transparency_finish.artwork_atlas(images[0],radius);thumbs=[images[0],images[0]]
                    elif d['mode'] in ('eink','glitch'):
                        import digital_finish
                        atlas=digital_finish.pack(d['mode'],images[0],images[1] if len(images)>1 else None,d.get(d['mode']))
                        preview_mode=d['mode'];thumbs=images
                    elif d['mode']=='neon':
                        import advanced_atlas
                        atlas=advanced_atlas.neon_pack(images[0],images[1] if len(images)>1 else None,d.get('neon'))
                        thumbs=[images[0],images[0]]
                    elif d['mode']=='classic' and d.get('extra_images'):
                        import advanced_atlas
                        extra=[image_placement.frame(path,d['fit'],d['background'],{}) for path in d['extra_images']]
                        atlas=advanced_atlas.multi_pack([*images,*extra]);preview_mode='multi';thumbs=[images[0],extra[-1]]
                    elif d['mode'] in ('metal','ink','window'):
                        import finish_atlas
                        atlas=finish_atlas.pack(d['mode'],images[0],images[1] if len(images)>1 else None,images[2] if len(images)>2 else None,ink=d.get('ink'))
                        preview_mode=d['mode']
                        preview=AtlasPreview(atlas,preview_mode)
                        thumbs=[preview.render(a,(128,512)) for a in (-.4,.4)]
                    elif d['mode'] in ('cd','legacy_cd','liquid'):
                        if d['mode']=='liquid':
                            import liquid_atlas
                            atlas = liquid_atlas.pack(*images,d.get('liquid'))
                        else:
                            preview_mode = 'cd'
                            if d['mode']=='legacy_cd':
                                cfg = cd_finish.settings(d.get('legacy_cd'))
                                if cfg['normal']['linked']:
                                    cfg['normal']['placement'] = d['placement'][0]
                                atlas = cd_finish.pack(*images,cfg)
                            else:
                                cfg = disc_tattoo.project_settings(d)
                                if disc_tattoo.waiting_for_depth(d):
                                    cfg['depth_mode'] = 'flat'
                                atlas = disc_tattoo.pack(*images,cfg,disc_tattoo.frame_mask(d,cfg))
                        preview = AtlasPreview(atlas, preview_mode)
                        thumbs = [preview.render(angle, (128, 512)) for angle in (-.4, .4)]
                    elif d['mode']=='ghost' or (d['mode']=='depth' and not d.get('lenticular',True)):
                        import smooth_effect
                        atlas=smooth_effect.pack(*images,strength,convergence,d['mode']=='ghost',d.get('ghost'),d['fit'],d['placement'][0])
                        thumbs=images
                        preview_mode='ghost' if d['mode']=='ghost' else 'smooth'
                        if d['mode']=='ghost':
                            ghost_preview=AtlasPreview(atlas,preview_mode);thumbs=[ghost_preview.render(a,(128,512)) for a in (-.4,.4)]
                    elif d['mode']=='depth':
                        views = preview_depth.views(*images,strength,convergence,progress)
                        atlas = engine.depth_views.pack(views,bands,balanced=True)
                        thumbs = [views[0],views[-1]]
                    elif d['mode']=='layers':
                        import layer_finish
                        finish_options=dict(finishes=d.get('layer_finishes'),finish_masks=layer_finish.prepared_masks(d))
                        if len(images)==3:
                            atlas=engine.layer_atlas.pack_three(images[0],images[2],images[1],strength,d.get('layer_depths',(.1,.45,.9)),bands if d.get('lenticular',True) else 0,settings.get('invert',False),**finish_options)
                            preview_mode='layers3'
                            thumb_renderer=AtlasPreview(atlas,preview_mode)
                            thumbs=[thumb_renderer.render(a,(128,512)) for a in (-1,1)]
                        else:
                            atlas = engine.layer_atlas.pack(*images,strength,convergence,bands if d.get('lenticular',True) else 0,settings.get('invert',False),**finish_options)
                            thumbs = images
                    else:
                        atlas = engine.atlas(*images)
                        thumbs = images
                    progress('')
                    atlas=atlas if cd_finish.enabled(d) or d['mode'] in ('glass','case','crystal') else surface_finish.mark(atlas,d.get('surface_finish'))
                    renderer = __import__('transparency_preview').TransparencyPreview(atlas,d['mode'],d.get(d['mode'])) if d['mode'] in ('glass','case','crystal') else AtlasPreview(atlas,preview_mode)
                    detail = copy.copy(renderer)
                    detail.settings = detail.settings.copy()
                    result = (renderer,detail,None,thumbs,sources,None)
                self.events.put(('preview',revision,result))
            except InterruptedError:
                self.events.put(('preview',revision,None))
            except Exception as exc:
                self.events.put(('preview_error',revision,str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def poll(self):
        while not self.events.empty():
            kind,revision,result = self.events.get()
            if kind=='library_thumbnails':
                self.project_library.receive_thumbnails(result)
            elif kind=='export_preview':
                self.texture_worker = False
                self.export_preview.setEnabled(True)
                source, decoded, error = result
                if revision == self.revision and source is self.renderer and self.export_preview.isChecked():
                    if error:
                        self.invalidate_export_preview()
                        self.status.setText('Export texture preview: '+error)
                    else:
                        self.export_renderer, self.export_renderer_key = decoded, (revision,source)
                        self.preview_note.setText('Exported BC7 pixels · game lighting and shape are approximate')
                        self.status.setText('Export texture ready')
                        self.render_reset()
                elif self.export_preview.isChecked():
                    self.invalidate_export_preview()
            elif kind=='frame':
                self.frame_worker = False
                key, image, error = result
                dragging = self.angle.slider.isSliderDown() or self.orbit_dragging
                wanted = self.frame_request_key
                acceptable = key == wanted or (dragging and wanted is not None and key[2:7] == wanted[2:7] and key[7][:2] == wanted[7][:2] and key[-1] == wanted[-1])
                if self.current()['mode'] in ('jiggle','shaker') and wanted is not None and key[0]==wanted[0] and key[2:7]==wanted[2:7] and key[7][:2]==wanted[7][:2]:acceptable=True
                if revision == self.revision and acceptable:
                    if error:
                        self.last_key = key
                        self.status.setText('Preview: '+error)
                    else:
                        self.present_frame(image, key, prepared=True)
                self.render()
            elif kind in ('preview','preview_error'):
                self.worker = False
                if revision==self.revision:
                    if kind=='preview_error':
                        self.status.setText('Preview: '+result)
                    elif result:
                        keep_clock = self.clip is not None and result[2] is not None and self.clip_path==self.current()['images'][0]
                        self.renderer,self.detail_renderer,self.clip,self.thumbnail_sources,self.placement_sources,self.clip_source_key = result
                        self.placement_source_key = tuple(self.current()['images'])
                        self.live_placement = False
                        self.display_revision = revision
                        self.gif_cache.clear()
                        # Lens changes made while the worker ran must win over its snapshot.
                        if self.renderer:
                            self.renderer.set_lens_strength(self.bands.value()/100)
                        source_key = (self.current()['mode'],tuple(self.current()['images']))
                        if self.detail_renderer and self.current()['mode'] in ('depth','layers') and source_key!=self.lens_source_key:
                            self.find_lens_detail()
                            self.lens_source_key = source_key
                        if not keep_clock:
                            self.started = time.monotonic()
                        self.clip_path = self.current()['images'][0] if self.clip else None
                        if (self.clip or self.current()['mode'] in ('glitch','jiggle') or (self.current()['mode']=='glass' and self.current().get('glass',{}).get('finish')=='water')) and self.isVisible():self.animation_timer.start()
                        else:self.animation_timer.stop()
                        if disc_tattoo.waiting_for_depth(self.current()):
                            self.status.setText('Flat preview · choose or generate a depth map in Artwork')
                        else:
                            self.status.setText('Ready · preview before game lighting')
                        self.last_key = None
                        self.render()
                        self.make_thumbnail()
                self.start_worker()
            elif kind=='update':
                if result:
                    self.release = result
                    self.update_button.show()
            elif kind=='update_progress':
                self.update_button.setText(f'Downloading update {result}%')
            elif kind=='update_ready':
                try:
                    from updates import stage_install
                    stage_install(result[0],sys.executable,result[1])
                except Exception as exc:
                    self.set_busy(False)
                    self.update_button.setEnabled(True)
                    self.update_button.setText('Update available')
                    QMessageBox.warning(self,'Update failed',str(exc))
                else:
                    self.baseline=self.workspace()
                    self.set_busy(False)
                    self.close()
                    QApplication.instance().quit()
            elif kind=='update_failed':
                self.set_busy(False)
                self.update_button.setEnabled(True)
                self.update_button.setText('Update available')
                QMessageBox.warning(self,'Update failed',result)
            elif kind=='status':
                self.status.setText(result)
            elif kind=='compatibility':
                self.set_busy(False)
                saved,failed = result
                self.status.setText(f'Updated {len(saved)} pack(s); {len(failed)} skipped.')
                message = 'Original files were left unchanged.\n\n'
                if saved:
                    message += 'Saved:\n'+'\n'.join(saved)+'\n\nInstall SDEC, then import these content copies and disable their older bundled versions. Originals are preserved.'
                if failed:
                    message += '\n\nSkipped:\n'+'\n'.join(failed)
                QMessageBox.information(self,'SDEC conversion',message)
            elif kind in ('export','error'):
                self.set_busy(False)
                if kind=='export':
                    self.status.setText('Saved: '+result)
                    instruction = ('Deck pack installed. Enable it in the ReSkate launcher. Previous tool exports are backed up in .deck-tool-backups beside the mod folder.'
                        if Path(result).is_dir() else 'Install this ZIP through the ReSkate launcher, or extract its mod folder into Mods. No manual Studio import is needed.'
                        if Path(result).suffix.lower()=='.zip' else 'Import this FBMOD in Studio when you want to build or edit it.')
                    runtime_note='Keep one matching SDEC core enabled at the top of the mod list.'
                    QMessageBox.information(self,'Export complete',instruction+'\n\n'+runtime_note+'\n\n'+result)
                else:
                    QMessageBox.critical(self,'Operation failed',result)
            elif kind=='depth':
                self.set_busy(False)
                if revision==self.selected:
                    self.current()['images'][1] = result
                    self.current()['placement'][1] = copy.deepcopy(self.current()['placement'][0])
                    self.update_mode()
                    self.schedule()

    def render_reset(self,*args):
        self.last_key = None
        self.render()

    def find_lens_detail(self):
        # The centre can sit exactly on stationary depth, hiding the entire effect.
        sample = self.detail_renderer
        sample.set_lens_strength(0)
        a = np.asarray(sample.render(self.angle.value()/100,(120,480)),dtype=np.int16)
        sample.set_lens_strength(1)
        b = np.asarray(sample.render(self.angle.value()/100,(120,480)),dtype=np.int16)
        difference = np.abs(a-b).sum(axis=2)
        best = (-1,.5,.5)
        for x in (.2,.35,.5,.65,.8):
            lo,hi = int((x-.125)*120),int((x+.125)*120)
            rows = difference[:,lo:hi].sum(axis=1)
            scores = np.convolve(rows,np.ones(30),mode='valid')
            y = int(np.argmax(scores))
            candidate = (float(scores[y]),x,(y+15)/480)
            if candidate[0]>best[0]:
                best = candidate
        _,x,y = best
        self.lens_region = (x-.125,max(0,y-.05),x+.125,min(1,y+.05))

    def lens_changed(self,*args):
        if self.loading:
            return
        self.remember()
        self.invalidate_export_preview()
        if self.renderer:
            self.renderer.set_lens_strength(self.bands.value()/100)
        self.render_reset()

    def render(self):
        if not self.isVisible() or self.isMinimized():return
        active_renderer = self.active_preview_renderer()
        mode = self.current()['mode']
        if mode=='glass' and self.current().get('glass',{}).get('finish')=='water' and self.frame_worker:
            return  # Present the in-flight frame before advancing its water clock.
        angle,bands = self.angle.value()/100,self.bands.value()/100
        gif_index = self.clip.frame_index(((time.monotonic()-self.started)*1000)%self.clip.duration_ms) if self.clip else None
        glitch_tick=int((time.monotonic()-self.started)*24) if mode=='glitch' or (mode=='glass' and self.current().get('glass',{}).get('finish')=='water') else None
        if mode=='shaker':glitch_tick=int(time.monotonic()*60)
        if mode in ('jiggle','shaker'):
            now=time.monotonic()
            if mode=='jiggle' and not hasattr(self,'jiggle_solver'):return
            self.poll_timer.setTimerType(Qt.PreciseTimer)
            self.animation_timer.setTimerType(Qt.PreciseTimer)
            self.poll_timer.setInterval(8)
            glitch_tick=int(now*60)
            self.animation_timer.setInterval(16)
            if not self.animation_timer.isActive():self.animation_timer.start()
        else:
            # Resetting an active Qt timer restarts it, even at the same value.
            # Water's 42 ms animation must not keep postponing the 60 ms poll.
            if self.animation_timer.interval()!=42:self.animation_timer.setInterval(42)
            if self.poll_timer.interval()!=60:self.poll_timer.setInterval(60)
        quality=self.preview_quality.currentIndex() if hasattr(self,'preview_quality') else 1
        width=(120,180,256)[quality]
        if self.angle.slider.isSliderDown() or self.orbit_dragging:width=min(width,96)
        elif self.large:width=min(320,width*2)
        if mode=='jiggle':width=min(width,128)
        if mode=='shaker':width=(160,240,320)[quality] if not self.large else (240,360,480)[quality]
        size=(width,width*4)
        surface_state = (self.view_mode.currentText(),self.studio_light.isChecked(),self.board.yaw,self.board.pitch)
        key = (self.revision,angle,bands,self.detail_toggle.isChecked(),gif_index,size,self.live_placement,surface_state,active_renderer is self.export_renderer and active_renderer is not None,glitch_tick)
        self.frame_request_key = key
        if self.last_key==key:
            return
        if active_renderer is not None and not self.clip and not self.live_placement:
            if self.display_revision != self.revision or self.frame_worker:
                return
            renderer_key = (active_renderer, bands)
            if self.frame_renderer_key != renderer_key:
                self.frame_renderer = copy.copy(active_renderer)
                self.frame_renderer.settings = active_renderer.settings.copy()
                if active_renderer is not self.export_renderer:
                    self.frame_renderer.set_lens_strength(bands)
                self.frame_renderer_key = renderer_key
                if mode=='jiggle':__import__('jiggle_preview_ui').region(self.frame_renderer)
            snapshot = self.frame_renderer
            if mode=='shaker':
                snapshot=copy.copy(snapshot);snapshot.poses=active_renderer.poses.copy();snapshot.dim_background=getattr(active_renderer,'dim_background',False)
            if mode=='glitch' or (mode=='glass' and self.current().get('glass',{}).get('finish')=='water'):
                snapshot=copy.copy(snapshot);snapshot.clock_seconds=glitch_tick/24
            elif mode=='jiggle':
                snapshot=copy.copy(snapshot);snapshot.jiggle_particles=self.jiggle_solver.particles.copy()
                snapshot.jiggle_attachment=self.current().get('jiggle',{}).get('attachment','top')
                snapshot.jiggle_layer_view=self.spring_layer_view.currentText()
                snapshot.jiggle_mask_overlay=self.spring_mask_overlay.isChecked()
            self.frame_worker = True
            disc_view = (surface_state[2:4] if mode=='cd' and surface_state[0]=='3D' and
                         self.board.stock_model is not None and self.stock_preview_enabled.isChecked()
                         and not key[-2] else None)
            def draw():
                try:
                    image=(snapshot.render(angle,size,view_pose=disc_view) if disc_view is not None
                           else self.effect_frame(snapshot,angle,size,key))
                    crop=__import__('jiggle_preview_ui').detail(snapshot,angle,key[7][2:4]) if mode=='jiggle' else None
                    image=self.prepare_surface(image,key)
                    glass = getattr(snapshot,'stock_glass',None)
                    if glass is not None and key[7][0]=='3D' and not key[-2]:
                        image.info['stock_glass']=glass
                    if crop is not None:image.info['springs_detail']=crop
                    result = (key,image,None)
                except Exception as exc:
                    result = (key, None, str(exc))
                self.events.put(('frame', key[0], result))
            threading.Thread(target=draw, daemon=True).start()
            return
        if self.clip:
            cache_key=(gif_index,size)
            if cache_key not in self.gif_cache:
                d = self.current()
                self.gif_cache[cache_key] = animation_texture.preview_frame(self.clip,gif_index,d['background'],d['placement'][0],size=size)
                while len(self.gif_cache)>2:
                    self.gif_cache.pop(next(iter(self.gif_cache)))
            image = self.gif_cache[cache_key]
            finish=surface_finish.settings(self.current().get('surface_finish'))
            if finish['shimmer']:
                image=image.resize(size,Image.Resampling.LANCZOS)
                sw,sh=size;su=(np.arange(sw)[None,:]+.5)/sw;sv=(np.arange(sh)[:,None]+.5)/sh
                image=surface_finish.preview(image,angle,su,sv,(.79,.02,finish['strength']))
        elif self.live_placement and self.placement_sources is not None:
            image = self.placement_frame(size)
        elif self.renderer:
            image = self.effect_frame(self.renderer,angle,size,key)
        else:
            return
        if surface_state[1]:
            if self.frame_worker:
                return
            self.frame_worker = True
            def finish_surface():
                try:
                    result = (key,self.prepare_surface(image.resize(size,Image.Resampling.LANCZOS),key),None)
                except Exception as exc:
                    result = (key,None,str(exc))
                self.events.put(('frame',key[0],result))
            threading.Thread(target=finish_surface,daemon=True).start()
        else:
            self.present_frame(image, key)

    @staticmethod
    def effect_frame(renderer,angle,size,key,region=None):
        if key[7][0]=='3D' and getattr(renderer,'mode',None) in ('classic','multi','depth','smooth','ghost'):
            return renderer.render(angle,size,region or (0,0,1,1),view_profile=board_preview.LENS_VIEW_PROFILE)
        if key[7][0]=='3D' and getattr(renderer,'mode',None) in ('metal','ink','window','liquid','jiggle'):
            return renderer.render(angle,size,region or (0,0,1,1),view_pose=key[7][2:4])
        if key[7][1] and getattr(renderer,'mode',None)=='neon':
            return renderer.render(angle,size,region or (0,0,1,1),material=True)
        return renderer.render(angle,size,region) if region is not None else renderer.render(angle,size)

    @staticmethod
    def prepare_surface(image,key):
        stock_artwork = image
        emission=image.info.get('linear_emission')
        image=board_preview.map_artwork(image)
        view,lit,yaw,pitch=key[7]
        if lit:
            from preview_lighting import shade, map_emission
            # 2D is a face-on inspection, regardless of the last 3D orbit.
            if view=='2D':yaw,pitch=0.,0.
            alpha=image.getchannel('A') if image.mode=='RGBA' else None
            image=shade(image,yaw,pitch,emission=map_emission(emission,image.size) if emission is not None else None)
            if alpha is not None:image.putalpha(alpha)
        if view=='3D':
            image.info['stock_artwork']=stock_artwork
        return image

    def present_frame(self, image, key, prepared=False):
        mode = self.current()['mode']
        __import__('jiggle_preview_ui').present(self,image)
        angle, bands = key[1:3]
        self.last_key = key
        use_export_texture = key[-2]
        cd_on=self.current().get('mode')=='cd'
        self.preview_title.setText('Transparent material · approximate lighting' if mode in ('glass','case','crystal','shaker') else 'Disc Tattoo preview · approximate lighting' if cd_on else f'{legacy_effects_ui.MODES[mode]} preview · approximate lighting' if mode in legacy_effects_ui.MODES else 'Deck preview · positioning' if self.live_placement and not self.clip else 'Deck preview · export texture' if use_export_texture else 'Deck preview')
        art = glass = None
        if (self.board.stock_model is not None and self.stock_preview_enabled.isChecked() and
                key[7][0]=='3D' and not use_export_texture and not self.live_placement and not self.board.edit_artwork):
            glass = image.info.get('stock_glass')
            if mode in stock_preview.SUPPORTED:
                source = image.info.get('stock_artwork') if prepared else image
                art = stock_preview.rgb(source) if source is not None else None
        for board in ([self.board,self.large_board] if self.large else [self.board]):
            board.stock_artwork=art
            board.stock_glass=glass
            board.stock_lighting=key[7][1]
            board.stock_key=None
        if art is not None:
            self.preview_title.setText('Stock 3D · estimated lighting')
        elif glass is not None:
            self.preview_title.setText('Glass 3D · estimated lighting')
        if not prepared:
            image = board_preview.map_artwork(image)
        pixmap = QPixmap.fromImage(qt_image(image))
        self.board.frame = pixmap
        self.board.update()
        if self.large:
            self.large_board.frame = pixmap
            self.large_board.update()
        show = mode in ('depth','layers') and self.current().get('lenticular',True) and self.detail_toggle.isChecked() and self.detail_renderer is not None
        self.update_inspectors()
        inspected = self.export_renderer if use_export_texture else self.detail_renderer
        detail_key = (id(inspected),angle,bands,getattr(self,'lens_region',None))
        if show and detail_key!=self.last_detail_key:
            self.last_detail_key = detail_key
            self.detail_images[1][0].setText(f'Lens texture {bands*100:.0f}%')
            inspection = copy.copy(inspected)
            inspection.settings = inspected.settings.copy()
            for (_,label),strength in zip(self.detail_images,(0,bands)):
                inspection.set_lens_strength(strength)
                crop = self.effect_frame(inspection,angle,(240,96),key,self.lens_region)
                label.setPixmap(QPixmap.fromImage(qt_image(crop)))

    def guides_changed(self,value):
        self.board.guides = value
        self.board.update()
        if self.large:
            self.large_board.guides = value
            self.large_board.update()

    def active_preview_renderer(self):
        if self.export_preview.isChecked() and self.export_renderer_key == (self.revision,self.renderer):
            return self.export_renderer
        return self.renderer

    def invalidate_export_preview(self):
        self.export_renderer = self.export_renderer_key = None
        self.export_preview.blockSignals(True)
        self.export_preview.setChecked(False)
        self.export_preview.blockSignals(False)
        self.preview_note.setText('Fast texture preview · game lighting and shape are approximate')

    def export_texture_checked(self,enabled):
        self.render_reset()
        if self.current()['mode']=='shaker' and enabled:
            self.invalidate_export_preview();self.status.setText('Shaker uses its live physics preview. Check the exported deck in ReSkate for final lighting.');return
        if not enabled:
            self.preview_note.setText('Fast texture preview · game lighting and shape are approximate')
            return
        if self.texture_worker or self.renderer is None or self.clip or self.live_placement or self.display_revision != self.revision:
            self.invalidate_export_preview()
            self.status.setText('Finish editing a static deck before checking its export texture.')
            return
        self.remember()
        revision, source, project = self.revision, self.renderer, copy.deepcopy(self.current())
        self.texture_worker = True
        self.export_preview.setEnabled(False)
        self.status.setText('Preparing export texture; fast preview remains available…')
        def run():
            try:
                import preview_texture
                decoded = preview_texture.prepare(project,source.mode)
                result = (source,decoded,None)
            except Exception as exc:
                result = (source,None,str(exc))
            self.events.put(('export_preview',revision,result))
        threading.Thread(target=run,daemon=True).start()

    def preview_angle_changed(self,*args):
        if self.view_mode.currentText() == '3D' and not self.camera_sync:
            yaw = board_preview.orbit_yaw(self.angle.value()/100)
            for board in ([self.board,self.large_board] if self.large else [self.board]):
                board.yaw = yaw
                board.update()
        self.render_reset()

    def preview_orbit_changed(self,yaw,pitch,dragging):
        self.orbit_dragging = dragging
        for board in ([self.board,self.large_board] if self.large else [self.board]):
            board.yaw,board.pitch = yaw,pitch
            board.update()
        self.camera_sync = True
        try:
            self.angle.spin.setValue(board_preview.orbit_angle(yaw)*100)
        finally:
            self.camera_sync = False
        self.render_reset()

    def preview_view_changed(self,value):
        self.studio_light.setEnabled(True)
        if value == '3D':
            self.preview_orbit_changed(self.board.yaw,self.board.pitch,False)
        else:
            self.orbit_dragging = False
        self.board.view_mode=value
        self.board.update()
        if self.large:
            self.large_board.view_mode=value
            self.large_board.update()
        self.render_reset()

    def wood_changed(self,*args):
        if self.loading:
            return
        self.remember()
        d = self.current()
        colour = QColor(d.get('wood_tint') or '#9a7855')
        if d.get('wood_tint'):
            intensity = d.get('wood_intensity',1)
            colour = QColor(*[min(255,round(c*intensity)) for c in (colour.red(),colour.green(),colour.blue())])
        self.board.wood = colour.name()
        self.board.update()
        if self.large:
            self.large_board.wood = colour.name()
            self.large_board.update()

    def wood_colour(self):
        colour = QColorDialog.getColor(QColor(self.current().get('wood_tint') or '#b98a56'),self,'Wood colour')
        if colour.isValid():
            self.current()['wood_colour'] = colour.name()
            self.wood_mode.setCurrentIndex(1)
            self.wood_changed()

    def padding_colour(self):
        colour = QColorDialog.getColor(QColor(self.current()['background']),self,'Padding colour')
        if colour.isValid():
            self.current()['background'] = colour.name()
            self.schedule()

    def make_thumbnail(self):
        d = self.current()
        self.project_library.refresh_current()
        custom = d.get('thumbnail')
        label={'cd':'DISC TATTOO','legacy_cd':'CD HOLOGRAM','liquid':'LIQUID','ghost':'GHOST RARE','depth':'DEPTH','layers':'PARALLAX','neon':'NEON','gif':'ANIMATED','metal':'METALLIC','ink':'INK FLOW','window':'WINDOW'}.get(d['mode'],'LENTICULAR')
        self.thumb_name.setText(Path(custom).name if custom else 'Automatic · transparent background + '+label)
        try:
            sources = self.thumbnail_sources if self.renderer or self.clip else [None,None]
            if custom or all(x is not None for x in sources):
                image = engine.thumbnail(*sources,custom,size=64,label=label)
                self.thumb.setPixmap(QPixmap.fromImage(qt_image(image)))
            else:
                self.thumb.clear()
        except Exception as exc:
            self.status.setText('Thumbnail: '+str(exc))

    def choose_thumbnail(self):
        path,_ = QFileDialog.getOpenFileName(self,'Choose thumbnail','','Images (*.png *.jpg *.jpeg *.webp *.gif)')
        if path:
            try:
                with Image.open(path) as image:
                    image.verify()
                self.current()['thumbnail'] = path
                self.make_thumbnail()
            except Exception as exc:
                QMessageBox.warning(self,'Thumbnail',str(exc))

    def reset_thumbnail(self):
        self.current()['thumbnail'] = None
        self.make_thumbnail()

    def adjust_image(self):
        if self.busy or self.placement_open:
            return
        self.inspector_tabs.setCurrentWidget(self.artwork_scroll)
        self.preview_view_before_placement = self.view_mode.currentText()
        self.preview_angle_before_placement = self.angle.value()
        self.placement_open = self.board.edit_artwork = True
        self.board.setCursor(Qt.SizeAllCursor)
        self.view_mode.setCurrentText('2D')
        self.view_mode.setEnabled(False)
        self.placement.show()
        self.adjust_button.hide()
        self.artwork_scroll.ensureWidgetVisible(self.placement)
        self.choose_placement(self.placement_choice.currentIndex())
        self.board.setFocus()
        self.render_reset()

    def close_placement(self):
        if not self.placement_open:
            return
        self.placement_open = self.board.edit_artwork = False
        self.board.unsetCursor()
        self.view_mode.setEnabled(True)
        if self.preview_view_before_placement == '2D':
            self.angle.set_value(self.preview_angle_before_placement)
        self.view_mode.setCurrentText(self.preview_view_before_placement)
        self.placement.hide()
        self.adjust_button.show()
        if self.inspector_tabs.currentWidget() is self.artwork_scroll:
            self.adjust_button.setFocus()
        self.finish_placement()
        self.render_reset()

    def update_inspectors(self):
        lens = self.current()['mode'] in ('depth','layers') and self.current().get('lenticular',True) and self.detail_toggle.isChecked()
        self.detail_box.setVisible(lens)
        self.placement.setVisible(self.placement_open)

    def inspector_tab_changed(self,index):
        if self.inspector_tabs.widget(index) is not self.artwork_scroll:
            self.close_placement()

    def drag_artwork(self,dx,dy):
        if not self.placement_open or self.busy:return
        if self.placement_index is None:self.choose_placement(self.placement_choice.currentIndex())
        for key,delta in [('x',dx),('y',dy)]:
            control=self.positions[key];control.set_value(max(-500,min(500,control.value()+delta*100)))
        self.move_image()

    def zoom_artwork(self,factor):
        if not self.placement_open or self.busy:return
        control=self.positions['zoom'];control.set_value(max(1,min(2000,control.value()*factor)));self.move_image()

    def rotate_artwork(self,degrees):
        if not self.placement_open or self.busy:return
        control=self.positions['rotation'];control.set_value((control.value()+degrees+180)%360-180);self.move_image()

    def choose_placement(self,index):
        if index<0:return
        self.placement_index = index
        was_loading = self.loading
        self.loading = True
        for key,control in self.positions.items():
            setting=self.current().get('middle_placement',{}) if index==2 else self.current()['placement'][index]
            control.set_value(setting.get(key,1 if key=='zoom' else 0)*(1 if key=='rotation' else 100))
        self.loading = was_loading
        self.previous_placement=copy.deepcopy(self.current().get('middle_placement',{}) if index==2 else self.current()['placement'][index])
        if not was_loading and self.current()['mode']=='classic':
            self.angle.spin.setValue(100 if index==0 else -100)

    def move_image(self,*args):
        if self.loading or self.placement_index is None:
            return
        setting = {key:control.value()/(1 if key=='rotation' else 100) for key,control in self.positions.items()}
        d = self.current()
        if self.placement_index==2:d['middle_placement']=setting
        else:d['placement'][self.placement_index] = setting
        if d.get('link_transforms',d['mode'] in ('depth','ghost','cd','legacy_cd')) and self.placement_index in (0,1):
            other=1-self.placement_index
            previous=getattr(self,'previous_placement',None)
            if previous is not None:
                target=d['placement'][other]
                ratio=setting['zoom']/max(previous.get('zoom',1),.0001)
                target.update(zoom=target.get('zoom',1)*ratio,
                    x=target.get('x',0)+setting['x']-previous.get('x',0),
                    y=target.get('y',0)+setting['y']-previous.get('y',0),
                    rotation=target.get('rotation',0)+setting['rotation']-previous.get('rotation',0))
        self.previous_placement=copy.deepcopy(setting)
        self.revision+=1;self.pending=None;self.last_key=None
        self.preview_timer.start(180)
        self.live_placement = self.clip is not None or self.placement_source_key==tuple(d['images'])
        self.status.setText('Positioning artwork · effect refreshes after release')
        if hasattr(self,'placement_render_timer'):
            if not self.placement_render_timer.isActive():self.placement_render_timer.start(33)
        else:self.render_reset()

    def finish_placement(self):
        if self.live_placement:
            self.preview_timer.start(0)

    def placement_frame(self,size):
        width = min(size[0],96)
        cache_key=tuple(id(source) for source in self.placement_sources)
        if getattr(self,'small_placement_key',None)!=cache_key:
            self.small_placement_sources=[]
            for source in self.placement_sources:
                if isinstance(source,Image.Image):
                    small=source.copy();small.thumbnail((384,1536),Image.Resampling.BILINEAR)
                else:
                    with Image.open(source) as original:
                        small=original.copy();small.thumbnail((384,1536),Image.Resampling.BILINEAR)
                self.small_placement_sources.append(small)
            self.small_placement_key=cache_key
        return live_placement.render(self.small_placement_sources,self.current(),self.angle.value()/100,(width,width*4))

    def reset_placement(self):
        if self.placement_index is not None:
            for key,control in self.positions.items():
                control.set_value(100 if key=='zoom' else 0)
            self.move_image()

    def enlarge(self):
        if self.large:
            self.large.raise_()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Deck preview')
        dialog.resize(620,920)
        layout = QVBoxLayout(dialog)
        self.large_board = Board()
        self.large_board.orbit_changed.connect(self.preview_orbit_changed)
        self.large_board.view_mode = self.view_mode.currentText()
        self.large_board.yaw,self.large_board.pitch = self.board.yaw,self.board.pitch
        self.large_board.guides = self.guides.isChecked()
        self.large_board.wood = self.board.wood
        self.large_board.stock_model = self.board.stock_model
        self.large_board.stock_artwork = self.board.stock_artwork
        self.large_board.stock_glass = self.board.stock_glass
        self.large_board.stock_enabled = self.board.stock_enabled
        self.large_board.stock_lighting = self.board.stock_lighting
        layout.addWidget(self.large_board,1)
        angle = Adjustment('Viewing angle',self.angle.value(),-100,100)
        angle.changed.connect(lambda value:self.angle.spin.setValue(value))
        self.angle.changed.connect(angle.set_value)
        layout.addWidget(angle)
        layout.addWidget(QLabel('Standard deck mapping · shape and lighting are approximate'))
        self.large = dialog
        dialog.finished.connect(self.close_enlarged)
        dialog.show()
        self.render_reset()

    def close_enlarged(self):
        self.large = None
        self.render_reset()

    def load_study(self):
        from auto_depth import DATA
        paths = engine.depth_views.depth_study(DATA/'demo')
        self.remember()
        self.current().update(mode='depth',name='3D Lens Study',images=list(map(str,paths)),depth=dict(strength=.16,convergence=.5,bands=1,invert=False))
        self.apply_deck()


def application():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle('Fusion')
    palette = QPalette()
    for role,colour in dict(Window='#24272b',WindowText='#e4e7eb',Base='#1d2024',AlternateBase='#292e33',Text='#e4e7eb',Button='#30353b',ButtonText='#e4e7eb',Highlight='#387998',HighlightedText='#ffffff',ToolTipBase='#30353b',ToolTipText='#ffffff').items():
        palette.setColor(getattr(QPalette.ColorRole,role),QColor(colour))
    palette.setColor(QPalette.Disabled,QPalette.Text,QColor('#7d858d'))
    palette.setColor(QPalette.Disabled,QPalette.WindowText,QColor('#7d858d'))
    app.setPalette(palette)
    for name in ('segoeui.ttf','seguisb.ttf'):
        path = Path('C:/Windows/Fonts')/name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    font=app.font()
    font.setFamily('Segoe UI')
    app.setFont(font)
    app.setWindowIcon(QIcon(str(ROOT/'assets/app-icon.ico')))
    return app


def main():
    if sys.platform=='win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ReSkate.DeckTool.Beta')
    app = application()
    window = Creator()
    if len(sys.argv)==2 and Path(sys.argv[1]).suffix.lower()=='.json':
        try:window.load_project(sys.argv[1])
        except Exception as error:QMessageBox.warning(window,'Cannot open project',str(error))
    window.show()
    app.exec()
