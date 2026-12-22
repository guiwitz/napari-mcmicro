"""MCMICRO dock widget: configure and run the pipeline, then browse outputs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from qtpy.QtCore import QDir, QProcess, QSortFilterProxyModel, Qt, QTimer, QUrl
from qtpy.QtGui import QDesktopServices, QFont
from qtpy.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileSystemModel,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ._color_panel import FeatureColorPanel
from ._coloring import numeric_features
from ._loaders import file_kind, load_path, quantification_candidates
from ._params import input_warnings
from ._qt_utils import PathSelector
from ._runner import (
    MCMICRO_PIPELINE,
    STAGING_MODES,
    McmicroConfig,
    build_command,
    format_command,
    stage_project,
    validate,
    write_params,
)
from ._workflow import YAML_FILTER, WorkflowWidget

if TYPE_CHECKING:
    import napari

ANSI_ESCAPE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
MAX_TEXT_BYTES = 2_000_000


class TextViewer(QDialog):
    """Read-only viewer for logs, scripts and parameter files."""

    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(str(path))
        self.resize(800, 600)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        text.setFont(QFont('Monospace'))
        with open(path, errors='replace') as f:
            content = f.read(MAX_TEXT_BYTES)
        if path.stat().st_size > MAX_TEXT_BYTES:
            content += '\n\n[… file truncated …]'
        text.setPlainText(content)
        layout = QVBoxLayout(self)
        layout.addWidget(text)


class _HideWorkDirProxy(QSortFilterProxyModel):
    """Hide Nextflow's bookkeeping folders from the output browser."""

    default_hidden = ('work', '.nextflow')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hidden = self.default_hidden

    def set_hidden(self, names: tuple[str, ...]) -> None:
        self.hidden = names
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        index = model.index(row, 0, parent)
        return not (model.isDir(index) and model.fileName(index) in self.hidden)


