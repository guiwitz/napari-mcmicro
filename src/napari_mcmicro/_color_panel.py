"""Panel to colour points/labels layers by a per-cell feature."""

from __future__ import annotations

from typing import TYPE_CHECKING

from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QPushButton,
)

from ._coloring import (
    CLIP_PERCENTILES,
    COLORMAPS,
    FEATURE_KEY,
    color_by_feature,
    colorable_layers,
    numeric_features,
    reset_colors,
)

if TYPE_CHECKING:
    import napari

NO_FEATURE = '— none —'


class FeatureColorPanel(QGroupBox):
    """Colour quantification points or segmentation masks by a feature."""

    def __init__(self, viewer: napari.viewer.Viewer, parent=None):
        super().__init__('Colour cells by feature', parent)
        self.viewer = viewer
        self._updating = False

        self.layer_combo = QComboBox()
        self.layer_combo.setToolTip(
            'Quantification points layers and segmentation masks with an '
            'attached quantification table.'
        )
        self.feature_combo = QComboBox()
        self.colormap_combo = QComboBox()
        self.colormap_combo.addItems(COLORMAPS)
        lo, hi = CLIP_PERCENTILES
        self.clip = QCheckBox(f'Clip to {lo}–{hi}th percentile')
        self.clip.setChecked(True)
        self.limits_label = QLabel()
        self.reset_button = QPushButton('Reset colours')
        self.reset_button.clicked.connect(self._reset)

        form = QFormLayout(self)
        form.addRow('Layer:', self.layer_combo)
        form.addRow('Feature:', self.feature_combo)
        form.addRow('Colormap:', self.colormap_combo)
        form.addRow(self.clip)
        form.addRow(self.limits_label)
        form.addRow(self.reset_button)

        self.layer_combo.currentTextChanged.connect(self._on_layer_changed)
        self.feature_combo.currentTextChanged.connect(self._apply)
        self.colormap_combo.currentTextChanged.connect(self._apply)
        self.clip.toggled.connect(self._apply)

        layers = viewer.layers.events
        layers.inserted.connect(self._on_inserted)
        layers.removed.connect(self.refresh)
        for layer in viewer.layers:
            self._watch(layer)
        self.refresh()

    # ------------------------------------------------------------- layers
    def _watch(self, layer):
        layer.events.name.connect(self.refresh)
        if hasattr(layer.events, 'features'):
            layer.events.features.connect(self.refresh)

    def _on_inserted(self, event):
        self._watch(event.value)
        self.refresh()

    def refresh(self, *_):
        """Update the list of layers that can be coloured."""
        current = self.layer_combo.currentText()
        names = [layer.name for layer in colorable_layers(self.viewer.layers)]
        self._updating = True
        try:
            self.layer_combo.clear()
            self.layer_combo.addItems(names)
            if current in names:
                self.layer_combo.setCurrentText(current)
        finally:
            self._updating = False
        self._on_layer_changed(self.layer_combo.currentText())
        self.setEnabled(bool(names))

    def select_layer(self, layer) -> None:
        self.refresh()
        if self.layer_combo.findText(layer.name) >= 0:
            self.layer_combo.setCurrentText(layer.name)

    def current_layer(self):
        name = self.layer_combo.currentText()
        return self.viewer.layers[name] if name in self.viewer.layers else None

    def _on_layer_changed(self, name: str):
        if self._updating:
            return
        layer = self.current_layer()
        features = numeric_features(layer) if layer is not None else []
        feature, colormap, clip = (
            layer.metadata.get(FEATURE_KEY, (NO_FEATURE, None, None))
            if layer is not None
            else (NO_FEATURE, None, None)
        )
        # Show the layer's current colouring without re-applying it
        self._updating = True
        try:
            self.feature_combo.clear()
            self.feature_combo.addItems([NO_FEATURE, *features])
            self.feature_combo.setCurrentText(feature)
            if colormap is not None:
                self.colormap_combo.setCurrentText(colormap)
                self.clip.setChecked(clip)
        finally:
            self._updating = False
        self.limits_label.clear()

    # ------------------------------------------------------------ colours
    def _apply(self, *_):
        if self._updating:
            return
        layer = self.current_layer()
        feature = self.feature_combo.currentText()
        if layer is None:
            return
        if feature in ('', NO_FEATURE):
            reset_colors(layer)
            self.limits_label.clear()
            return
        try:
            lo, hi = color_by_feature(
                layer,
                feature,
                self.colormap_combo.currentText(),
                self.clip.isChecked(),
            )
        except Exception as e:  # noqa: BLE001 - report any colouring failure
            from napari.utils.notifications import show_error

            show_error(f'Could not colour {layer.name} by {feature}: {e}')
            return
        self.limits_label.setText(f'Range: {lo:.4g} – {hi:.4g}')

    def _reset(self):
        layer = self.current_layer()
        if layer is not None:
            reset_colors(layer)
        self._updating = True
        self.feature_combo.setCurrentText(NO_FEATURE)
        self._updating = False
        self.limits_label.clear()
