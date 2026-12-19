"""SulamiDev-Notes (PyQt6) - Operating Systems Course Project."""

import os, re, sys, threading
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QInputDialog, QLabel,
    QMainWindow, QMessageBox, QTabWidget, QTextEdit,
)
import file_ops as fo

try:
    from spellchecker import SpellChecker
except ImportError:
    SpellChecker = None

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
ICON_PATH = os.path.join(BASE_DIR, "images", "icon.svg")
FILTER = "Text Files (*.txt);;All Files (*)"
AR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
EN_RE = re.compile(r"[A-Za-z]")
WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")

LIGHT = (
    "QMainWindow,QMenuBar,QMenu{background:#e8e6e1;color:#2b2b2b}"
    "QMenu::item:selected{background:#d8d5ce}"
    "QTabWidget,QTabBar{background:#e8e6e1}"
    "QTabWidget::pane{border:0;background:#f4f3ef}"
    "QTabBar::tab{background:#dedcd6;color:#555;padding:4px 10px;min-width:85px;max-width:170px;height:24px;border:0;margin-right:1px}"
    "QTabBar::tab:selected{background:#f4f3ef;color:#222}"
    "QTabBar::close-button{background:#d4d1c9;border-radius:3px;margin:2px}"
    "QTabBar::close-button:hover{background:#c2beb4}"
    "QTextEdit{background:#f4f3ef;color:#2b2b2b;border:0}"
    "QStatusBar,QLabel{background:#e8e6e1;color:#444}"
)
DARK = (
    "QMainWindow,QMenuBar,QMenu{background:#1e1e1e;color:#eee}"
    "QMenu::item:selected{background:#3a3a3a}"
    "QTabWidget,QTabBar{background:#252526}"
    "QTabWidget::pane{border:0;background:#1e1e1e}"
    "QTabBar::tab{background:#2d2d2d;color:#bbb;padding:4px 10px;min-width:85px;max-width:170px;height:24px;border:0;margin-right:1px}"
    "QTabBar::tab:selected{background:#1e1e1e;color:#fff}"
    "QTabBar::close-button:hover{background:#444;border-radius:3px}"
    "QTextEdit{background:#1e1e1e;color:#f2f2f2;border:0}"
    "QStatusBar,QLabel{background:#1e1e1e;color:#ccc}"
)


class SpellHighlighter(QSyntaxHighlighter):
    """Underlines misspelled English words in red."""

    def __init__(self, doc):
        super().__init__(doc)
        self.checker = SpellChecker() if SpellChecker else None
        self.fmt = QTextCharFormat()
        self.fmt.setUnderlineColor(QColor("red"))
        self.fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)

    def highlightBlock(self, text):
        if not self.checker:
            return
        matches = list(WORD_RE.finditer(text))
        unknown = self.checker.unknown(m.group().lower() for m in matches)
        for m in matches:
            if m.group().lower() in unknown:
                self.setFormat(m.start(), m.end() - m.start(), self.fmt)


class SmartEditor(QTextEdit):
    """Auto-aligns Arabic lines RTL and English lines LTR."""

    def __init__(self, path=None):
        super().__init__()
        self._busy = False
        self.file_path = path
        self.is_dirty = False
        self._loading = False
        self.setAcceptRichText(False)
        self.setFont(QFont("Segoe UI", 12))
        self.spell = SpellHighlighter(self.document())
        self.document().contentsChange.connect(self._on_change)

    def _fix_block(self, block):
        text = block.text()
        ar, en = AR_RE.search(text), EN_RE.search(text)
        if ar and (not en or ar.start() < en.start()):
            d = Qt.LayoutDirection.RightToLeft
            a = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
        elif en:
            d = Qt.LayoutDirection.LeftToRight
            a = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute
        else:
            return
        fmt = block.blockFormat()
        if fmt.layoutDirection() != d or fmt.alignment() != a:
            fmt.setLayoutDirection(d)
            fmt.setAlignment(a)
            QTextCursor(block).setBlockFormat(fmt)

    def _on_change(self, pos, _rem, add):
        if self._busy:
            return
        self._busy = True
        try:
            doc = self.document()
            b = doc.findBlock(pos)
            end = doc.findBlock(min(pos + add, max(0, doc.characterCount() - 1)))
            while b.isValid():
                self._fix_block(b)
                if b == end:
                    break
                b = b.next()
        finally:
            self._busy = False

    def fix_all(self):
        self._busy = True
        try:
            b = self.document().begin()
            while b.isValid():
                self._fix_block(b)
                b = b.next()
        finally:
            self._busy = False


