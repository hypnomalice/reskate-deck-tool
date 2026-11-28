"""Opt-in authoring controls for the original CD and Liquid Bottle effects."""
from pathlib import Path

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFileDialog,
                              QFormLayout, QGroupBox, QLabel, QPushButton)

import cd_finish
import liquid_atlas

MODES = {'legacy_cd': 'CD Hologram [Legacy]', 'liquid': 'Liquid Bottle [Legacy]'}

CD_CHOICES = {
    'finish': ('Background finish', cd_finish.FINISHES),
    'layout': ('Disc layout', cd_finish.LAYOUTS),
    'colours': ('Artwork colours', cd_finish.COLOURS),
    'optics': ('Reflection response', cd_finish.OPTICS),
}
CD_CONTROLS = (
    ('depth_strength', 'Artwork depth movement',120, 200, 100),
    ('faint_visibility', 'Faint artwork visibility', 17.5, 100, 100),
    ('sheen_strength', 'Clear-layer sheen strength', 100, 200, 100),
    ('rim_strength', 'Clear rim strength', 0, 400, 100),
    ('boundary_strength', 'Recording-area boundary', 0, 400, 100),
    ('scratch_strength', 'Scratch strength', 0, 400, 100),
    ('scratch_amount', 'Scratch amount', 2, 4, 1),
)
NORMAL_CONTROLS = (
    ('strength','Normal-map strength',100,0,400,100),
    ('zoom','Normal-map size',100,1,2000,100),
    ('x','Normal-map horizontal position',0,-500,500,100),
    ('y','Normal-map vertical position',0,-500,500,100),
    ('rotation','Normal-map rotation',0,-360,360,1),
)


def normalize_project(deck, directory):
    cd = deck.get('cd') or {}
    old_settings = set(cd_finish.settings()) - {'layout'}
    if (deck.get('mode') == 'ghost' and cd.get('enabled')) or (
            deck.get('mode') == 'cd' and old_settings.intersection(cd)
            and 'depth_mode' not in cd and 'artwork_visibility' not in cd):
        deck['mode'] = 'legacy_cd'
        deck['legacy_cd'] = cd
        deck.pop('cd', None)
    normal = (deck.get('legacy_cd') or {}).get('normal') or {}
    if normal.get('path'):
        normal['path'] = str((directory / normal['path']).resolve())


def install(owner, parent, adjustment):
    owner.legacy_cd_panel = QGroupBox(MODES['legacy_cd'])
    disc = QFormLayout(owner.legacy_cd_panel)
    owner.legacy_cd_choices = {}
    owner.legacy_cd_values = {}
    for key, (label, choices) in CD_CHOICES.items():
        control = QComboBox()
        for value, text in choices.items():
            control.addItem(text, value)
        control.currentIndexChanged.connect(owner.changed)
        disc.addRow(label, control)
        owner.legacy_cd_choices[key] = control

    owner.legacy_cd_clear = QCheckBox('Clear-layer white sheen')
    owner.legacy_cd_backing = QCheckBox('Stronger backing rainbow')
    for control in (owner.legacy_cd_clear, owner.legacy_cd_backing):
        control.toggled.connect(owner.changed)
        disc.addRow(control)
    for key, title, default, maximum, scale in CD_CONTROLS:
        control = adjustment(title, default, 0, maximum)
        control.spin.setSuffix(' %' if scale == 100 else ' lines')
        control.changed.connect(owner.changed)
        disc.addRow(control)
        owner.legacy_cd_values[key] = control

    owner.legacy_normal = QComboBox()
    for key, title in (('automatic','Default disc tracks'),('custom','Custom normal map'),('none','Off')):
        owner.legacy_normal.addItem(title,key)
    owner.legacy_normal.currentIndexChanged.connect(owner.changed)
    disc.addRow('Surface texture',owner.legacy_normal)
    choose = QPushButton('Add normal map…')
    remove = QPushButton('Remove normal map')
    choose.clicked.connect(lambda: choose_normal(owner))
    remove.clicked.connect(lambda: choose_normal(owner, clear=True))
    disc.addRow(choose,remove)
    owner.legacy_normal_name = QLabel()
    owner.legacy_normal_name.setWordWrap(True)
    disc.addRow(owner.legacy_normal_name)
    owner.legacy_normal_path = ''
    owner.legacy_normal_link = QCheckBox('Link normal map to artwork placement')
    owner.legacy_normal_flip = QCheckBox('Flip normal map green channel')
    for control in (owner.legacy_normal_link,owner.legacy_normal_flip):
        control.toggled.connect(owner.changed)
        disc.addRow(control)
    owner.legacy_normal_values = {}
    for key,title,default,low,high,scale in NORMAL_CONTROLS:
        control = adjustment(title,default,low,high)
        control.spin.setSuffix(' %' if scale==100 else '°')
        control.changed.connect(owner.changed)
        disc.addRow(control)
        owner.legacy_normal_values[key]=control
    parent.addWidget(owner.legacy_cd_panel)

    owner.legacy_liquid_panel=QGroupBox(MODES['liquid'])
    liquid=QFormLayout(owner.legacy_liquid_panel)
    owner.legacy_liquid_colour = QPushButton()
    owner.legacy_liquid_colour.clicked.connect(lambda: choose_colour(owner))
    liquid.addRow(owner.legacy_liquid_colour)
    owner.legacy_liquid_values={}
    for key,title,default in (('cloudiness','Cloudiness',15),('depth','Liquid depth',42),
                              ('amount','Liquid amount',50),('thickness','Thickness (visual)',25)):
        control=adjustment(title,default,0,100)
        control.spin.setSuffix(' %')
        control.changed.connect(owner.changed)
        liquid.addRow(control)
        owner.legacy_liquid_values[key]=control
    note=QLabel('The front PNG sits over the liquid. Its transparent areas reveal the liquid and background.')
    note.setWordWrap(True)
    liquid.addRow(note)
    parent.addWidget(owner.legacy_liquid_panel)


