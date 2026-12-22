"""Small Qt helpers shared by the plugin widgets."""

from __future__ import annotations

from pathlib import Path

from qtpy.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QWidget,
)


class PathSelector(QWidget):
    """A line edit with a browse button for picking a file or folder."""

    def __init__(
        self,
        caption: str,
        select_dir: bool = True,
        file_filter: str = '',
        parent=None,
    ):
        super().__init__(parent)
        self._caption = caption
        self._select_dir = select_dir
        self._filter = file_filter
        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText(
            'Select a folder…' if select_dir else 'Select a file…'
        )
        self.button = QPushButton('Browse…')
        self.button.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_edit)
        layout.addWidget(self.button)

    @property
    def textChanged(self):
        return self.line_edit.textChanged

    def path(self) -> Path | None:
        text = self.line_edit.text().strip()
        return Path(text).expanduser() if text else None

    def set_path(self, path) -> None:
        self.line_edit.setText('' if path is None else str(path))

    def _browse(self):
        current = self.line_edit.text().strip() or str(Path.home())
        if self._select_dir:
            path = QFileDialog.getExistingDirectory(
                self, self._caption, current
            )
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, self._caption, current, self._filter
            )
        if path:
            self.set_path(path)