class Notepad(QMainWindow):
    autosave_done = pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._snap = (None, "", False, False)
        if os.path.exists(ICON_PATH):
            self.setWindowIcon(QIcon(ICON_PATH))

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda _: self._refresh())
        self.setCentralWidget(self.tabs)
        self.resize(860, 580)

        self.stats = QLabel()
        self.statusBar().addPermanentWidget(self.stats)
        self.autosave_done.connect(self._on_autosaved)

        self._build_menus()
        self.setStyleSheet(DARK)
        self.new_file()

        if not self.editor.spell.checker:
            self.statusBar().showMessage("Install 'pyspellchecker' for red spell-check underlines", 6000)

        # Background thread for auto-save every 10s
        self._stop = threading.Event()
        self._auto_on = True
        threading.Thread(target=self._autosave_loop, daemon=True).start()

    @property
    def editor(self):
        return self.tabs.currentWidget()

    def _build_menus(self):
        def add(menu, label, slot, key=None):
            a = QAction(label, self)
            if key:
                a.setShortcut(key)
            a.triggered.connect(slot)
            menu.addAction(a)

        fm = self.menuBar().addMenu("File")
        add(fm, "New", self.new_file, "Ctrl+N")
        add(fm, "Open...", self.open_file, "Ctrl+O")
        add(fm, "Save", self.save_file, "Ctrl+S")
        add(fm, "Save As...", self.save_as, "Ctrl+Shift+S")
        add(fm, "Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        fm.addSeparator()
        add(fm, "Delete File...", self.delete_file)
        add(fm, "Rename File...", self.rename_file)
        add(fm, "Copy File...", lambda: self.copy_move(False))
        add(fm, "Move File...", lambda: self.copy_move(True))
        add(fm, "File Info", self.file_info, "Ctrl+I")
        fm.addSeparator()
        add(fm, "Exit", self.close, "Ctrl+Q")

        em = self.menuBar().addMenu("Edit")
        add(em, "Undo", lambda: self.editor.undo(), "Ctrl+Z")
        add(em, "Redo", lambda: self.editor.redo(), "Ctrl+Y")
        em.addSeparator()
        add(em, "Cut", lambda: self.editor.cut(), "Ctrl+X")
        add(em, "Copy", lambda: self.editor.copy(), "Ctrl+C")
        add(em, "Paste", lambda: self.editor.paste(), "Ctrl+V")
        add(em, "Delete", lambda: self.editor.textCursor().removeSelectedText())
        add(em, "Select All", lambda: self.editor.selectAll(), "Ctrl+A")
        em.addSeparator()
        add(em, "Find...", self.find_text, "Ctrl+F")
        add(em, "Replace...", self.replace_text, "Ctrl+H")

        om = self.menuBar().addMenu("Options")
        auto = QAction("Auto-Save (10s)", self, checkable=True, checked=True)
        auto.toggled.connect(lambda v: setattr(self, "_auto_on", v))
        om.addAction(auto)
        dark = QAction("Dark Mode", self, checkable=True, checked=True)
        dark.toggled.connect(lambda v: self.setStyleSheet(DARK if v else LIGHT))
        om.addAction(dark)

    def _add_tab(self, text="", path=None):
        ed = SmartEditor(path)
        ed._loading = True
        ed.setPlainText(text)
        ed.fix_all()
        ed.setReadOnly(bool(path) and not fo.is_writable(path))
        ed._loading = False
        ed.textChanged.connect(lambda e=ed: self._on_edit(e))
        idx = self.tabs.addTab(ed, self._tab_title(ed))
        self.tabs.setCurrentIndex(idx)
        self._refresh()
        return ed

    def _tab_title(self, ed):
        name = os.path.basename(ed.file_path) if ed.file_path else "Untitled"
        ro = " [RO]" if ed.isReadOnly() else ""
        return f"{'*' if ed.is_dirty else ''}{name}{ro}"

    def _find_tab(self, path):
        target = os.path.abspath(path)
        for i in range(self.tabs.count()):
            ed = self.tabs.widget(i)
            if ed.file_path and os.path.abspath(ed.file_path) == target:
                return i
        return -1

    def _on_edit(self, ed):
        if not ed._loading:
            ed.is_dirty = True
            self._update_tab(ed)
            if ed is self.editor:
                self._refresh()

    def _update_tab(self, ed):
        idx = self.tabs.indexOf(ed)
        if idx >= 0:
            self.tabs.setTabText(idx, self._tab_title(ed))
            self.tabs.setTabToolTip(idx, ed.file_path or "Untitled")

    def _sync_snap(self):
        ed = self.editor
        with self._lock:
            self._snap = (ed.file_path, ed.toPlainText(), ed.is_dirty, ed.isReadOnly()) if ed else (None, "", False, False)

    def _refresh(self):
        ed = self.editor
        if not ed:
            return
        self._update_tab(ed)
        self.setWindowTitle(f"{self._tab_title(ed)} - SulamiDev-Notes")
        t = ed.toPlainText()
        self.stats.setText(f"Lines: {t.count(chr(10)) + 1 if t else 0} | Words: {len(t.split())} | Chars: {len(t)}")
        self._sync_snap()

    def _confirm_tab(self, ed):
        if not ed.is_dirty:
            return True
        self.tabs.setCurrentWidget(ed)
        name = os.path.basename(ed.file_path) if ed.file_path else "Untitled"
        r = QMessageBox.warning(
            self, "Unsaved Changes",
            f"'{name}' has unsaved changes. Save before closing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if r == QMessageBox.StandardButton.Save:
            return self.save_file(ed)
        return r == QMessageBox.StandardButton.Discard

    def _autosave_loop(self):
        while not self._stop.wait(10):
            if not self._auto_on:
                continue
            with self._lock:
                p, txt, dirty, ro = self._snap
            if p and dirty and not ro:
                try:
                    fo.write_text(p, txt)
                    self.autosave_done.emit(p, txt)
                except OSError:
                    pass

    def _on_autosaved(self, p, txt):
        idx = self._find_tab(p)
        if idx >= 0:
            ed = self.tabs.widget(idx)
            if ed.toPlainText() == txt:
                ed.is_dirty = False
                self._update_tab(ed)
                if ed is self.editor:
                    self._refresh()
                self.statusBar().showMessage("Auto-saved", 2000)

    def new_file(self):
        self._add_tab("", None)

    def open_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open File", "", FILTER)
        if not p:
            return
        idx = self._find_tab(p)
        if idx >= 0:
            self.tabs.setCurrentIndex(idx)
            return
        try:
            text = fo.read_text(p)
        except OSError as e:
            QMessageBox.critical(self, "Error", str(e))
            return
        ed = self.editor
        if self.tabs.count() == 1 and ed and not ed.file_path and not ed.is_dirty and not ed.toPlainText():
            ed._loading = True
            ed.setPlainText(text)
            ed.fix_all()
            ed.file_path, ed.is_dirty = p, False
            ed.setReadOnly(not fo.is_writable(p))
            ed._loading = False
            self._refresh()
        else:
            self._add_tab(text, p)

    def _write_tab(self, ed, target):
        try:
            fo.write_text(target, ed.toPlainText())
        except OSError as e:
            QMessageBox.critical(self, "Save Error", str(e))
            return False
        ed.file_path = target
        ed.is_dirty = False
        ed.setReadOnly(False)
        self._update_tab(ed)
        if ed is self.editor:
            self._refresh()
        self.statusBar().showMessage(f"Saved: {os.path.basename(target)}", 2500)
        return True

    def save_file(self, ed=None):
        ed = ed or self.editor
        if not ed.file_path:
            return self.save_as(ed)
        return self._write_tab(ed, ed.file_path)

    def save_as(self, ed=None):
        ed = ed or self.editor
        p, _ = QFileDialog.getSaveFileName(self, "Save As", "", FILTER)
        if not p:
            return False
        return self._write_tab(ed, fo.ensure_txt(p))

    def close_tab(self, idx):
        if idx < 0:
            return
        ed = self.tabs.widget(idx)
        if not self._confirm_tab(ed):
            return
        self.tabs.removeTab(idx)
        ed.deleteLater()
        if self.tabs.count() == 0:
            self.new_file()

    def delete_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Delete File", "", FILTER)
        if not p:
            return
        if QMessageBox.question(self, "Confirm Delete", f"Delete this file?\n{p}") != QMessageBox.StandardButton.Yes:
            return
        try:
            os.remove(p)
        except OSError as e:
            QMessageBox.critical(self, "Delete Error", str(e))
            return
        idx = self._find_tab(p)
        if idx >= 0:
            ed = self.tabs.widget(idx)
            self.tabs.removeTab(idx)
            ed.deleteLater()
            if self.tabs.count() == 0:
                self.new_file()
        self.statusBar().showMessage("Deleted", 2500)

    def rename_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Rename File", "", FILTER)
        if not p:
            return
        name, ok = QInputDialog.getText(self, "Rename File", "New name:", text=os.path.basename(p))
        if not ok:
            return
        try:
            new_p = fo.rename_file(p, name)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Rename Error", str(e))
            return
        idx = self._find_tab(p)
        if idx >= 0:
            ed = self.tabs.widget(idx)
            ed.file_path = new_p
            self._update_tab(ed)
            if ed is self.editor:
                self._refresh()
        self.statusBar().showMessage(f"Renamed to {os.path.basename(new_p)}", 2500)

    def copy_move(self, move):
        src, _ = QFileDialog.getOpenFileName(self, "Move File" if move else "Copy File", "", FILTER)
        if not src:
            return
        dest = QFileDialog.getExistingDirectory(self, "Destination Folder")
        if not dest:
            return
        try:
            out = fo.copy_or_move(src, dest, move)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Error", str(e))
            return
        if move:
            idx = self._find_tab(src)
            if idx >= 0:
                ed = self.tabs.widget(idx)
                ed.file_path = out
                self._update_tab(ed)
                if ed is self.editor:
                    self._refresh()
        self.statusBar().showMessage(f"{'Moved' if move else 'Copied'}: {out}", 3000)

    def file_info(self):
        p = self.editor.file_path or QFileDialog.getOpenFileName(self, "Select File", "", FILTER)[0]
        if not p:
            return
        try:
            QMessageBox.information(self, "File Info", fo.get_info(p))
        except OSError as e:
            QMessageBox.critical(self, "Error", str(e))

    def find_text(self):
        q, ok = QInputDialog.getText(self, "Find", "Find:")
        if not ok or not q:
            return
        if not self.editor.find(q):
            c = self.editor.textCursor()
            c.movePosition(c.MoveOperation.Start)
            self.editor.setTextCursor(c)
            if not self.editor.find(q):
                QMessageBox.information(self, "Find", f"'{q}' not found.")

    def replace_text(self):
        old, ok1 = QInputDialog.getText(self, "Replace", "Find:")
        if not ok1 or not old:
            return
        new, ok2 = QInputDialog.getText(self, "Replace", "Replace with:")
        if not ok2:
            return
        text = self.editor.toPlainText()
        count = text.count(old)
        if count == 0:
            QMessageBox.information(self, "Replace", f"'{old}' not found.")
            return
        self.editor.setPlainText(text.replace(old, new))
        self.editor.fix_all()
        self.statusBar().showMessage(f"Replaced {count} occurrence(s)", 3000)

    def closeEvent(self, e):
        for i in range(self.tabs.count()):
            if not self._confirm_tab(self.tabs.widget(i)):
                e.ignore()
                return
        self._stop.set()
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if os.path.exists(ICON_PATH):
        app.setWindowIcon(QIcon(ICON_PATH))
    win = Notepad()
    win.show()
    sys.exit(app.exec())
