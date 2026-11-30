"""Pack browsing and deck thumbnails for the Qt editor."""
from pathlib import Path
import threading

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QSignalBlocker
from PySide6.QtGui import QColor, QIcon, QImage, QImageReader, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLayout, QLineEdit, QListView, QListWidget, QListWidgetItem,
    QPushButton, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)

import legacy_effects_ui
from studio_ui import MODES


EFFECT_LABELS = MODES | legacy_effects_ui.MODES


def text_label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


def thumbnail_key(deck):
    path = deck.get('thumbnail') or deck['images'][0]
    if not path:
        return None
    try:
        info = Path(path).stat()
    except OSError:
        return None
    return path, info.st_mtime_ns, info.st_size, bool(deck.get('thumbnail'))


def artwork_thumbnail(key=None):
    artwork = QImage()
    if key is not None:
        path, _, _, custom = key
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(),size.height())>544:
            reader.setScaledSize(size.scaled(QSize(544,544),Qt.KeepAspectRatio))
        artwork = reader.read()
        if custom and not artwork.isNull():
            return artwork.scaled(QSize(120,144),Qt.KeepAspectRatio,Qt.SmoothTransformation)
    image = QImage(120,144,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addRoundedRect(42,4,36,136,16,16)
    painter.setClipPath(shape)
    painter.fillRect(image.rect(),QColor('#37333d'))
    if not artwork.isNull():
        aw,ah = artwork.width(),artwork.height()
        cw = max(1,min(aw,round(ah*36/136)))
        ch = max(1,min(ah,round(aw*136/36)))
        source = QRect((aw-cw)//2,(ah-ch)//2,cw,ch)
        painter.drawImage(QRect(42,4,36,136),artwork,source)
    painter.end()
    return image


class DeckGrid(QListWidget):
    def fit_cards(self):
        width = max(1,self.viewport().width()-12)
        columns = max(1,width//145)
        self.setGridSize(QSize(max(width//columns,1),160+2*self.fontMetrics().lineSpacing()))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_cards()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.FontChange:
            self.fit_cards()


class DeckCard(QStyledItemDelegate):
    def sizeHint(self,option,index):
        cell = self.parent().gridSize()
        return QSize(max(1,cell.width()-4),max(1,cell.height()-4))

    def paint(self,painter,option,index):
        card = QStyleOptionViewItem(option)
        self.initStyleOption(card,index)
        icon,name = QIcon(card.icon),card.text
        card.icon,card.text = QIcon(),''
        card.widget.style().drawControl(QStyle.CE_ItemViewItem,card,painter,card.widget)
        rect = card.rect
        icon.paint(painter,QRect(rect.x(),rect.y()+6,rect.width(),144))
        painter.save()
        painter.setFont(card.font)
        metrics = card.fontMetrics
        line_height = metrics.lineSpacing()
        for row,(text,color) in enumerate(((name,'#f6f2f6'),
                                            (index.data(Qt.AccessibleDescriptionRole),'#c3bdc9'))):
            text_rect = QRect(rect.x()+10,rect.y()+151+row*line_height,rect.width()-20,line_height)
            painter.setPen(QColor(color))
            clipped = metrics.elidedText(text or '',Qt.ElideMiddle,text_rect.width())
            painter.drawText(text_rect,Qt.AlignCenter,clipped)
        painter.restore()


class ProjectLibrary(QWidget):
    def __init__(self,editor,editor_page):
        super().__init__()
        self.editor = editor
        self.editor_page = editor_page
        self.icons = {}
        self.placeholder = QIcon(QPixmap.fromImage(artwork_thumbnail()))
        self.keys = []
        self.thumbnail_worker = False
        self.saved_scroll = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        outer.addWidget(split)
        browser = QWidget()
        layout = QVBoxLayout(browser)
        layout.setContentsMargins(12,10,12,8)
        header = QHBoxLayout()
        heading = text_label('Project decks')
        heading.setObjectName('libraryTitle')
        header.addWidget(heading,1)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find a deck')
        self.search.setAccessibleName('Find a deck in the project library')
        self.search.setClearButtonEnabled(True)
        header.addWidget(self.search,1)
        add = QPushButton('+ Add deck')
        add.clicked.connect(self.add_deck)
        header.addWidget(add)
        layout.addLayout(header)

        self.grid = DeckGrid()
        self.grid.setObjectName('libraryGrid')
        self.grid.setAccessibleName('Decks in the project library')
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setMovement(QListView.Static)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setIconSize(QSize(120,144))
        self.grid.setItemDelegate(DeckCard(self.grid))
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.grid.currentRowChanged.connect(editor.select_deck)
        self.grid.itemActivated.connect(lambda _:self.show_editor())
        self.search.textChanged.connect(self.filter)
        self.count = text_label('')
        self.count.setObjectName('muted')
        layout.addWidget(self.grid,1)
        layout.addWidget(self.count)
        split.addWidget(browser)

        details = QWidget()
        details.setObjectName('libraryDetail')
        self.details = QVBoxLayout(details)
        self.details.setContentsMargins(12,10,12,8)
        self.name = text_label('')
        self.name.setObjectName('libraryTitle')
        self.effect = text_label('')
        self.effect.setObjectName('muted')
        self.details.addWidget(self.name)
        self.details.addWidget(self.effect)
        self.details.setSizeConstraint(QLayout.SetNoConstraint)
        open_editor = QPushButton('Edit this deck')
        open_editor.setObjectName('primary')
        open_editor.clicked.connect(self.show_editor)
        self.details.addWidget(open_editor)
        details.setMinimumWidth(275)
        split.addWidget(details)
        split.setStretchFactor(0,2)
        split.setStretchFactor(1,1)
        split.setSizes([850,390])

    def is_open(self):
        return self.editor.workspace_views.currentWidget() is self

    def show_library(self):
        w = self.editor
        if self.is_open() or w.busy:
            return
        w.remember()
        w.close_placement()
        self.sync()
        self.details.insertWidget(2,w.board,1)
        w.workspace_views.setCurrentWidget(self)
        w.board.show()
        w.library_button.setText('Back to editor')
        w.library_button.setToolTip('Return to the editor with the selected deck.')
        w.update_export_controls()
        self.grid.doItemsLayout()
        self.grid.verticalScrollBar().setValue(self.saved_scroll)
        self.search.setFocus()
        w.render_reset()

    def show_editor(self):
        w = self.editor
        if not self.is_open() or w.busy:
            return
        self.saved_scroll = self.grid.verticalScrollBar().value()
        w.board_slot.insertWidget(0,w.board,1)
        w.workspace_views.setCurrentWidget(self.editor_page)
        w.board.show()
        w.library_button.setText('All decks')
        w.library_button.setToolTip('Browse all decks in the project library.')
        w.update_export_controls()
        w.library_button.setFocus()
        w.render_reset()

    def toggle(self):
        if self.is_open():
            self.show_editor()
        else:
            self.show_library()

    def add_deck(self):
        self.show_editor()
        self.editor.add_deck()

    def reset(self):
        self.search.clear()
        self.saved_scroll = 0
        self.grid.scrollToTop()

    def filter(self):
        query = self.search.text().strip().casefold()
        count = 0
        for row in range(self.grid.count()):
            item = self.grid.item(row)
            match = query in item.data(Qt.UserRole).casefold()
            item.setHidden(not match)
            count += int(match)
        total = self.grid.count()
        if query:
            self.count.setText(f'{count} of {total} decks match' if count else 'No decks match your search.')
        else:
            self.count.setText(f'{total} deck' if total==1 else f'{total} decks')

    def update_row(self,index):
        w = self.editor
        deck = w.decks[index]
        item = self.grid.item(index)
        name = deck['name'] or 'Untitled deck'
        chosen = deck.get('effect_chosen',any(deck['images']))
        effect = EFFECT_LABELS.get(deck['mode'],'') if chosen else 'Choose an effect'
        item.setData(Qt.UserRole,name)
        item.setText(name)
        item.setToolTip(f'{name} · {effect} · Artwork thumbnail')
        item.setData(Qt.AccessibleDescriptionRole,effect)
        self.keys[index] = thumbnail_key(deck)
        self.set_icon(index)
        if index==w.selected:
            self.name.setText(name)
            self.effect.setText(effect)

    def sync(self):
        if self.grid.count()!=len(self.editor.decks):
            with QSignalBlocker(self.grid):
                self.grid.clear()
                self.keys = [None]*len(self.editor.decks)
                for _ in self.editor.decks:
                    self.grid.addItem(QListWidgetItem())
        for index in range(len(self.editor.decks)):
            self.update_row(index)
        with QSignalBlocker(self.grid):
            self.grid.setCurrentRow(self.editor.selected)
        self.filter()
        self.request_thumbnails()

    def refresh_current(self):
        if self.grid.count()==len(self.editor.decks):
            self.update_row(self.editor.selected)
            if self.search.text():
                self.filter()
            self.request_thumbnails()

    def set_icon(self,index):
        icon = self.icons.get(self.keys[index],self.placeholder)
        self.grid.item(index).setIcon(icon)
        rail = self.editor.deck_list.item(index)
        if rail is not None:
            rail.setIcon(icon)

    def request_thumbnails(self):
        wanted = set(self.keys)-{None}
        self.icons = {key:icon for key,icon in self.icons.items() if key in wanted}
        pending = wanted-self.icons.keys()
        if not pending or self.thumbnail_worker:
            return
        self.thumbnail_worker = True
        events = self.editor.events

        def read():
            images = {}
            for key in pending:
                try:
                    images[key] = artwork_thumbnail(key)
                except (OSError, ValueError, RuntimeError):
                    images[key] = None
            events.put(('library_thumbnails',0,images))

        threading.Thread(target=read,daemon=True).start()

    def receive_thumbnails(self,images):
        self.thumbnail_worker = False
        for key in set(self.keys) & images.keys():
            image = images[key]
            self.icons[key] = QIcon(QPixmap.fromImage(image)) if image is not None else self.placeholder
        for index in range(len(self.keys)):
            self.set_icon(index)
        self.request_thumbnails()


def install(editor,page):
    outer = editor.centralWidget().layout()
    views = QStackedWidget()
    outer.replaceWidget(page,views)
    editor.workspace_views = views
    views.addWidget(page)
    editor.project_library = ProjectLibrary(editor,page)
    views.addWidget(editor.project_library)
    views.setCurrentWidget(page)
    editor.library_button.clicked.connect(editor.project_library.toggle)
