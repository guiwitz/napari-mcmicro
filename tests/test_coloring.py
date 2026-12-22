import numpy as np
import pandas as pd
import pytest

from napari_mcmicro._color_panel import NO_FEATURE, FeatureColorPanel
from napari_mcmicro._coloring import (
    color_by_feature,
    numeric_features,
    reset_colors,
    value_limits,
)


@pytest.fixture
def table():
    return pd.DataFrame(
        {
            'CellID': [1, 2, 3],
            'DNA': [0.0, 50.0, 100.0],
            'Area': [10, 20, 30],
            'Phenotype': ['T', 'B', 'T'],
        }
    )


def test_value_limits():
    values = np.arange(101, dtype=float)
    assert value_limits(values, clip=False) == (0, 100)
    assert value_limits(values, clip=True) == (1, 99)
    assert value_limits([np.nan, 5, 5], clip=False) == (5, 6)
    assert value_limits([], clip=True) == (0, 1)


def test_color_points(make_napari_viewer, table):
    viewer = make_napari_viewer()
    points = viewer.add_points(
        np.array([[1, 1], [2, 2], [3, 3]]), features=table, face_color='yellow'
    )
    # identifiers and text columns are not offered
    assert numeric_features(points) == ['DNA', 'Area']
    assert color_by_feature(points, 'DNA', 'gray', clip=False) == (0, 100)
    np.testing.assert_allclose(points.face_color[:, 0], [0, 0.5, 1], atol=0.01)
    reset_colors(points)
    np.testing.assert_allclose(points.face_color[:, :3], [[1, 1, 0]] * 3)


def test_color_labels(make_napari_viewer, table):
    viewer = make_napari_viewer()
    data = np.array([[0, 1, 2], [3, 4, 0]])  # cell 4 has no measurements
    labels = viewer.add_labels(data)
    labels.features = table.assign(index=table['CellID'])
    original = type(labels.colormap)
    color_by_feature(labels, 'DNA', 'gray', clip=False)
    colors = labels.colormap.map(np.array([0, 1, 2, 3, 4]))
    np.testing.assert_allclose(colors[:, 0], [0, 0, 0.5, 1, 0], atol=0.01)
    np.testing.assert_allclose(colors[:, 3], [0, 1, 1, 1, 0])
    reset_colors(labels)
    assert type(labels.colormap) is original


def test_panel(make_napari_viewer, qtbot, table):
    viewer = make_napari_viewer()
    panel = FeatureColorPanel(viewer)
    qtbot.addWidget(panel)
    assert not panel.isEnabled()

    viewer.add_image(np.zeros((4, 4)), name='image')
    points = viewer.add_points(
        np.array([[1, 1], [2, 2], [3, 3]]), features=table, name='cells'
    )
    # only layers with numeric features are listed
    assert panel.isEnabled()
    assert [panel.layer_combo.itemText(i)
            for i in range(panel.layer_combo.count())] == ['cells']  # fmt: skip

    panel.select_layer(points)
    panel.colormap_combo.setCurrentText('gray')
    panel.clip.setChecked(False)
    panel.feature_combo.setCurrentText('Area')
    np.testing.assert_allclose(points.face_color[:, 0], [0, 0.5, 1], atol=0.01)
    assert panel.limits_label.text() == 'Range: 10 – 30'

    panel.feature_combo.setCurrentText(NO_FEATURE)
    assert not panel.limits_label.text()

    viewer.layers.remove(points)
    assert panel.layer_combo.count() == 0