class OutputBrowser(QWidget):
    """File browser that loads MCMICRO outputs into the viewer."""

    def __init__(self, viewer: napari.viewer.Viewer, parent=None):
        super().__init__(parent)
        self.viewer = viewer

        self.root = PathSelector('Select an MCMICRO project folder')
        self.root.textChanged.connect(self._set_root)
        self.hide_work = QCheckBox('Hide Nextflow work folders')
        self.hide_work.setChecked(True)
        self.hide_work.toggled.connect(self._toggle_work_filter)

        self.model = QFileSystemModel(self)
        self.model.setFilter(
            QDir.Filter.AllDirs
            | QDir.Filter.Files
            | QDir.Filter.NoDotAndDotDot
            | QDir.Filter.Hidden
        )
        self.proxy = _HideWorkDirProxy(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setDynamicSortFilter(True)

        self.tree = QTreeView()
        self.tree.setModel(self.proxy)
        self.tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.setColumnWidth(0, 260)
        self.tree.hideColumn(2)  # file type
        self.tree.doubleClicked.connect(self._on_double_click)

        self.load_button = QPushButton('Load selected')
        self.load_button.clicked.connect(self.load_selected)
        self.reveal_button = QPushButton('Open folder')
        self.reveal_button.setToolTip('Open the folder in the file manager')
        self.reveal_button.clicked.connect(self._reveal)

        buttons = QHBoxLayout()
        buttons.addWidget(self.load_button)
        buttons.addWidget(self.reveal_button)

        hint = QLabel(
            'Double-click a file to load it. Images (.ome.tif) open as image '
            'layers named after markers.csv; segmentation masks as labels, '
            'with their quantification table attached; quantification tables '
            'as points at cell centroids. Hover a cell or point to see its '
            'values; text files open in a viewer.'
        )
        hint.setWordWrap(True)
        self.colors = FeatureColorPanel(viewer)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Project folder:'))
        layout.addWidget(self.root)
        layout.addWidget(self.hide_work)
        layout.addWidget(self.tree, stretch=1)
        layout.addLayout(buttons)
        layout.addWidget(hint)
        layout.addWidget(self.colors)

    def set_root(self, path) -> None:
        self.root.set_path(path)

    def _toggle_work_filter(self, hide: bool):
        self.proxy.set_hidden(self.proxy.default_hidden if hide else ())

    def _set_root(self, text: str):
        path = Path(text).expanduser()
        if not text or not path.is_dir():
            return
        source_root = self.model.setRootPath(str(path))
        self.tree.setRootIndex(self.proxy.mapFromSource(source_root))

    def _path_for(self, proxy_index) -> Path:
        return Path(self.model.filePath(self.proxy.mapToSource(proxy_index)))

    def selected_paths(self) -> list[Path]:
        rows = self.tree.selectionModel().selectedRows(0)
        return [self._path_for(index) for index in rows]

    def _on_double_click(self, index):
        path = self._path_for(index)
        if path.is_file():
            self.load(path)

    def load_selected(self):
        paths = [p for p in self.selected_paths() if p.is_file()]
        if not paths:
            _notify('Select one or more files to load.', error=False)
        for path in paths:
            self.load(path)

    def load(self, path: Path):
        path = Path(path)
        kind = file_kind(path)
        try:
            if kind == 'text':
                TextViewer(path, self).show()
                return
            if kind == 'html':
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
                return
            result = load_path(self.viewer, path, root=self.root.path())
            if result is None and kind == 'table':
                # Table without centroids (e.g. markers.csv): show as text
                TextViewer(path, self).show()
            elif kind in ('labels', 'table') and numeric_features(result):
                if 'quantification' in result.metadata:
                    table = Path(result.metadata['quantification']).name
                    _notify(
                        f'Attached {table} to {result.name}: hover a cell to '
                        'see its values.',
                        error=False,
                    )
                self.colors.select_layer(result)
            elif kind == 'labels' and quantification_candidates(path):
                tried = ', '.join(
                    p.name for p in quantification_candidates(path)
                )
                _notify(
                    f'No quantification table found for {path.name} in '
                    f'quantification/ (looked for {tried}).',
                    error=False,
                )
        except Exception as e:  # noqa: BLE001 - report any reader failure
            _notify(f'Could not load {path.name}: {e}')

    def _reveal(self):
        paths = self.selected_paths()
        path = paths[0] if paths else self.root.path()
        if path is None:
            return
        folder = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class McmicroWidget(QWidget):
    """Configure and launch MCMICRO, then browse its outputs."""

    def __init__(self, viewer: napari.viewer.Viewer, parent=None):
        super().__init__(parent)
        self.viewer = viewer
        self.process: QProcess | None = None
        self._worker = None
        self._aborted = False
        self._config: McmicroConfig | None = None

        self.tabs = QTabWidget()
        self.workflow = WorkflowWidget()
        self.tabs.addTab(self._build_run_tab(), 'Run')
        self.tabs.addTab(self.workflow, 'Workflow')
        self.browser = OutputBrowser(viewer)
        self.tabs.addTab(self.browser, 'Outputs')
        self.workflow.changed.connect(self._update_preview)
        self.workflow.imported.connect(self._on_workflow_imported)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        self._update_preview()

    # ----------------------------------------------------------------- UI
    def _build_run_tab(self) -> QWidget:
        tab = QWidget()

        self.input_dir = PathSelector('Select the MCMICRO project folder')
        self.input_dir.setToolTip(
            'Project folder containing markers.csv and raw/ (or '
            'registration/ when starting at segmentation).'
        )
        self.params_file = PathSelector(
            'Select a parameter file',
            select_dir=False,
            file_filter=YAML_FILTER,
        )
        self.params_file.line_edit.setPlaceholderText(
            'Optional: params.yml to load into the Workflow tab'
        )
        self.params_file.setToolTip(
            'The file is imported into the Workflow tab, which generates the '
            'parameters actually passed to MCMICRO (demo defaults otherwise).'
        )
        self.output_dir = PathSelector('Select the output folder')
        self.output_dir.setToolTip(
            'Results are written to <output>/<input folder name>/. Choose '
            'the input folder itself to write results in place.'
        )

        paths = QFormLayout()
        paths.addRow('Input folder:', self.input_dir)
        paths.addRow('Parameters:', self.params_file)
        paths.addRow('Output folder:', self.output_dir)

        # Advanced Nextflow options
        self.advanced = QGroupBox('Advanced options')
        self.advanced.setCheckable(True)
        self.advanced.setChecked(False)
        self._advanced_body = QWidget()
        self.nextflow = QLineEdit('nextflow')
        self.pipeline = QLineEdit(MCMICRO_PIPELINE)
        self.revision = QLineEdit()
        self.revision.setPlaceholderText('latest (e.g. a release tag)')
        self.profile = QComboBox()
        self.profile.setEditable(True)
        self.profile.addItems(['', 'docker', 'singularity'])
        self.profile.setToolTip(
            'Nextflow profile; leave empty to use MCMICRO default (Docker).'
        )
        self.gpu = QCheckBox('GPU')
        self.gpu.setToolTip(
            'Add the MCMICRO "GPU" profile (e.g. -profile singularity,GPU) '
            'to expose GPUs to the containers (Docker --gpus all, '
            'Singularity --nv).'
        )
        profile_row = QHBoxLayout()
        profile_row.addWidget(self.profile, stretch=1)
        profile_row.addWidget(self.gpu)
        self.staging = QComboBox()
        self.staging.addItems(STAGING_MODES)
        self.staging.setToolTip(
            'How input files are mirrored into the output folder:\n'
            'link: hard links (no extra space, falls back to copy)\n'
            'copy: full copies\n'
            'symlink: symbolic links (may be invisible in containers)'
        )
        self.resume = QCheckBox('Resume previous run (-resume)')
        self.extra_args = QLineEdit()
        self.extra_args.setPlaceholderText("e.g. --start-at segmentation")

        adv = QFormLayout(self._advanced_body)
        adv.setContentsMargins(0, 0, 0, 0)
        adv.addRow('Nextflow:', self.nextflow)
        adv.addRow('Pipeline:', self.pipeline)
        adv.addRow('Revision:', self.revision)
        adv.addRow('Profile:', profile_row)
        adv.addRow('Input staging:', self.staging)
        adv.addRow('Extra arguments:', self.extra_args)
        adv.addRow(self.resume)
        QVBoxLayout(self.advanced).addWidget(self._advanced_body)
        self._advanced_body.setVisible(False)
        self.advanced.toggled.connect(self._advanced_body.setVisible)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(80)

        self.run_button = QPushButton('Run MCMICRO')
        self.run_button.clicked.connect(self.run)
        self.stop_button = QPushButton('Stop')
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        buttons = QHBoxLayout()
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.stop_button)

        self.status = QLabel('Idle')
        self.status.setWordWrap(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(20000)
        self.log.setFont(QFont('Monospace'))

        layout = QVBoxLayout(tab)
        layout.addLayout(paths)
        layout.addWidget(self.advanced)
        layout.addWidget(QLabel('Command:'))
        layout.addWidget(self.preview)
        layout.addLayout(buttons)
        layout.addWidget(self.status)
        layout.addWidget(self.log, stretch=1)

        self.input_dir.textChanged.connect(self._on_input_changed)
        self.params_file.textChanged.connect(self._on_params_file_changed)
        for edit in (
            self.output_dir.line_edit,
            self.nextflow,
            self.pipeline,
            self.revision,
            self.extra_args,
        ):
            edit.textChanged.connect(self._update_preview)
        self.profile.currentTextChanged.connect(self._update_preview)
        self.gpu.toggled.connect(self._update_preview)
        self.resume.toggled.connect(self._update_preview)
        return tab

    def _on_input_changed(self, text: str):
        path = Path(text).expanduser()
        default_params = path / 'params.yml'
        if not self.params_file.line_edit.text() and default_params.is_file():
            self.params_file.set_path(default_params)
        self._update_preview()

    def _on_params_file_changed(self, text: str):
        path = Path(text).expanduser()
        if (
            path.suffix.lower() in ('.yml', '.yaml')
            and path.is_file()
            and str(path) != self.workflow.source
        ):
            self.workflow.try_import(path)

    def _on_workflow_imported(self, path: str):
        # Reflect imports made from the Workflow tab in the Run tab
        self.params_file.line_edit.blockSignals(True)
        self.params_file.set_path(path or None)
        self.params_file.line_edit.blockSignals(False)

    # -------------------------------------------------------------- logic
    def config(self) -> McmicroConfig:
        return McmicroConfig(
            input_dir=self.input_dir.path() or Path(),
            output_dir=self.output_dir.path() or Path(),
            params=self.workflow.params(),
            nextflow=self.nextflow.text().strip() or 'nextflow',
            pipeline=self.pipeline.text().strip() or MCMICRO_PIPELINE,
            revision=self.revision.text(),
            profile=self.profile.currentText(),
            gpu=self.gpu.isChecked(),
            resume=self.resume.isChecked(),
            extra_args=self.extra_args.text(),
            staging_mode=self.staging.currentText(),
        )

    def _update_preview(self, *_):
        if self.input_dir.path() is None or self.output_dir.path() is None:
            self.preview.setPlainText(
                'Select an input and an output folder to build the command.'
            )
            return
        try:
            self.preview.setPlainText(format_command(build_command(self.config())))
        except ValueError as e:  # unbalanced quotes in extra arguments
            self.preview.setPlainText(f'Invalid arguments: {e}')

    def is_running(self) -> bool:
        return self._worker is not None or (
            self.process is not None
            and self.process.state() != QProcess.ProcessState.NotRunning
        )

    def run(self):
        if self.is_running():
            return
        config = self.config()
        errors, warnings = validate(config)
        errors += self.workflow.errors()
        if config.input_dir.is_dir():
            warnings += input_warnings(
                self.workflow.settings(), config.input_dir
            )
        if errors:
            QMessageBox.critical(self, 'Cannot run MCMICRO', '\n'.join(errors))
            return
        if warnings:
            answer = QMessageBox.warning(
                self,
                'MCMICRO',
                '\n'.join(warnings) + '\n\nRun anyway?',
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self._config = config
        self._aborted = False
        self.log.clear()
        try:
            params_path = write_params(config)
        except OSError as e:
            QMessageBox.critical(self, 'Cannot run MCMICRO', str(e))
            return
        self._append_log(f'Parameters written to {params_path}')
        self._set_running(True)
        if config.in_place:
            self._append_log(f'Writing results in place to {config.project_dir}')
            self._start_process(config.project_dir)
            return

        from napari.qt.threading import create_worker

        self._set_status(
            f'Staging input files into {config.project_dir} '
            f'({config.staging_mode})…'
        )
        self._worker = create_worker(stage_project, config)
        self._worker.returned.connect(self._start_process)
        self._worker.errored.connect(self._on_stage_error)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()

    def _clear_worker(self):
        self._worker = None

    def _on_stage_error(self, exc: Exception):
        self._append_log(f'Staging failed: {exc}')
        self._set_status('Staging failed')
        self._set_running(False)

    def _start_process(self, project_dir: Path):
        config = self._config
        if self._aborted:
            self._set_status('Stopped before MCMICRO started')
            self._set_running(False)
            return
        cmd = build_command(config)
        self._append_log('$ ' + format_command(cmd) + '\n')
        self.browser.set_root(project_dir)

        self.process = QProcess(self)
        self.process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        # Nextflow writes .nextflow/ and .nextflow.log in its launch folder
        self.process.setWorkingDirectory(str(config.output_dir))
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_process_error)
        self._set_status('MCMICRO is running…')
        self.process.start(cmd[0], cmd[1:])

    def stop(self):
        if self._worker is not None:
            # Staging cannot be interrupted; MCMICRO won't start after it
            self._aborted = True
            self._set_status('Stopping after staging completes…')
        process = self.process
        if process is None:
            return
        if process.state() != QProcess.ProcessState.NotRunning:
            self._append_log('\nStopping MCMICRO…')
            # SIGTERM lets Nextflow clean up its tasks; kill if it hangs
            process.terminate()
            QTimer.singleShot(30000, lambda: self._kill(process))

    @staticmethod
    def _kill(process: QProcess):
        if process.state() != QProcess.ProcessState.NotRunning:
            process.kill()

    def _read_output(self):
        data = bytes(self.process.readAllStandardOutput()).decode(
            errors='replace'
        )
        self._append_log(ANSI_ESCAPE.sub('', data).rstrip('\n'))

    def _on_finished(self, exit_code: int, exit_status):
        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self._set_status(
                f'MCMICRO finished. Results: {self._config.project_dir}'
            )
            self.tabs.setCurrentWidget(self.browser)
        else:
            self._set_status(
                f'MCMICRO exited with code {exit_code}. See the log and '
                f'{self._config.output_dir / ".nextflow.log"}'
            )
        self._set_running(False)

    def _on_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._append_log(
                f'Failed to start "{self._config.nextflow}": '
                f'{self.process.errorString()}'
            )
            self._set_status('Failed to start Nextflow')
            self._set_running(False)

    def _set_running(self, running: bool):
        self.run_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def _set_status(self, text: str):
        self.status.setText(text)

    def _append_log(self, text: str):
        self.log.appendPlainText(text)


def _notify(message: str, error: bool = True):
    from napari.utils.notifications import show_error, show_info

    (show_error if error else show_info)(message)
