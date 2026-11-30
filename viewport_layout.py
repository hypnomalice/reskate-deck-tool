"""Viewport-first arrangement of the existing Deck Tool controls."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit,
                              QPushButton, QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget)

import stock_preview
from editor_layout import scroll
import project_library


def install(w):
    old_scroll = w.settings.parentWidget()
    while not isinstance(old_scroll.parentWidget(), QSplitter):
        old_scroll = old_scroll.parentWidget()
    splitter = old_scroll.parentWidget()
    left = w.settings.layout()

    form = next(left.itemAt(i).layout() for i in range(left.count())
                if isinstance(left.itemAt(i).layout(), QFormLayout))
    info = QWidget()
    info_layout = QVBoxLayout(info)
    info_layout.setContentsMargins(14,14,14,14)
    identity = QFormLayout()
    identity.setRowWrapPolicy(QFormLayout.WrapLongRows)
    for field in (w.name, w.author):
        row = form.takeRow(field)
        identity.addRow(row.labelItem.widget(), row.fieldItem.widget())
    effect = QHBoxLayout()
    effect.addWidget(w.effect_picker,1)
    for button in w.settings.findChildren(QToolButton):
        if 'Animated / GIF plays' in button.toolTip():
            effect.addWidget(button)
            break
    identity.addRow('Effect type',effect)
    info_layout.addLayout(identity)
    thumbnail_option = next(button for button in w.settings.findChildren(QToolButton)
                            if button.text() == 'Export thumbnail options')
    thumbnail_group = next(group for group in w.settings.findChildren(QGroupBox)
                           if group.title() == 'Export thumbnail')
    info_layout.addWidget(thumbnail_option)
    info_layout.addWidget(thumbnail_group)
    info_layout.addStretch()

    w.inspector_tabs.setTabText(w.inspector_tabs.indexOf(w.inspectors),'Effects')
    w.info_scroll = scroll(info)
    w.inspector_tabs.insertTab(0,w.info_scroll,'Info')
    w.inspector_tabs.setVisible(True)
    w.inspector_tabs.setCurrentWidget(w.info_scroll)

    w.deck_rail = rail = QWidget()
    rail.setObjectName('deckRail')
    rail.setMinimumWidth(177)
    rail.setMaximumWidth(310)
    layout = QVBoxLayout(rail)
    layout.setContentsMargins(10,10,10,8)
    title = QHBoxLayout()
    rail_title = QLabel('Your decks')
    rail_title.setWordWrap(True)
    title.addWidget(rail_title,1)
    hide = QPushButton('Hide')
    hide.setAccessibleName('Hide deck list')
    title.addWidget(hide)
    layout.addLayout(title)
    w.deck_search = search = QLineEdit()
    search.setPlaceholderText('Find a deck')
    search.setAccessibleName('Find a deck')
    search.setClearButtonEnabled(True)
    layout.addWidget(search)
    w.deck_list.setMaximumHeight(16777215)
    w.deck_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    w.deck_list.setTextElideMode(Qt.ElideMiddle)
    w.deck_list.setIconSize(QSize(20,38))
    w.deck_list.setAlternatingRowColors(True)
    w.deck_list.setAccessibleName('Project decks')
    layout.addWidget(w.deck_list,1)
    w.deck_count = QLabel()
    w.deck_count.setObjectName('muted')
    w.deck_count.setWordWrap(True)
    layout.addWidget(w.deck_count)
    layout.addWidget(w.add_button)
    w.remove_button = remove = next(button for button in w.settings.findChildren(QPushButton)
                  if button.text() == 'Remove selected deck')
    remove.setText('Remove deck')
    layout.addWidget(remove)
    old_scroll.takeWidget()
    w.settings.setParent(w)
    w.settings.hide()
    pos = splitter.indexOf(old_scroll)
    old_scroll.setParent(None)
    old_scroll.deleteLater()
    splitter.insertWidget(pos,rail)
    splitter.setCollapsible(0,False)
    splitter.setStretchFactor(1,1)
    splitter.setSizes([200,800,380])
    w.inspector_tabs.setMinimumWidth(365)
    for form_layout in w.inspector_tabs.findChildren(QFormLayout):
        form_layout.setRowWrapPolicy(QFormLayout.WrapLongRows)

    view = next(action.menu() for action in w.menuBar().actions() if action.text() == 'View')
    w.deck_rail_action = view.addAction('Show deck list')
    w.deck_rail_action.setCheckable(True)
    w.deck_rail_action.setChecked(True)
    w.deck_rail_action.toggled.connect(rail.setVisible)
    hide.clicked.connect(lambda:w.deck_rail_action.setChecked(False))
    toggle = QPushButton('List')
    toggle.setToolTip('Show or hide the deck list')
    toggle.setAccessibleName('Show or hide the editor deck list')
    toggle.clicked.connect(w.deck_rail_action.toggle)
    preview_layout = w.preview_title.parentWidget().layout()
    for index in range(preview_layout.count()):
        row = preview_layout.itemAt(index).layout()
        if row and row.indexOf(w.preview_title)>=0:
            row.insertWidget(0,toggle)
            break

    def focus_search():
        if w.project_library.is_open():
            w.project_library.search.setFocus()
            w.project_library.search.selectAll()
            return
        w.deck_rail_action.setChecked(True)
        search.setFocus()
        search.selectAll()

    shortcut = QShortcut(QKeySequence.Find,w)
    shortcut.activated.connect(focus_search)
    search.textChanged.connect(w.refresh_deck_filter)

    # Keep the viewport title out of the row competing with the toolbar buttons.
    for index in range(preview_layout.count()):
        row=preview_layout.itemAt(index).layout()
        if row and row.indexOf(w.preview_title)>=0:
            row.removeWidget(w.preview_title)
            break
    for index in range(preview_layout.count()):
        row=preview_layout.itemAt(index).layout()
        if row and row.indexOf(w.guides)>=0:
            w.preview_title.setWordWrap(True)
            w.preview_title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            preview_layout.insertWidget(index,w.preview_title)
            preview_layout.insertWidget(index+2,w.shaker_toolbar)
            break

    w.board.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    overlay=QGridLayout(w.board)
    overlay.setSizeConstraint(QLayout.SetNoConstraint)
    overlay.setContentsMargins(14,14,14,14)
    w.preview_prompt=QWidget()
    w.preview_prompt.setObjectName('previewPrompt')
    prompt=QVBoxLayout(w.preview_prompt)
    prompt.setContentsMargins(12,8,12,8)
    prompt.setSpacing(5)
    w.preview_prompt_text=QLabel()
    w.preview_prompt_text.setTextFormat(Qt.PlainText)
    w.preview_prompt_text.setWordWrap(True)
    w.preview_prompt_text.setAlignment(Qt.AlignCenter)
    w.preview_prompt.setMaximumWidth(310)
    prompt.addWidget(w.preview_prompt_text)
    w.preview_action=QPushButton()
    w.preview_action.clicked.connect(w.open_artwork_prompt)
    prompt.addWidget(w.preview_action,0,Qt.AlignCenter)
    overlay.addWidget(w.preview_prompt,0,0,Qt.AlignCenter)
    w.board.inline_prompt=w.preview_prompt

    w.stock_preview_enabled = view.addAction('Use local stock board in 3D')
    w.stock_preview_enabled.setCheckable(True)
    w.stock_preview_enabled.setChecked(True)

    def stock_visibility(enabled):
        for board in (w.board,w.large_board) if w.large else (w.board,):
            board.stock_enabled = enabled
            board.update()
        w.render_reset()

    w.stock_preview_enabled.toggled.connect(stock_visibility)
    view.addAction('Choose stock cache…',w.choose_stock_cache)
    w.load_stock_cache(stock_preview.candidate_cache(),quiet=True)
    if w.board.stock_model is not None:
        w.board.pitch=-4.
    project_library.install(w,splitter)
    library_action = view.addAction('Switch editor and project library',w.project_library.toggle)
    library_action.setShortcut(QKeySequence('Ctrl+Shift+L'))
    w.setStyleSheet(w.styleSheet()+'''
QWidget#deckRail,QWidget#libraryDetail { background:#242327; }
QWidget#previewPrompt { background:#242327; border:1px solid #4a4351; border-radius:5px; }
QLabel#projectTitle,QLabel#libraryTitle { font-weight:600; color:#f6f2f6; }
QLabel#libraryTitle { padding:2px 0 4px; }
QWidget#deckRail QListWidget { background:#212024; alternate-background-color:#242327;
                              border:0; border-radius:3px; }
QWidget#deckRail QListWidget::item { padding:4px 5px; }
QWidget#deckRail QListWidget::item:selected { background:#393045; color:#f6f2f6; }
QListWidget#libraryGrid { background:#1e1d20; border:1px solid #36343a; border-radius:4px; outline:0; }
QListWidget#libraryGrid:focus,QWidget#deckRail QListWidget:focus { border:1px solid #d2bdff; }
QListWidget#libraryGrid::item { margin:3px; padding:4px; border:1px solid #38353d;
                               border-radius:5px; background:#27262a; }
QListWidget#libraryGrid::item:selected { background:#393045; color:#f6f2f6; border-color:#bfa8f2; }
''')
