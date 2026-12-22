"""Colour points/labels layers by a per-cell feature (e.g. a marker)."""

from __future__ import annotations

import numpy as np
import pandas as pd

COLORMAPS = ('viridis', 'magma', 'inferno', 'plasma', 'turbo', 'gray')
CLIP_PERCENTILES = (1, 99)

# Columns that identify cells rather than describe them
_ID_COLUMNS = {'index', 'CellID'}
# Layer metadata keys used to restore the original colours
_ORIGINAL = 'napari_mcmicro_original_colors'
FEATURE_KEY = 'napari_mcmicro_color_feature'


def _layer_kind(layer) -> str | None:
    from napari.layers import Labels, Points

    if isinstance(layer, Points):
        return 'points'
    if isinstance(layer, Labels):
        return 'labels'
    return None


def numeric_features(layer) -> list[str]:
    """Numeric feature columns of a points or labels layer."""
    if _layer_kind(layer) is None:
        return []
    features = layer.features
    return [
        str(col)
        for col in features.columns
        if col not in _ID_COLUMNS and pd.api.types.is_numeric_dtype(features[col])
    ]


def colorable_layers(layers) -> list:
    return [layer for layer in layers if numeric_features(layer)]


def value_limits(values, clip: bool = True) -> tuple[float, float]:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return 0.0, 1.0
    if clip:
        lo, hi = np.percentile(values, CLIP_PERCENTILES)
    else:
        lo, hi = values.min(), values.max()
    if hi <= lo:
        hi = lo + 1
    return float(lo), float(hi)


def color_by_feature(
    layer, feature: str, colormap: str = 'viridis', clip: bool = True
) -> tuple[float, float]:
    """Colour each cell of ``layer`` by ``feature``; returns the limits."""
    from napari.utils.colormaps import DirectLabelColormap, ensure_colormap

    kind = _layer_kind(layer)
    values = layer.features[feature].to_numpy(dtype=float)
    lo, hi = value_limits(values, clip)
    # Map colours explicitly: napari would treat integer features with few
    # unique values (e.g. Area on a small sample) as categorical
    norm = np.clip((values - lo) / (hi - lo), 0, 1)
    colors = ensure_colormap(colormap).map(np.nan_to_num(norm))
    colors[~np.isfinite(values)] = 0  # missing values: transparent
    if kind == 'points':
        layer.metadata.setdefault(_ORIGINAL, np.array(layer.face_color))
        layer.face_color = colors
    elif kind == 'labels':
        layer.metadata.setdefault(_ORIGINAL, layer.colormap)
        ids = layer.features['index'].to_numpy()
        transparent = np.zeros(4, dtype=np.float32)
        color_dict = {None: transparent, 0: transparent}
        color_dict.update(zip(ids.tolist(), colors, strict=True))
        layer.colormap = DirectLabelColormap(color_dict=color_dict)
    else:
        raise TypeError(f'Cannot colour a {type(layer).__name__} layer.')
    layer.metadata[FEATURE_KEY] = (feature, colormap, clip)
    return lo, hi


def reset_colors(layer) -> None:
    """Restore the colours a layer had before :func:`color_by_feature`."""
    original = layer.metadata.pop(_ORIGINAL, None)
    layer.metadata.pop(FEATURE_KEY, None)
    if original is None:
        return
    if _layer_kind(layer) == 'points':
        layer.face_color = original
    else:
        layer.colormap = original
