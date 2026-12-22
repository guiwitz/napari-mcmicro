"""Workflow tab: pick MCMICRO steps and their main options."""

from __future__ import annotations

from pathlib import Path

from qtpy.QtCore import Signal
from qtpy.QtGui import QFont
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ._params import (
    BACKGROUND_METHODS,
    DOWNSTREAM_METHODS,
    OPTION_MODULES,
    QC_FILES_MODES,
    SEGMENTATION_METHODS,
    STAGING_METHODS,
    STEPS,
    WorkflowSettings,
    check,
    dump_yaml,
    from_params,
    load_yaml,
    to_params,
)
from ._qt_utils import PathSelector

YAML_FILTER = 'YAML files (*.yml *.yaml);;All files (*)'


class WorkflowWidget(QWidget):
    """Tickable MCMICRO steps with their main options.

    The state round-trips with ``params.yml`` files: settings that have no
    control here (e.g. the ``modules`` section) are kept from the imported
    file and written back unchanged.
    """

    #: Emitted whenever the resulting parameters change
    changed = Signal()
    #: Emitted with the path of an imported parameter file ('' on reset)
    imported = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._updating = False
        self._extra: dict = {}
        self._unknown: dict[str, list[str]] = {}
        self._order: dict[str, list[str]] = {}
        self.source: str = 'demo defaults'

        self.import_button = QPushButton('Import YAML…')
        self.import_button.clicked.connect(self._browse_import)
        self.export_button = QPushButton('Export YAML…')
        self.export_button.clicked.connect(self._browse_export)
        self.reset_button = QPushButton('Reset to demo')
        self.reset_button.setToolTip(
            'MCMICRO defaults as used for the exemplar-001 demo: '
            'registration → segmentation (UnMicst) → quantification.'
        )
        self.reset_button.clicked.connect(self.reset)
        buttons = QHBoxLayout()
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.export_button)
        buttons.addWidget(self.reset_button)
        self.source_label = QLabel()
        self.source_label.setWordWrap(True)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.addWidget(self._build_general())
        self.step_boxes: dict[str, QGroupBox] = {}
        self.option_edits: dict[str, QLineEdit] = {}
        builders = {
            'staging': self._build_staging,
            'illumination': lambda form: None,
            'registration': self._build_registration,
            'background': self._build_background,
            'dearray': self._build_dearray,
            'segmentation': self._build_segmentation,
            'quantification': self._build_quantification,
            'downstream': self._build_downstream,
        }
        for step in STEPS:
            box = QGroupBox(step.title)
            box.setCheckable(True)
            box.toggled.connect(self._on_changed)
            form = QFormLayout(box)
            description = QLabel(step.description)
            description.setWordWrap(True)
            form.addRow(description)
            builders[step.key](form)
            self.step_boxes[step.key] = box
            body_layout.addWidget(box)
        body_layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)

        self.errors_label = QLabel()
        self.errors_label.setWordWrap(True)
        self.errors_label.setStyleSheet('color: #e05d5d')
        self.yaml_preview = QPlainTextEdit()
        self.yaml_preview.setReadOnly(True)
        self.yaml_preview.setFont(QFont('Monospace'))
        self.yaml_preview.setMaximumHeight(160)

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.source_label)
        layout.addWidget(scroll, stretch=1)
        layout.addWidget(self.errors_label)
        layout.addWidget(QLabel('Generated params.yml:'))
        layout.addWidget(self.yaml_preview)

        self.set_settings(WorkflowSettings())

    # ------------------------------------------------------------ builders
    def _option_edit(self, form: QFormLayout, module: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setPlaceholderText(f'command-line options for {module}')
        edit.textChanged.connect(self._on_changed)
        self.option_edits[module] = edit
        form.addRow(f'{module} options:', edit)
        return edit

    def _checkbox(self, text: str, tooltip: str = '') -> QCheckBox:
        checkbox = QCheckBox(text)
        checkbox.setToolTip(tooltip)
        checkbox.toggled.connect(self._on_changed)
        return checkbox

    def _combo(self, items) -> QComboBox:
        combo = QComboBox()
        combo.addItems(items)
        combo.currentTextChanged.connect(self._on_changed)
        return combo

    def _build_general(self) -> QGroupBox:
        box = QGroupBox('General')
        form = QFormLayout(box)
        self.tma = self._checkbox(
            'Input is a TMA (tissue microarray)',
            'Sets workflow: tma. When starting after dearray, the cores in '
            'dearray/ are used.',
        )
        self.tma.toggled.connect(self._on_tma_toggled)
        self.precomputed_background = self._checkbox(
            'Use precomputed background/ images',
            'When starting after background subtraction, use the '
            'background-subtracted images in background/ instead of '
            'registration/.',
        )
        self.viz = self._checkbox(
            'Visualization (Auto-Minerva story)', 'Sets workflow: viz.'
        )
        self.qc_files = self._combo(QC_FILES_MODES)
        self.qc_files.setToolTip(
            'How QC files are published from the Nextflow work folders.'
        )
        form.addRow(self.tma)
        form.addRow(self.precomputed_background)
        form.addRow(self.viz)
        form.addRow('QC files:', self.qc_files)
        return box

    def _build_staging(self, form: QFormLayout):
        self.staging_method = self._combo(STAGING_METHODS)
        form.addRow('Method:', self.staging_method)
        for module in STAGING_METHODS:
            self._option_edit(form, module)

    def _build_registration(self, form: QFormLayout):
        self._option_edit(form, 'ashlar').setToolTip(
            'e.g. -m 30 (maximum shift), -c 0 (alignment channel), --flip-y'
        )

    def _build_background(self, form: QFormLayout):
        self.background_method = self._combo(BACKGROUND_METHODS)
        self.background_method.currentTextChanged.connect(
            self._update_visibility
        )
        form.addRow('Method:', self.background_method)
        self._background_rows = {
            module: self._option_edit(form, module)
            for module in BACKGROUND_METHODS
        }
        self._background_form = form

    def _build_dearray(self, form: QFormLayout):
        self._option_edit(form, 'coreograph')

    def _build_segmentation(self, form: QFormLayout):
        self.segmentation_methods = self._method_checkboxes(
            form, SEGMENTATION_METHODS
        )
        self.segmentation_channel = QLineEdit()
        self.segmentation_channel.setToolTip(
            'One or more 1-based channel indices separated by spaces, '
            'e.g. "1" or "1 5".'
        )
        self.segmentation_channel.textChanged.connect(self._on_changed)
        form.addRow('Channel(s):', self.segmentation_channel)
        self.segmentation_recyze = self._checkbox(
            'Reduce image to the segmentation channels (recyze)'
        )
        self.segmentation_max_projection = self._checkbox(
            'Max-project the segmentation channels'
        )
        form.addRow(self.segmentation_recyze)
        form.addRow(self.segmentation_max_projection)
        self.ilastik_model = PathSelector(
            'Select an ilastik model',
            select_dir=False,
            file_filter='ilastik project (*.ilp);;All files (*)',
        )
        self.ilastik_model.line_edit.setPlaceholderText(
            'Optional custom .ilp model'
        )
        self.ilastik_model.textChanged.connect(self._on_changed)
        form.addRow('ilastik model:', self.ilastik_model)
        self._segmentation_form = form
        for module in SEGMENTATION_METHODS:
            self._option_edit(form, module)
        self._option_edit(form, 's3seg').setToolTip(
            'Watershed options, e.g. --maxima-footprint-size 5'
        )

    def _build_quantification(self, form: QFormLayout):
        self._option_edit(form, 'mcquant')

    def _build_downstream(self, form: QFormLayout):
        self.downstream_methods = self._method_checkboxes(
            form, DOWNSTREAM_METHODS
        )
        self.naivestates_model = PathSelector(
            'Select a naivestates marker-to-cell-type mapping',
            select_dir=False,
            file_filter='CSV files (*.csv);;All files (*)',
        )
        self.naivestates_model.line_edit.setPlaceholderText(
            'Optional marker → cell type .csv'
        )
        self.naivestates_model.textChanged.connect(self._on_changed)
        form.addRow('naivestates model:', self.naivestates_model)
        self._downstream_form = form
        for module in DOWNSTREAM_METHODS:
            self._option_edit(form, module)

    def _method_checkboxes(self, form: QFormLayout, methods):
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        boxes = {}
        for i, method in enumerate(methods):
            boxes[method] = self._checkbox(method)
            boxes[method].toggled.connect(self._update_visibility)
            grid.addWidget(boxes[method], i // 3, i % 3)
        form.addRow('Methods:', container)
        return boxes

    # --------------------------------------------------------------- state
    def settings(self) -> WorkflowSettings:
        return WorkflowSettings(
            steps={k: box.isChecked() for k, box in self.step_boxes.items()},
            tma=self.tma.isChecked(),
            staging_method=self.staging_method.currentText(),
            background_method=self.background_method.currentText(),
            segmentation=self._selected('segmentation'),
            segmentation_channel=self.segmentation_channel.text(),
            segmentation_recyze=self.segmentation_recyze.isChecked(),
            segmentation_max_projection=(
                self.segmentation_max_projection.isChecked()
            ),
            ilastik_model=self.ilastik_model.line_edit.text(),
            downstream=self._selected('downstream'),
            naivestates_model=self.naivestates_model.line_edit.text(),
            viz=self.viz.isChecked(),
            qc_files=self.qc_files.currentText(),
            options={
                m: edit.text() for m, edit in self.option_edits.items()
            },
            precomputed_background=self.precomputed_background.isChecked(),
            extra=self._extra,
        )

    def _selected(self, name: str) -> list[str]:
        """Ticked methods, in imported order, plus unknown imported ones."""
        boxes = {
            'segmentation': self.segmentation_methods,
            'downstream': self.downstream_methods,
        }[name]
        order = self._order.get(name, [])
        ticked = [m for m, box in boxes.items() if box.isChecked()]
        ticked.sort(key=lambda m: order.index(m) if m in order else len(order))
        return ticked + self._unknown.get(name, [])

    def set_settings(self, s: WorkflowSettings) -> None:
        self._updating = True
        try:
            self.tma.setChecked(s.tma)
            for key, box in self.step_boxes.items():
                box.setChecked(bool(s.steps.get(key)))
            _set_combo(self.staging_method, s.staging_method)
            _set_combo(self.background_method, s.background_method)
            _set_combo(self.qc_files, s.qc_files)
            self._unknown, self._order = {}, {}
            for name, boxes, values in (
                ('segmentation', self.segmentation_methods, s.segmentation),
                ('downstream', self.downstream_methods, s.downstream),
            ):
                for method, box in boxes.items():
                    box.setChecked(method in values)
                self._unknown[name] = [v for v in values if v not in boxes]
                self._order[name] = list(values)
            self.segmentation_channel.setText(s.segmentation_channel)
            self.segmentation_recyze.setChecked(s.segmentation_recyze)
            self.segmentation_max_projection.setChecked(
                s.segmentation_max_projection
            )
            self.ilastik_model.set_path(s.ilastik_model or None)
            self.naivestates_model.set_path(s.naivestates_model or None)
            self.viz.setChecked(s.viz)
            self.precomputed_background.setChecked(s.precomputed_background)
            for module in OPTION_MODULES:
                self.option_edits[module].setText(s.options.get(module, ''))
            self._extra = s.extra
        finally:
            self._updating = False
        self._on_tma_toggled(s.tma, auto_tick=False)
        self._on_changed()

    def params(self) -> dict:
        return to_params(self.settings())

    def errors(self) -> list[str]:
        return check(self.settings())

    def reset(self) -> None:
        self.source = 'demo defaults'
        self.set_settings(WorkflowSettings())
        self.imported.emit('')

    def import_file(self, path) -> list[str]:
        """Load a ``params.yml``; returns notes about inexact values.

        Raises ``ValueError``/``OSError``/``yaml.YAMLError`` on invalid files.
        """
        path = Path(path)
        settings, notes = from_params(load_yaml(path))
        self.source = str(path)
        self.set_settings(settings)
        self.imported.emit(str(path))
        return notes

    def export_file(self, path) -> None:
        Path(path).write_text(dump_yaml(self.params()))

    # ------------------------------------------------------------- updates
    def _on_tma_toggled(self, checked: bool, auto_tick: bool = True):
        box = self.step_boxes['dearray']
        box.setEnabled(checked)
        if self._updating:
            return
        if not checked:
            box.setChecked(False)
        elif auto_tick:
            box.setChecked(True)

    def _on_changed(self, *_):
        if self._updating:
            return
        self._update_visibility()
        settings = self.settings()
        errors = check(settings)
        self.errors_label.setText('\n'.join(errors))
        self.errors_label.setVisible(bool(errors))
        self.yaml_preview.setPlainText(dump_yaml(to_params(settings)))
        self.source_label.setText(f'Loaded from: {self.source}')
        self.changed.emit()

    def _update_visibility(self, *_):
        """Only show options for the selected methods."""
        method = self.background_method.currentText()
        for module, edit in self._background_rows.items():
            _set_row_visible(self._background_form, edit, module == method)
        for form, boxes in (
            (self._segmentation_form, self.segmentation_methods),
            (self._downstream_form, self.downstream_methods),
        ):
            for module, box in boxes.items():
                _set_row_visible(
                    form, self.option_edits[module], box.isChecked()
                )
        _set_row_visible(
            self._segmentation_form,
            self.ilastik_model,
            self.segmentation_methods['ilastik'].isChecked(),
        )
        _set_row_visible(
            self._downstream_form,
            self.naivestates_model,
            self.downstream_methods['naivestates'].isChecked(),
        )

    def _browse_import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, 'Import MCMICRO parameters', str(Path.home()), YAML_FILTER
        )
        if path:
            self.try_import(path)

    def try_import(self, path) -> bool:
        """Import a file, reporting problems as napari notifications."""
        from napari.utils.notifications import show_error, show_warning

        try:
            notes = self.import_file(path)
        except Exception as e:  # noqa: BLE001 - YAML/IO/validation errors
            show_error(f'Could not import {path}: {e}')
            return False
        for note in notes:
            show_warning(note)
        return True

    def _browse_export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, 'Export MCMICRO parameters', 'params.yml', YAML_FILTER
        )
        if path:
            self.export_file(path)


def _set_row_visible(form: QFormLayout, field: QWidget, visible: bool):
    # QFormLayout.setRowVisible only exists from Qt 6.4
    field.setVisible(visible)
    label = form.labelForField(field)
    if label is not None:
        label.setVisible(visible)


def _set_combo(combo: QComboBox, text: str) -> None:
    if combo.findText(text) < 0:
        combo.addItem(text)
    combo.setCurrentText(text)
