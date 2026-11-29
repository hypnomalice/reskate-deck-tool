"""Qt controls for the Disc Tattoo effect."""
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QLabel, QPushButton

import disc_tattoo


def install(editor, parent, adjustment):
    panel = QGroupBox('Disc Tattoo')
    form = QFormLayout(panel)
    editor.disc_panel = panel
    editor.disc_controls = {}
    for key, label in (
        ('layout', 'Disc layout'), ('colour', 'Disc colour'), ('hub', 'Centre hub'),
        ('optical_response', 'Disc response'),
        ('artwork_visibility', 'Artwork visibility'),
        ('depth_mode', 'Artwork depth'), ('foreground', 'Depth mask polarity'),
    ):
        widget = QComboBox()
        for value, title in disc_tattoo.CHOICES[key].items():
            widget.addItem(title, value)
        widget.currentIndexChanged.connect(editor.changed)
        form.addRow(label, widget)
        editor.disc_controls[key] = widget
    editor.disc_invert_artwork = QCheckBox('Invert artwork colours')
    editor.disc_invert_artwork.setToolTip('Invert the artwork used by the disc reflections.')
    editor.disc_invert_artwork.toggled.connect(editor.changed)
    form.addRow(editor.disc_invert_artwork)
    for key, label, suffix in (
        ('depth_mm', 'Depth range', ' mm'), ('softness', 'Artwork softness', ' px'),
        ('foil_strength', 'Holographic strength', ' %'),
    ):
        default, maximum = disc_tattoo.RANGES[key]
        widget = adjustment(label, default, 0, maximum)
        widget.spin.setSuffix(suffix)
        widget.changed.connect(editor.changed)
        form.addRow(widget)
        editor.disc_controls[key] = widget
    editor.disc_controls['optical_response'].setToolTip(
        'Focused Reflections sharpens the main reflection and makes artwork clearer inside bright rainbow bands.')
    editor.disc_controls['artwork_visibility'].setToolTip(
        'Keep the artwork faintly visible, or reveal it only in a reflection or rainbow band.')
    editor.disc_controls['depth_mode'].setToolTip(
        'Upload or auto-generate the depth map in the Artwork tab.')
    editor.disc_grooves = QCheckBox('Extra groove highlights')
    editor.disc_grooves.setChecked(True)
    editor.disc_grooves.toggled.connect(editor.changed)
    form.addRow(editor.disc_grooves)
    upload = QPushButton('Choose foil mask…')
    remove = QPushButton('Remove foil mask')
    upload.clicked.connect(lambda: choose_mask(editor))
    remove.clicked.connect(lambda: choose_mask(editor, clear=True))
    form.addRow(upload, remove)
    editor.disc_mask_name = QLabel()
    editor.disc_mask_name.setWordWrap(True)
    form.addRow(editor.disc_mask_name)
    help_text = QLabel('White reveals the foil. Black leaves the disc without rainbow in that area. Requires SDEC with Disc Tattoo support.')
    help_text.setWordWrap(True)
    form.addRow(help_text)
    parent.addWidget(panel)


def choose_mask(editor, clear=False):
    path = '' if clear else QFileDialog.getOpenFileName(
        editor, 'Choose foil mask', filter='Images (*.png *.jpg *.jpeg *.webp *.tif *.tiff *.bmp)')[0]
    if path or clear:
        editor.disc_mask_path = path
        editor.changed()


def apply(editor, project):
    cfg = disc_tattoo.project_settings(project)
    for key in disc_tattoo.CHOICES:
        widget = editor.disc_controls[key]
        widget.setCurrentIndex(widget.findData(cfg[key]))
    for key in disc_tattoo.RANGES:
        editor.disc_controls[key].set_value(cfg[key])
    editor.disc_grooves.setChecked(cfg['groove_detail'])
    editor.disc_invert_artwork.setChecked(cfg['invert_artwork'])
    editor.disc_mask_path = cfg['foil_mask']


def remember(editor, project):
    cfg = {key: editor.disc_controls[key].currentData() for key in disc_tattoo.CHOICES}
    cfg.update({key: editor.disc_controls[key].value() for key in disc_tattoo.RANGES})
    cfg['groove_detail'] = editor.disc_grooves.isChecked()
    cfg['invert_artwork'] = editor.disc_invert_artwork.isChecked()
    cfg['foil_mask'] = editor.disc_mask_path
    project['cd'] = cfg


def update(editor, active):
    editor.disc_panel.setVisible(active)
    editor.disc_panel.setEnabled(active and not editor.busy)
    controls = editor.disc_controls
    mask = controls['depth_mode'].currentData() == 'mask'
    full = controls['layout'].currentData() == 'full'
    controls['foreground'].setEnabled(mask)
    controls['depth_mm'].setEnabled(mask)
    controls['hub'].setEnabled(full)
    editor.disc_grooves.setEnabled(not full or controls['hub'].currentData() == 'clear')
    path = editor.disc_mask_path
    editor.disc_mask_name.setText(Path(path).name if path else 'Foil across the artwork')