def choose_normal(owner, clear=False):
    path = '' if clear else QFileDialog.getOpenFileName(
        owner,'Choose tangent-space normal map',filter='Normal maps (*.png *.webp *.tif *.tiff *.bmp)')[0]
    if clear or path:
        owner.legacy_normal_path=path
        owner.legacy_normal.setCurrentIndex(owner.legacy_normal.findData('automatic' if clear else 'custom'))
        owner.changed()


def choose_colour(owner):
    cfg=liquid_atlas.settings(owner.current().get('liquid'))
    colour=QColorDialog.getColor(QColor(cfg['colour']),owner,'Liquid colour')
    if colour.isValid():
        owner.current().setdefault('liquid',{})['colour']=colour.name()
        owner.changed()


def apply(owner,deck):
    cfg=cd_finish.settings(deck.get('legacy_cd'))
    for key, control in owner.legacy_cd_choices.items():
        control.setCurrentIndex(control.findData(cfg[key]))
    for key,_,_,_,scale in CD_CONTROLS:
        owner.legacy_cd_values[key].set_value(cfg[key]*scale)
    owner.legacy_cd_clear.setChecked(cfg['clear_layer'])
    owner.legacy_cd_backing.setChecked(cfg['stronger_backing'])
    normal=cfg['normal']
    owner.legacy_normal_path=normal['path']
    owner.legacy_normal.setCurrentIndex(owner.legacy_normal.findData(normal['style']))
    owner.legacy_normal_link.setChecked(normal['linked'])
    owner.legacy_normal_flip.setChecked(normal['flip_y'])
    for key,_,default,_,_,scale in NORMAL_CONTROLS:
        value=normal['strength'] if key=='strength' else normal['placement'].get(key,default/scale)
        owner.legacy_normal_values[key].set_value(value*scale)
    liquid=liquid_atlas.settings(deck.get('liquid'))
    for key, control in owner.legacy_liquid_values.items():
        control.set_value((liquid[key]-.025)/.155*100 if key=='depth' else liquid[key]*100)


def remember(owner,deck):
    if deck['mode']=='legacy_cd':
        cfg={key:control.currentData() for key,control in owner.legacy_cd_choices.items()}
        cfg.update({key:owner.legacy_cd_values[key].value()/scale for key,_,_,_,scale in CD_CONTROLS})
        cfg['clear_layer']=owner.legacy_cd_clear.isChecked()
        cfg['stronger_backing']=owner.legacy_cd_backing.isChecked()
        values={key:owner.legacy_normal_values[key].value()/scale for key,_,_,_,_,scale in NORMAL_CONTROLS}
        cfg['normal']=dict(path=owner.legacy_normal_path,style=owner.legacy_normal.currentData(),
                           linked=owner.legacy_normal_link.isChecked(),flip_y=owner.legacy_normal_flip.isChecked(),
                           strength=values.pop('strength'),placement=values)
        deck['legacy_cd']=cfg
    elif deck['mode']=='liquid':
        cfg=deck.setdefault('liquid',{})
        cfg.update({key:control.value()/100 for key,control in owner.legacy_liquid_values.items()})
        cfg['depth']=min(.18,.025+.155*cfg['depth'])


def update(owner,mode):
    owner.legacy_cd_panel.setVisible(mode=='legacy_cd')
    owner.legacy_cd_panel.setEnabled(not owner.busy)
    mirror=owner.legacy_cd_choices['finish'].currentData()=='cd_mirror'
    owner.legacy_cd_choices['optics'].setEnabled(mirror)
    owner.legacy_cd_backing.setEnabled(mirror)
    owner.legacy_cd_values['faint_visibility'].setEnabled(mirror)
    owner.legacy_cd_values['sheen_strength'].setEnabled(owner.legacy_cd_clear.isChecked())
    normal=owner.legacy_normal.currentData()
    owner.legacy_normal_link.setEnabled(normal=='custom')
    owner.legacy_normal_flip.setEnabled(normal=='custom')
    for key,control in owner.legacy_normal_values.items():
        control.setEnabled(normal!='none' if key=='strength' else normal=='custom')
    path=owner.legacy_normal_path
    owner.legacy_normal_name.setText(Path(path).name if path else 'No normal map')
    owner.legacy_liquid_panel.setVisible(mode=='liquid')
    owner.legacy_liquid_panel.setEnabled(not owner.busy)
    if mode=='liquid':
        colour=liquid_atlas.settings(owner.current().get('liquid'))['colour']
        owner.legacy_liquid_colour.setText('Liquid colour '+colour)
