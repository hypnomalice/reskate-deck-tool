import gc
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QSignalBlocker
from PySide6.QtTest import QTest

from qt_ui import Creator, QDialog, QFileDialog, QListWidget, QMessageBox, MODES, application, default_deck


class DeckActionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / 'art.png'
        Image.new('RGB', (128, 512), '#365873').save(self.image)
        self.enterContext(patch.object(Creator, 'start_worker', lambda self: None))
        with patch.object(Creator, 'check_updates', lambda self: None):
            self.window = Creator()
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()

    def tearDown(self):
        window = self.window
        window.preview_timer.stop()
        window.animation_timer.stop()
        window.poll_timer.stop()
        window.spring_timer.stop()
        window.shaker_timer.stop()
        window.baseline = window.workspace()
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        del self.window, window
        gc.collect()

    def two_decks(self):
        window = self.window
        window.decks = [dict(default_deck(name), images=[str(self.image), None])
                        for name in ('Amber Foil', 'Blue Foil')]
        window.selected = 0
        window.apply_deck()
        with QSignalBlocker(window.export_mode):
            window.export_mode.setCurrentIndex(window.export_mode.findData('fbmod'))
        window.update_export_controls()

    def test_active_deck_stays_visible_and_actions_name_it(self):
        self.two_decks()
        window = self.window
        window.deck_search.setText('Blue')
        self.assertFalse(window.deck_list.item(0).isHidden())
        self.assertTrue(window.deck_list.item(0).isSelected())
        self.assertIn('Selected', window.deck_list.item(0).text())
        self.assertIn('selected deck', window.deck_count.text())
        self.assertIn('Amber Foil', window.export_hint.text())
        with patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')) as file:
            window.export_button.click()
            self.assertEqual(file.call_args.args[2], 'Amber Foil.fbmod')
            window.pack_button.click()
            self.assertEqual(file.call_args.args[2], 'Deck Pack.fbmod')
        with patch.object(QFileDialog, 'getSaveFileName',
                          return_value=(str(self.root / 'export.fbmod'), '')), \
             patch('qt_ui.engine.export_pack') as exporter, \
             patch('qt_ui.threading.Thread.start', autospec=True) as start:
            window.export_button.click()
            start.call_args.args[0].run()
            self.assertEqual([deck['name'] for deck in exporter.call_args.args[0]],
                             ['Amber Foil'])
            window.set_busy(False)
            window.pack_button.click()
            start.call_args.args[0].run()
            self.assertEqual([deck['name'] for deck in exporter.call_args.args[0]],
                             ['Amber Foil', 'Blue Foil'])
            window.set_busy(False)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as confirm:
            window.remove_button.click()
            self.assertIn('Amber Foil', confirm.call_args.args[2])
            self.assertEqual(len(window.decks), 2)
        window.deck_list.setCurrentRow(1)
        self.assertTrue(window.deck_list.item(0).isHidden())
        self.assertIn('Blue Foil', window.export_button.toolTip())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            window.remove_button.click()
        self.assertEqual(window.current()['name'], 'Amber Foil')
        self.assertFalse(window.deck_list.item(0).isHidden())
        self.assertFalse(window.remove_button.isEnabled())
        self.assertFalse(window.remove_action.isEnabled())

    def test_fresh_workspace_and_relink_artwork(self):
        window = self.window
        self.assertEqual(window.preview_action.text(), 'Choose an effect…')
        viewport = window.board.parentWidget()
        # The preview column has a narrow gutter beside the board canvas.
        self.assertGreaterEqual(window.board.width(), viewport.width() - 10)
        self.assertFalse(window.export_button.isEnabled())
        window.effect_picker.setCurrentIndex(1)
        self.assertEqual(window.preview_action.text(), 'Add artwork…')
        self.assertEqual(window.inspector_tabs.tabText(window.inspector_tabs.currentIndex()), 'Info')
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(self.image), '')):
            window.preview_action.click()
        self.assertTrue(window.export_button.isEnabled())
        self.assertFalse(window.preview_prompt.isVisible())
        self.assertIs(window.inspector_tabs.currentWidget(), window.artwork_scroll)

        target = self.root / 'missing-art-project.json'
        self.assertTrue(window.write_project(target))
        self.image.rename(self.root / 'replacement.png')
        window.load_project(target)
        self.assertEqual(window.preview_action.text(), 'Relink artwork…')
        self.assertIn('art.png', window.preview_prompt_text.text())
        self.assertFalse(window.export_button.isEnabled())
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(self.root / 'replacement.png'), '')):
            window.preview_action.click()
        self.assertTrue(window.export_button.isEnabled())
        self.assertFalse(window.preview_prompt.isVisible())

    def test_pack_check_opens_the_chosen_missing_artwork(self):
        self.two_decks()
        window = self.window
        window.decks[1].update(mode='classic',images=[None,None])
        window.apply_deck()
        window.deck_search.setText('Amber')
        window.project_library.show_library()

        def choose_issue(dialog):
            issues = dialog.findChild(QListWidget)
            self.assertEqual(issues.count(),2)
            self.assertIn('Blue Foil',issues.item(0).text())
            self.assertIn('second picture',issues.item(1).text())
            issues.setCurrentRow(1)
            return QDialog.Accepted

        with patch.object(QDialog,'exec',choose_issue), \
             patch.object(QFileDialog,'getOpenFileName',return_value=(str(self.image),'')):
            window.pack_button.click()
        self.assertEqual(window.current()['name'],'Blue Foil')
        self.assertFalse(window.project_library.is_open())
        self.assertEqual(window.current()['images'],[None,str(self.image)])
        self.assertTrue(window.deck_list.item(1).isSelected())
        self.assertFalse(window.deck_list.item(1).isHidden())
        self.assertIs(window.inspector_tabs.currentWidget(),window.artwork_scroll)

    def test_library_keeps_project_edits_and_exposes_pack_export(self):
        self.two_decks()
        window = self.window
        library = window.project_library
        window.author.setText('Unsaved author')
        original_parent = window.board.parentWidget()
        window.library_button.click()
        self.assertTrue(library.is_open())
        self.assertIsNot(window.board.parentWidget(),original_parent)
        self.assertTrue(window.board.isVisible())
        self.assertFalse(window.export_button.isVisible())
        self.assertTrue(window.pack_button.isVisible())
        library.search.setText('Blue')
        self.assertTrue(library.grid.item(0).isHidden())
        self.assertFalse(library.grid.item(1).isHidden())
        library.grid.setCurrentRow(1)
        self.assertEqual(window.current()['name'],'Blue Foil')
        with patch.object(QFileDialog,'getSaveFileName',return_value=('','')) as file:
            window.pack_button.click()
        self.assertEqual(file.call_args.args[2],'Deck Pack.fbmod')
        library.grid.itemActivated.emit(library.grid.item(1))
        self.assertFalse(library.is_open())
        self.assertIs(window.board.parentWidget(),original_parent)
        self.assertEqual(window.current()['name'],'Blue Foil')
        self.assertEqual(window.decks[0]['author'],'Unsaved author')
        self.assertTrue(window.export_button.isVisible())
        window.library_button.click()
        self.assertEqual(library.search.text(),'Blue')

    def test_library_restores_scroll_and_can_add_a_deck(self):
        window = self.window
        window.decks = [default_deck(f'Test deck {i+1}') for i in range(30)]
        window.apply_deck()
        library = window.project_library
        window.library_button.click()
        self.app.processEvents()
        bar = library.grid.verticalScrollBar()
        scroll = bar.maximum()
        self.assertGreater(scroll,0)
        bar.setValue(scroll)
        library.show_editor()
        self.app.processEvents()
        library.show_library()
        self.app.processEvents()
        self.assertEqual(bar.value(),scroll)
        library.add_deck()
        self.assertFalse(library.is_open())
        self.assertEqual(len(window.decks),31)
        self.assertIs(window.inspector_tabs.currentWidget(),window.info_scroll)

    def test_hidden_shaker_piece_survives_save_and_reopen(self):
        window = self.window
        third = self.root/'third.png'
        third.write_bytes(self.image.read_bytes())
        window.current().update(mode='shaker',images=[str(self.image),None],
                                shaker={'pieces':[{'image':str(self.image)},
                                                  {'image':str(self.image)},
                                                  {'image':str(third),'width_mm':38,'weight':2.5,
                                                   'collision':'circle','rim_mm':3.25}]})
        window.apply_deck()
        self.assertTrue(window.shaker_toolbar.isVisible())
        window.shaker_count.setCurrentIndex(1)
        third.unlink()
        self.assertEqual(window.export_problem([window.current()],'zip'),'')
        self.assertEqual(len(window.current()['shaker']['pieces']),2)
        project = self.root/'shaker.json'
        self.assertTrue(window.write_project(project))
        window.load_project(project)
        self.assertEqual(window.shaker_count.currentIndex(),1)
        window.shaker_count.setCurrentIndex(2)
        piece = window.current()['shaker']['pieces'][2]
        self.assertEqual(Path(piece['image']),third.resolve())
        self.assertEqual((piece['width_mm'],piece['weight'],piece['collision'],piece['rim_mm']),
                         (38,2.5,'circle',3.25))
        self.assertEqual(window.shaker_rows[2]['button'].text(),third.name)
        self.assertIn('third.png',window.export_problem([window.current()],'zip'))

    def test_artwork_tab_keeps_orbit_until_placement_is_started(self):
        self.two_decks()
        window = self.window
        window.view_mode.setCurrentText('3D')
        window.preview_orbit_changed(29.,12.,False)
        window.inspector_tabs.setCurrentWidget(window.artwork_scroll)
        self.assertEqual(window.view_mode.currentText(),'3D')
        self.assertTrue(window.view_mode.isEnabled())
        self.assertTrue(window.adjust_button.isVisible())
        self.assertFalse(window.board.edit_artwork)
        window.adjust_button.click()
        self.assertEqual(window.view_mode.currentText(),'2D')
        self.assertTrue(window.board.edit_artwork)
        window.close_placement()
        self.assertIs(window.inspector_tabs.currentWidget(),window.artwork_scroll)
        self.assertEqual(window.view_mode.currentText(),'3D')
        self.assertEqual((window.board.yaw,window.board.pitch),(29.,12.))
        window.adjust_button.click()
        window.select_deck(1)
        self.assertEqual(window.view_mode.currentText(),'3D')
        self.assertFalse(window.board.edit_artwork)

    def test_save_shortcut_reuses_path_and_open_has_a_shortcut(self):
        window = self.window
        target = self.root / 'first.json'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target), '')) as file:
            QTest.keyClick(window, Qt.Key_S, Qt.ControlModifier)
            self.app.processEvents()
            self.assertTrue(target.is_file())
            QTest.keyClick(window, Qt.Key_S, Qt.ControlModifier)
            self.app.processEvents()
            self.assertEqual(file.call_count, 1)
        other = self.root / 'copy.json'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(other), '')) as file:
            QTest.keyClick(window, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
            self.app.processEvents()
            self.assertTrue(other.is_file())
            self.assertEqual(file.call_count, 1)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(target), '')) as file:
            QTest.keyClick(window, Qt.Key_O, Qt.ControlModifier)
            self.app.processEvents()
            file.assert_called_once()
            self.assertEqual(window.path, target)

    def test_all_tabs_and_effects_remain_available(self):
        window = self.window
        tabs = window.inspector_tabs
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ['Info', 'Artwork', 'Effects', 'Finish'])
        names = [window.effect_picker.itemText(i) for i in range(1, window.effect_picker.count())]
        self.assertEqual(names, list(MODES.values()))
        window.legacy_effects_enabled = True
        window.refresh_effect_choices(window.current()['mode'])
        legacy = [window.effect_picker.itemText(i)
                  for i in range(1, window.effect_picker.count())]
        self.assertEqual(legacy[:len(names)], names)
        self.assertIn('CD Hologram [Legacy]', legacy)
        self.assertIn('Liquid Bottle [Legacy]', legacy)

    def test_controls_have_names_and_preview_supports_keyboard_orbit(self):
        window = self.window
        for widget in (window.effect_picker, window.export_mode, window.view_mode,
                       window.angle.slider, window.board):
            self.assertTrue(widget.accessibleName())
        window.board.setFocus()
        QTest.keyClick(window.board, Qt.Key_Right)
        self.assertEqual(window.board.yaw, 5.)
        QTest.keyClick(window.board, Qt.Key_Home)
        self.assertEqual(window.board.yaw, 0.)
