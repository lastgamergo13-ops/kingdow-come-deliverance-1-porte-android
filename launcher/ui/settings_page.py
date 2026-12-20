"""The settings page: where prod.keys is, how the interface looks.

The page is laid out in panels (the build's keys and profile package, the interface's
language and scale); the fields, their pickers and the saving are the existing ones,
unchanged. The data directory is not here: it is fixed at the XDG default.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QDoubleSpinBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                               QVBoxLayout, QWidget)

from launcher import configs as build_configs
from launcher import runner, settings
from launcher.ui import clear_layout, dialogs, theme
from launcher.ui.widgets import FlatButton
from porter import config as porter_config
from porter import config_store


class SettingsPage(QWidget):
    """The settings: prod.keys, the firmware, the profiles, the language, the size."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.words = app.words
        self.importing = False
        self.save_button = None   # set by build(); the save flash speaks on it
        QVBoxLayout(self)   # the page's own column; build() fills it (again)
        self.build()

    def build(self) -> None:
        clear_layout(self.layout())   # a rebuild starts from an empty page
        words = self.words
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QScrollArea.NoFrame)
        self.layout().addWidget(scroller)
        body = QWidget()
        scroller.setWidget(body)
        column = QVBoxLayout(body)
        column.setContentsMargins(16, 16, 16, 16)
        column.setSpacing(12)

        def grid_of(group: QGroupBox) -> QGridLayout:
            grid = QGridLayout(group)
            grid.setContentsMargins(14, 8, 14, 12)
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(6)
            return grid

        # Building: prod.keys.  It lives in the porter's own config (shared with the
        # desktop tool and the CLI), and the port cannot start without it.
        build = QGroupBox(words['set_build'])
        column.addWidget(build)
        grid = grid_of(build)
        self.keys = QLineEdit(str(porter_config.load().get('keys') or ''))
        grid.addWidget(QLabel(words['set_keys']), 0, 0)
        grid.addWidget(self.keys, 0, 1)
        keys_browse = FlatButton(words['browse'], 'quiet')
        keys_browse.clicked.connect(self.pick_keys)
        grid.addWidget(keys_browse, 0, 2)
        keys_hint = QLabel(words['set_keys_hint'])
        keys_hint.setProperty('dim', True)
        keys_hint.setWordWrap(True)
        grid.addWidget(keys_hint, 1, 1, 1, 2)

        # The firmware: one zip for the machine (the emulator kind), unpacked into the
        # data folder; the porter reads it from its own config, the way it reads keys.
        self.firmware_name = QLabel()
        self.firmware_name.setProperty('dim', True)
        grid.addWidget(QLabel(words['set_firmware']), 2, 0)
        grid.addWidget(self.firmware_name, 2, 1)
        self.firmware_button = FlatButton(words['set_firmware_import'], 'quiet')
        self.firmware_button.clicked.connect(self.pick_firmware)
        grid.addWidget(self.firmware_button, 2, 2)
        self.firmware_clear = FlatButton(words['set_firmware_clear'], 'quiet')
        self.firmware_clear.clicked.connect(self.clear_firmware)
        grid.addWidget(self.firmware_clear, 2, 3)
        firmware_hint = QLabel(words['set_firmware_hint'])
        firmware_hint.setProperty('dim', True)
        firmware_hint.setWordWrap(True)
        grid.addWidget(firmware_hint, 3, 1, 1, 3)
        self.refresh_firmware()

        grid.addWidget(QLabel(words['set_profiles']), 4, 0)
        self.profiles_button = FlatButton(words['browse'], 'quiet')
        self.profiles_button.clicked.connect(self.pick_profiles)
        grid.addWidget(self.profiles_button, 4, 1)
        profiles_hint = QLabel(words['set_profiles_hint'])
        profiles_hint.setProperty('dim', True)
        profiles_hint.setWordWrap(True)
        grid.addWidget(profiles_hint, 5, 1, 1, 2)

        # The build configs: main is built in (never a folder, never deletable), edge
        # arrives with the package, the rest are imported.  The build page's selector
        # lists the same folders (the porter reads them through NX2A_CONFIGS).
        self.configs_group = QGroupBox(words['set_configs'])
        column.addWidget(self.configs_group)
        self.configs_col = QVBoxLayout(self.configs_group)
        self.configs_col.setContentsMargins(14, 8, 14, 12)
        self.configs_col.setSpacing(6)
        self.refresh_configs()

        # The interface: the language and the scale.
        face = QGroupBox(words['set_ui'])
        column.addWidget(face)
        grid = grid_of(face)
        # The language picker is a button opening a choice sheet (no QComboBox: its
        # dropdown is an xdg_popup, and gamescope's xdg_popup kills the process).
        self._language = 'zh' if self.app.settings.get('language') == 'zh' else 'en'
        self.language = FlatButton(self._language_text(), 'quiet')
        self.language.clicked.connect(self._pick_language)
        grid.addWidget(QLabel(self.words['set_language']), 0, 0)
        grid.addWidget(self.language, 0, 1)
        self.ui_scale = QDoubleSpinBox()
        self.ui_scale.setRange(0.5, 3.0)
        self.ui_scale.setSingleStep(0.1)
        self.ui_scale.setValue(float(self.app.settings.get('ui_scale') or 1.0))
        grid.addWidget(QLabel(self.words['set_scale']), 1, 0)
        grid.addWidget(self.ui_scale, 1, 1)

        column.addStretch(1)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save = FlatButton(words['set_save'], 'primary')
        save.clicked.connect(self.save)
        save_row.addWidget(save)
        column.addLayout(save_row)
        self.save_button = save

    def rebuild(self) -> None:
        """The page is built again (the settings changed)."""
        self.words = self.app.words   # the language may have changed with the settings
        self.importing = False
        self.build()

    def _language_text(self) -> str:
        return self.words['language_zh'] if self._language == 'zh' else self.words['language_en']

    def _pick_language(self) -> None:
        """The interface language, picked on a choice sheet (no popup: gamescope kills
        those). The pick sits on the button until 保存 writes it."""
        dialog = dialogs.ChoiceDialog(self, self.words['set_language'])
        ids = {}
        for code, word in (('zh', self.words['language_zh']), ('en', self.words['language_en'])):
            ids[dialog.add_option(word, checkable=True, checked=(code == self._language))] = code
        picked = dialog.exec()
        if picked in ids:
            self._language = ids[picked]
            self.language.setText(self._language_text())

    # ---- what the player picks --------------------------------------------------------

    def pick_keys(self) -> None:
        chosen = dialogs.choose_file(self, self.words['set_keys'], self.words,
                                     [('All files', '*')])
        if chosen:
            self.keys.setText(chosen)

    def refresh_firmware(self) -> None:
        """The firmware row says what is imported (the zip's name) and whether there is
        anything to clear."""
        from launcher import firmware
        name = firmware.imported_name() if firmware.nca_folder() else ''
        words = self.words
        self.firmware_name.setText(name or words['set_firmware_none'])
        self.firmware_button.setText(words['set_firmware_reimport'] if name
                                     else words['set_firmware_import'])
        self.firmware_clear.setVisible(bool(name))

    def pick_firmware(self) -> None:
        chosen = dialogs.choose_file(self, self.words['set_firmware'], self.words,
                                     [('Firmware zip', '*.zip'), ('All files', '*')])
        if chosen:
            self.import_firmware(chosen)

    def import_firmware(self, path: str) -> None:
        from launcher import firmware
        words = self.words
        try:
            count = firmware.import_zip(Path(path))
        except (OSError, ValueError) as error:
            dialogs.message(self, words['app_title'],
                            words['set_firmware_failed'].format(error=error), 'error')
            return
        dialogs.message(self, words['app_title'],
                        words['set_firmware_imported'].format(name=Path(path).name, count=count))
        self.refresh_firmware()

    def clear_firmware(self) -> None:
        from launcher import firmware
        firmware.clear()
        dialogs.message(self, self.words['app_title'], self.words['set_firmware_cleared'])
        self.refresh_firmware()

    def pick_profiles(self) -> None:
        """Import a package of game profiles (the thin package needs them to port)."""
        chosen = dialogs.choose_file(self, self.words['set_profiles'], self.words,
                                     [('Profile package', '*.zip'), ('All files', '*.*')])
        if chosen:
            self.import_profiles(chosen)

    # ---- the build configs --------------------------------------------------------------

    def refresh_configs(self) -> None:
        """The configs list, re-read from the configs folder: main (built in, not
        deletable), edge (from the package, deletable), then every imported config with
        its description and its drift badge."""
        clear_layout(self.configs_col)
        words = self.words
        root = build_configs.configs_home()
        self.configs_col.addLayout(self._config_row('main', words['config_main_note'], None))
        edge = build_configs.read_edge(root)
        if edge is not None:
            self.configs_col.addLayout(self._config_row('edge', edge['description'], edge['folder']))
        imported = build_configs.list_imported(root)
        for entry in imported:
            self.configs_col.addLayout(
                self._config_row(entry['name'], entry['description'] or entry['title'], entry['folder']))
        if edge is None and not imported:
            empty = QLabel(words['config_empty'])
            empty.setProperty('dim', True)
            self.configs_col.addWidget(empty)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        import_button = FlatButton(words['config_import'], 'quiet')
        import_button.clicked.connect(self.import_config)
        bar.addWidget(import_button)
        hint = QLabel(words['config_import_hint'])
        hint.setProperty('dim', True)
        hint.setWordWrap(True)
        bar.addWidget(hint, 1)
        self.configs_col.addLayout(bar)

    def _config_row(self, name: str, note: str, folder: Path | None) -> QHBoxLayout:
        """One config on the list: the name, a dim note (the description), the drift
        badge when the config's patched code has moved on, and a delete button — main
        gets neither badge nor button."""
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel(name))
        note_label = QLabel(note)
        note_label.setProperty('dim', True)
        note_label.setWordWrap(True)
        row.addWidget(note_label, 1)
        if folder is not None:
            badge = self._drift_badge(folder)
            if badge is not None:
                row.addWidget(badge)
            delete = FlatButton(self.words['config_delete'], 'quiet')
            delete.clicked.connect(lambda _checked=False, f=folder, n=name: self.delete_config(f, n))
            row.addWidget(delete)
        return row

    def _drift_badge(self, folder: Path) -> QLabel | None:
        """The app's drift badge, the same words: the config's overlay patches files the
        tree has changed since the config recorded them (config_store.drift against the
        tree the build runs from)."""
        root = runner.porter_root()
        if root is None:
            return None
        try:
            moved = config_store.drift(folder, root)
        except OSError:
            return None
        if not moved:
            return None
        badge = QLabel(self.words['config_drift'])
        badge.setProperty('status', 'bad')
        return badge

    def import_config(self) -> None:
        """Import a config folder or a .zip package: the validation (the manifest, every
        file's sha256) runs before anything lands; a taken name asks replace/cancel."""
        words = self.words
        sheet = dialogs.ChoiceDialog(self, words['config_import'])
        folder_id = sheet.add_option(words['config_import_folder'])
        zip_id = sheet.add_option(words['config_import_zip'])
        picked = sheet.exec()
        if picked == folder_id:
            chosen = dialogs.choose_file(self, words['config_import'], words, folder=True)
        elif picked == zip_id:
            chosen = dialogs.choose_file(self, words['config_import'], words,
                                         [('Config package', '*.zip'), ('All files', '*.*')])
        else:
            return
        if not chosen:
            return
        try:
            landed = build_configs.import_config(
                Path(chosen),
                ask_replace=lambda name: dialogs.confirm(
                    self, words['app_title'], words['config_import_replace'].format(name=name)))
        except ValueError as error:
            dialogs.message(self, words['app_title'],
                            words['config_import_failed'].format(error=error), 'error')
            return
        if landed is None:
            return   # the replace was refused: nothing moved
        dialogs.message(self, words['app_title'], words['config_imported'].format(name=landed.name))
        self.refresh_configs()

    def delete_config(self, folder: Path, name: str) -> None:
        """Delete one config folder (the app's Configs.delete: only its own tree goes;
        packs already built with it are not touched)."""
        words = self.words
        if not dialogs.danger_confirm(self, words['config_delete_title'],
                                      words['config_delete_confirm'].format(name=name),
                                      words['config_delete_note'], words['config_delete']):
            return
        if not build_configs.delete_config(folder):
            dialogs.message(self, words['app_title'],
                            words['config_delete_failed'].format(name=name), 'error')
            return
        self.refresh_configs()

    def import_profiles(self, path: str) -> None:
        words = self.words
        root = runner.porter_root()
        if not root:
            dialogs.message(self, words['app_title'], words['build_no_porter'].format(path=path),
                            'error')
            return
        if self.importing:
            return   # one import at a time; the button is asleep meanwhile
        self.importing = True
        self.profiles_button.setEnabled(False)
        runner.run_text_async(root, ['profiles', 'import', path],
                              lambda code, out, err: self.import_done(path, code, out, err))

    def import_done(self, path: str, code: int, out: str, err: str) -> None:
        """The import came back (on the interface's loop)."""
        self.importing = False
        self.profiles_button.setEnabled(True)
        words = self.words
        if code != 0:
            dialogs.message(self, words['app_title'],
                            words['profiles_failed'].format(message=err or out), 'error')
            return
        dialogs.message(self, words['app_title'], out or words['profiles_imported'])

    def save(self) -> None:
        """Save the settings: the values go in, the page says so on the button
        itself (a quiet flash, not a dialog); failures still speak up."""
        words = self.words
        # Start from the file's current truth, not the session's copy: the firmware
        # import writes its name at import time, and a save built from app.settings
        # (loaded at startup) would write the stale name back over it.
        current = settings.load()
        current['language'] = self._language
        try:
            current['ui_scale'] = float(self.ui_scale.value())
        except ValueError:
            current['ui_scale'] = 1.0
        if current['ui_scale'] <= 0:
            current['ui_scale'] = 1.0
        settings.save(current)
        try:
            porter_config.set_value('keys', self.keys.text().strip())
        except OSError as error:
            dialogs.message(self, words['app_title'],
                            words['set_keys_failed'].format(error=error), 'error')
            return
        self.app.reload_settings()
        # Saved: the button says so for a moment, then goes back to its word.
        if self.save_button is not None:
            from PySide6.QtCore import QTimer
            original = words['set_save']
            self.save_button.setText(words['set_saved'])
            self.save_button.setEnabled(False)
            QTimer.singleShot(1200, lambda: (self.save_button.setText(original),
                                             self.save_button.setEnabled(True)))
