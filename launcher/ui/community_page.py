"""The community page: the publish site's config packages, in the launcher.

The page is one column of cards like the build page's: the about card (what an
ai-fix config is, how to share a fix — words only, no integration), the tool card
(the search, the refresh, the list's state) and one card per game.  A download
asks for its route first (auto / direct / the four proxy lines — the phone's own
picker), runs on a worker thread with its events on a queue the interface drains
(the runner's own pattern), and the finished package goes through the community
import's red lines before it lands as configs/<tid>--community.  The Build page's
config selector lists it from then on.
"""
from __future__ import annotations

import queue
import threading

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from launcher import community, configs as build_configs, scale, settings
from launcher.ui import clear_layout, dialogs, theme
from launcher.ui.cards import CardGroup, CenteredColumn, page_note_font, page_title_font
from launcher.ui.widgets import FlatButton
from porter import __version__ as porter_version


class CommunityPage(QWidget):
    """The community page: browse, search, download, import."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.words = app.words
        self.games: list[dict] = []
        self.stale = False
        self.failed = False           # the last fetch failed and there is no list to show
        self.loaded = False           # the first show fetches; later shows keep what is here
        self.loading = False
        self.pending_rebuild = False
        self.installed: set[str] = set()
        self.rows: dict[str, dict] = {}   # tid → the row's widgets (a refresh rebuilds them all)
        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.download_tid = ''        # the one download in flight ('' = none)
        self.cancel_requested = False
        QVBoxLayout(self)   # the page's own column; build() fills it (again)
        self.build()

    # ---- the layout ------------------------------------------------------------------

    def build(self) -> None:
        words = self.words
        clear_layout(self.layout())   # a rebuild starts from an empty page
        outer = self.layout()
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QScrollArea.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroller)
        body = CenteredColumn()
        scroller.setWidget(body)
        column = body.body_col
        user = scale.user_scale(self.app.settings.get('ui_scale'))

        self.headline = QLabel(words['community_headline'])
        self.headline.setObjectName('pageTitle')
        self.headline.setFont(page_title_font(user))
        self.subline = QLabel(words['community_subtitle'])
        self.subline.setObjectName('pageNote')
        self.subline.setFont(page_note_font(user))
        self.subline.setWordWrap(True)
        column.addWidget(self.headline)
        column.addWidget(self.subline)

        # The about card: what an ai-fix config is and how a fix is shared (words only;
        # the contribution itself is the repository's own flow, nothing is integrated).
        about = CardGroup(title=words['community_about_title'])
        column.addWidget(about)
        for key in ('community_about_ai', 'community_about_upload', 'community_about_redlines'):
            line = QLabel(words[key])
            line.setProperty('dim', True)
            line.setWordWrap(True)
            about.card.layout().addWidget(line)
        repo_row = QHBoxLayout()
        repo_row.addStretch(1)
        repo = FlatButton(words['community_open_repo'], 'quiet')
        repo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(community.REPO_URL)))
        repo_row.addWidget(repo)
        about.card.layout().addLayout(repo_row)

        # The tool card: the search, the refresh, and what the list is doing.
        tools = CardGroup()
        column.addWidget(tools)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(words['community_search_hint'])
        self.search.textChanged.connect(lambda _text: self.render_list())
        bar.addWidget(self.search, 1)
        self.refresh_button = FlatButton(words['community_refresh'], 'quiet')
        self.refresh_button.clicked.connect(lambda: self.load_index(refresh=True))
        bar.addWidget(self.refresh_button)
        tools.add_row(bar)
        self.state = QLabel('')
        self.state.setProperty('dim', True)
        self.state.setWordWrap(True)
        tools.add_row(self.state)

        # The games, one card each (render_list fills the column).
        self.list_col = QVBoxLayout()
        self.list_col.setSpacing(10)
        column.addLayout(self.list_col)
        column.addStretch(1)

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(100)
        self.poll_timer.timeout.connect(self.poll)

    def rebuild(self) -> None:
        """The page is built again (the settings changed).  A download in flight keeps
        its worker: the page rebuilds when it ends (the player's own pick is not the
        page's to throw away)."""
        if self.worker is not None and self.worker.is_alive():
            self.pending_rebuild = True
            return
        self.words = self.app.words
        self.build()
        self.render_list()

    # ---- the list --------------------------------------------------------------------

    def showEvent(self, event) -> None:
        """The first time the page shows, the index loads (the cache while it is fresh,
        the site past it); later shows keep what is here — the refresh button fetches."""
        super().showEvent(event)
        if not self.loaded:
            self.loaded = True
            self.load_index(refresh=False)

    def render_list(self) -> None:
        """The cards, re-read from self.games through the search box.  A refresh rebuilds
        them all; the one download in flight is rendered in its own state."""
        clear_layout(self.list_col)
        self.rows.clear()
        words = self.words
        shown = [game for game in self.games if community.matches(game, self.search.text())]
        if not shown and self.games:
            empty = QLabel(words['community_no_match'])
            empty.setProperty('dim', True)
            self.list_col.addWidget(empty)
        zh = self.app.settings.get('language') == 'zh'
        for game in shown:
            self.list_col.addWidget(self._game_card(game, zh))
        self.update_state_line()

    def _game_card(self, game: dict, zh: bool) -> QFrame:
        words = self.words
        card = QFrame()
        card.setObjectName('nxcard')
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        theme.styled_background(card)
        col = QVBoxLayout(card)
        col.setContentsMargins(18, 13, 18, 13)
        col.setSpacing(6)

        status_colour = {community.STATUS_VERIFIED: theme.READY,
                         community.STATUS_COMPILE_VERIFIED: theme.BUILDING}.get(
                             game['status'], theme.DIM)
        status_word = words.get(f"community_status_{game['status'].replace('-', '_')}",
                                game['status'])
        source = game['source']
        source_word = (words['community_source_user'] if source['kind'] == 'user'
                       else source['label'] or source['kind'])
        parts = [
            f'<span style="color:{theme.INK}; font-weight: bold;">{community.game_name(game, zh)}</span>',
            f'  <span style="color:{status_colour};">{status_word}</span>',
        ]
        if source_word:
            parts.append(f'  <span style="color:{theme.MUTED};">[{source_word}]</span>')
        head = QLabel(''.join(parts))
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)
        col.addWidget(head)

        meta = [f'<span style="color:{theme.MUTED};">{game["tid"]}</span>']
        if game['version']:
            fits = community.fits_app(game['version'], porter_version)
            word = words['community_base'].format(version=game['version']) if fits \
                else words['community_base_mismatch'].format(version=game['version'])
            colour = theme.MUTED if fits else theme.DANGER
            meta.append(f'  <span style="color:{colour};">{word}</span>')
        meta_label = QLabel(''.join(meta))
        meta_label.setTextFormat(Qt.RichText)
        meta_label.setWordWrap(True)
        col.addWidget(meta_label)

        if game['description']:
            description = QLabel(game['description'])
            description.setProperty('dim', True)
            description.setWordWrap(True)
            col.addWidget(description)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        progress = QProgressBar()
        progress.setRange(0, 100)
        progress.setTextVisible(False)
        progress.setFixedWidth(140)
        progress.setVisible(False)
        state = QLabel('')
        state.setProperty('dim', True)
        buttons.addWidget(progress)
        buttons.addWidget(state, 1)
        go_build = FlatButton(words['community_go_build'], 'quiet')
        go_build.clicked.connect(self.app.goto_build)
        download = FlatButton(words['community_download'], 'primary')
        download.clicked.connect(lambda _checked=False, g=game: self.row_button(g))
        buttons.addWidget(go_build)
        buttons.addWidget(download)
        col.addLayout(buttons)
        self.rows[game['tid']] = {'download': download, 'go_build': go_build,
                                  'progress': progress, 'state': state}
        self._render_row_state(game['tid'])
        return card

    def _render_row_state(self, tid: str) -> None:
        """One row's buttons follow the truth: imported (go build), downloading (cancel
        and the progress), or ready to download."""
        row = self.rows.get(tid)
        if row is None:
            return
        words = self.words
        downloading = self.download_tid == tid
        imported = tid in self.installed
        row['download'].setText(words['cancel'] if downloading else words['community_download'])
        row['download'].setVisible(not imported)
        row['download'].setEnabled(not self.download_tid or downloading)   # one at a time
        row['go_build'].setVisible(imported)
        row['progress'].setVisible(downloading)
        if not downloading:
            row['state'].setText('')

    def update_state_line(self) -> None:
        words = self.words
        if self.loading:
            self.state.setText(words['community_loading'])
        elif self.failed:
            self.state.setText(words['community_load_failed'])
        else:
            count = words['community_count'].format(n=len(self.games))
            self.state.setText(f'{count} · {words["community_offline"]}' if self.stale else count)

    # ---- the index -------------------------------------------------------------------

    def load_index(self, refresh: bool) -> None:
        """The index on a worker thread (the network never freezes the interface); the
        answer arrives on the event queue, as the runner's do."""
        if self.loading or self.download_tid:
            return   # one worker at a time (the page keeps one worker reference)
        self.loading = True
        self.failed = False
        self.update_state_line()
        self.refresh_button.setEnabled(False)

        def work():
            try:
                games, stale = community.read_index(refresh=refresh)
                self.events.put({'ev': 'index', 'games': games, 'stale': stale})
            except (OSError, community.CommunityError):
                self.events.put({'ev': 'index_failed'})
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.poll_timer.start()

    # ---- the download ----------------------------------------------------------------

    def row_button(self, game: dict) -> None:
        """The row's one button: Download starts the route sheet, Cancel stops the one
        download in flight."""
        if self.download_tid == game['tid']:
            self.cancel_requested = True
            row = self.rows.get(game['tid'])
            if row is not None:   # say so at once: the worker reports the cancel later
                row['download'].setEnabled(False)
                row['state'].setText(self.words['community_cancelling'])
            return
        if self.download_tid or self.loading or game['tid'] in self.installed:
            return   # one worker at a time; an imported row has no download button
        self.start_download(game)

    def start_download(self, game: dict) -> None:
        words = self.words
        tid = game['tid']
        route = self._pick_route(game)
        if route is None:
            return
        self.download_tid = tid
        self.cancel_requested = False
        self._render_row_state(tid)
        self._set_download_state(tid, words['community_download'] + '…')

        def work():
            zip_path = community.cache_dir() / f'{tid}.zip'
            try:
                path, route_id = community.download(
                    game, route, community.cache_dir(),
                    on_progress=lambda frac: self.events.put(
                        {'ev': 'progress', 'tid': tid, 'frac': frac}),
                    cancelled=lambda: self.cancel_requested)
                self.events.put({'ev': 'route_ok', 'route': route_id})
                if self.cancel_requested:
                    raise community.DownloadCancelled('cancelled')
                result = community.import_package(path, build_configs.configs_home())
                if result.result != 'conflict':
                    path.unlink(missing_ok=True)   # a conflict keeps the package for the replace
                self.events.put({'ev': 'imported', 'tid': tid, 'result': result})
            except community.DownloadCancelled:
                zip_path.unlink(missing_ok=True)
                self.events.put({'ev': 'cancelled', 'tid': tid})
            except ValueError as error:
                zip_path.unlink(missing_ok=True)
                self.events.put({'ev': 'rejected', 'tid': tid, 'error': str(error)})
            except (OSError, community.CommunityError) as error:
                zip_path.unlink(missing_ok=True)
                self.events.put({'ev': 'failed', 'tid': tid, 'error': str(error)})
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.poll_timer.start()

    def _pick_route(self, game: dict) -> dict | None:
        """The route sheet: auto (the fallback chain), the direct link, the four proxy
        lines — the one that last succeeded is pre-selected."""
        words = self.words
        available = community.routes(game['download'])
        current = community.default_route(available, self.app.settings.get('community_route') or 'auto')
        dialog = dialogs.ChoiceDialog(self, words['community_route_title'])
        ids = {}
        for route in available:
            if route['id'] == community.AUTO_ROUTE:
                label = f"{words['community_route_auto']} — {words['community_route_auto_hint']}"
            elif route['id'] == community.DIRECT_ROUTE:
                label = f"{words['community_route_direct']} — {route['host']}"
            else:
                label = f"{route['name']} — {route['host']}"
            ids[dialog.add_option(label, checkable=True, checked=(route['id'] == current['id']))] = route
        picked = dialog.exec()
        return ids.get(picked)

    def _set_download_state(self, tid: str, text: str) -> None:
        row = self.rows.get(tid)
        if row is not None:
            row['state'].setText(text)

    # ---- the events (the runner's own pattern: a queue the interface drains) -----------

    def poll(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                if self.worker is None or not self.worker.is_alive():
                    self.poll_timer.stop()
                return
            self.handle(event)

    def handle(self, event: dict) -> None:
        kind = event.get('ev')
        if kind == 'index':
            self.loading = False
            self.failed = False
            self.refresh_button.setEnabled(True)
            self.games = event['games']
            self.stale = bool(event['stale'])
            self.installed = community.installed_tids(build_configs.configs_home())
            self.render_list()
        elif kind == 'index_failed':
            self.loading = False
            self.failed = True
            self.refresh_button.setEnabled(True)
            self.update_state_line()
        elif kind == 'route_ok':
            self.remember_route(event['route'])
        elif kind == 'progress':
            self._download_progress(event['tid'], event['frac'])
        elif kind == 'imported':
            self.download_finished(event['tid'])
            self.import_done(event['tid'], event['result'])
        elif kind == 'rejected':
            self.download_finished(event['tid'])
            dialogs.message(self, self.words['app_title'],
                            self.words['community_import_rejected'].format(error=event['error']),
                            'error')
        elif kind == 'failed':
            self.download_finished(event['tid'])
            self.app.toast.show_message(
                self.words['community_download_failed'].format(error=event['error']), 'error')
        elif kind == 'cancelled':
            self.download_finished(event['tid'])

    def _download_progress(self, tid: str, frac: float) -> None:
        row = self.rows.get(tid)
        if row is None:
            return
        if frac >= 0:
            row['progress'].setRange(0, 100)
            row['progress'].setValue(round(max(0.0, min(1.0, frac)) * 100))
        else:
            row['progress'].setRange(0, 0)   # no total: the busy indicator

    def download_finished(self, tid: str) -> None:
        self.download_tid = ''
        self.cancel_requested = False
        self.worker = None
        self._render_row_state(tid)
        if self.pending_rebuild:
            self.pending_rebuild = False
            self.rebuild()

    def remember_route(self, route_id: str) -> None:
        """The route that worked is the next download's pre-selected one."""
        current = settings.load()
        current['community_route'] = route_id
        settings.save(current)
        self.app.settings['community_route'] = route_id

    def import_done(self, tid: str, result) -> None:
        words = self.words
        zip_path = community.cache_dir() / f'{tid}.zip'
        if result.result == 'conflict':
            if dialogs.confirm(self, words['community_conflict_title'],
                               words['community_conflict_text'].format(tid=tid)):
                self.replace_import(tid)
            else:
                zip_path.unlink(missing_ok=True)   # the player keeps the old config
            return
        zip_path.unlink(missing_ok=True)
        if result.result == 'parked':
            self.app.toast.show_message(words['community_import_done'].format(name=result.folder))
        elif result.result == 'same':
            self.app.toast.show_message(words['community_import_same'])
        self.installed = community.installed_tids(build_configs.configs_home())
        self._render_row_state(tid)

    def replace_import(self, tid: str) -> None:
        """The player said yes to the replace.  The first import kept the package for
        exactly this: it lands again over the old community folder (on a worker)."""
        game = next((g for g in self.games if g['tid'] == tid), None)
        zip_path = community.cache_dir() / f'{tid}.zip'
        if game is None or not zip_path.is_file():
            return
        self.download_tid = tid
        self.cancel_requested = False
        self._render_row_state(tid)

        def work():
            try:
                if self.cancel_requested:
                    raise community.DownloadCancelled('cancelled')
                result = community.import_package(zip_path, build_configs.configs_home(),
                                                  replace=True)
                self.events.put({'ev': 'imported', 'tid': tid, 'result': result})
            except community.DownloadCancelled:
                zip_path.unlink(missing_ok=True)   # the player keeps the old config
                self.events.put({'ev': 'cancelled', 'tid': tid})
            except ValueError as error:
                zip_path.unlink(missing_ok=True)
                self.events.put({'ev': 'rejected', 'tid': tid, 'error': str(error)})
            except (OSError, community.CommunityError) as error:
                zip_path.unlink(missing_ok=True)
                self.events.put({'ev': 'failed', 'tid': tid, 'error': str(error)})
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.poll_timer.start()
