"""Load MCMICRO output files into a napari viewer."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

TIFF_SUFFIXES = ('.tif', '.tiff', '.btf', '.tf8')
TEXT_SUFFIXES = (
    '.yml', '.yaml', '.log', '.sh', '.txt', '.json', '.md', '.config',
    '.nf', '.command', '.out', '.err',
)  # fmt: skip
CENTROID_COLUMNS = (('Y_centroid', 'X_centroid'), ('y', 'x'), ('Y', 'X'))


def file_kind(path: Path) -> str:
    """Classify an MCMICRO output file.

    Returns one of ``'labels'``, ``'image'``, ``'table'``, ``'text'``,
    ``'html'`` or ``'other'``.
    """
    path = Path(path)
    name = path.name.lower()
    parts = {p.lower() for p in path.parts[:-1]}
    if name.endswith(TIFF_SUFFIXES):
        if 'segmentation' in parts or 'mask' in name or 'masks' in parts:
            return 'labels'
        return 'image'
    if name.endswith('.csv'):
        return 'table'
    if name.endswith(TEXT_SUFFIXES) or name.startswith('.command'):
        return 'text'
    if name.endswith(('.html', '.htm')):
        return 'html'
    return 'other'


def find_markers(path: Path, stop: Path | None = None) -> list[str] | None:
    """Find ``markers.csv`` in the parents of ``path`` and return names."""
    path = Path(path).resolve()
    stop = Path(stop).resolve() if stop else None
    for parent in path.parents:
        markers = parent / 'markers.csv'
        if markers.is_file():
            try:
                df = pd.read_csv(markers)
            except (OSError, ValueError, pd.errors.ParserError):
                return None
            if 'marker_name' in df.columns:
                return [str(m) for m in df['marker_name']]
            return None
        if stop is not None and parent == stop:
            break
    return None


def _open_level(path: Path, level: int):
    """Open one pyramid level lazily, falling back to reading it."""
    import tifffile

    try:
        import dask.array as da
        import zarr

        store = tifffile.imread(path, aszarr=True, series=0, level=level)
        return da.from_zarr(zarr.open(store, mode='r'))
    except Exception:  # noqa: BLE001 - any zarr/dask/tifffile incompatibility
        return tifffile.imread(path, series=0, level=level)


def read_tiff(path: Path) -> tuple[list, str]:
    """Return ``(levels, axes)`` for the first series of a TIFF file.

    ``levels`` contains one array per pyramid level (a single one for
    non-pyramidal files). Arrays are dask/zarr-backed when possible so that
    large mosaics are not loaded into memory.
    """
    import tifffile

    with tifffile.TiffFile(path) as tif:
        series = tif.series[0]
        axes = series.axes
        n_levels = len(series.levels)
    levels = [_open_level(path, i) for i in range(n_levels)]
    # Keep only levels with consistent dimensionality
    levels = [lv for lv in levels if lv.ndim == len(axes)]
    return levels, axes


def _squeeze_axes(levels: list, axes: str) -> tuple[list, str]:
    """Drop singleton dimensions (except Y/X) on all levels consistently."""
    shape = levels[0].shape
    keep = [
        i for i, (ax, n) in enumerate(zip(axes, shape, strict=True))
        if n > 1 or ax in 'YX'
    ]  # fmt: skip
    if len(keep) == len(axes):
        return levels, axes
    index = tuple(slice(None) if i in keep else 0 for i in range(len(axes)))
    levels = [lv[index] for lv in levels]
    return levels, ''.join(axes[i] for i in keep)


def load_image(viewer, path: Path, markers: list[str] | None = None):
    path = Path(path)
    levels, axes = read_tiff(path)
    levels, axes = _squeeze_axes(levels, axes)
    multiscale = len(levels) > 1
    data = levels if multiscale else levels[0]
    name = _stem(path)
    kwargs = {'multiscale': multiscale, 'blending': 'additive'}

    channel_axis = axes.find('C') if 'C' in axes else axes.find('S')
    if channel_axis >= 0 and axes[channel_axis] == 'S' and levels[0].shape[
        channel_axis
    ] in (3, 4):
        # RGB(A) thumbnails/overlays
        return viewer.add_image(
            data, name=name, rgb=True, multiscale=multiscale
        )
    if channel_axis >= 0:
        n_channels = levels[0].shape[channel_axis]
        if markers is not None and len(markers) == n_channels:
            names = [f'{m} [{name}]' for m in markers]
        else:
            names = [f'{name} [ch{i}]' for i in range(n_channels)]
        kwargs.update(channel_axis=channel_axis, name=names, visible=False)
        layers = viewer.add_image(data, **kwargs)
        # Show only the first channel by default; large panels are unreadable
        layers[0].visible = True
        return layers
    return viewer.add_image(data, name=name, **kwargs)


def quantification_candidates(mask_path: Path) -> list[Path]:
    """Possible MCQuant tables for a segmentation mask, most likely first.

    MCMICRO hands MCQuant the image as ``<image>--<method>.ome.tif`` and
    MCQuant writes ``<image name>_<mask name>.csv``, so
    ``segmentation/unmicst-exemplar-001/cell.ome.tif`` is quantified in
    ``quantification/exemplar-001--unmicst_cell.csv``. The older naming
    shown in the MCMICRO docs (``unmicst-exemplar-001_cell.csv``) is tried
    as well.
    """
    mask_path = Path(mask_path)
    seg_dir = mask_path.parent
    if seg_dir.parent.name != 'segmentation':
        return []
    quant_dir = seg_dir.parent.parent / 'quantification'
    # MCQuant strips everything after the first dot of the mask file name
    mask = mask_path.name.split('.')[0]
    candidates = []
    if '-' in seg_dir.name:
        method, image = seg_dir.name.split('-', 1)
        candidates.append(quant_dir / f'{image}--{method}_{mask}.csv')
    candidates.append(quant_dir / f'{seg_dir.name}_{mask}.csv')
    return candidates


def find_quantification(mask_path: Path) -> Path | None:
    """Return the MCQuant table of a segmentation mask, if it exists."""
    for table in quantification_candidates(mask_path):
        if table.is_file():
            return table
    return None


def label_features(table: pd.DataFrame) -> pd.DataFrame | None:
    """Labels-layer features (keyed by label value) from a MCQuant table."""
    if 'CellID' not in table.columns:
        return None
    features = table.copy()
    features.insert(0, 'index', table['CellID'].astype(np.int64))
    return features


def load_labels(viewer, path: Path):
    """Load a segmentation mask as a labels layer.

    The matching quantification table, if found, becomes the layer
    ``features`` so that hovering a cell shows its intensities and
    morphology.
    """
    path = Path(path)
    levels, axes = read_tiff(path)
    levels, axes = _squeeze_axes(levels, axes)
    if not np.issubdtype(levels[0].dtype, np.integer):
        levels = [lv.astype(np.int32) for lv in levels]
    multiscale = len(levels) > 1
    data = levels if multiscale else levels[0]
    layer = viewer.add_labels(data, name=_stem(path), multiscale=multiscale)
    table = find_quantification(path)
    if table is not None:
        features = label_features(pd.read_csv(table))
        if features is not None:
            layer.features = features
            layer.metadata['quantification'] = str(table)
    return layer


def load_table(viewer, path: Path):
    """Load a quantification table as a points layer at cell centroids.

    All table columns become point ``features``: hovering a point shows its
    values in the status bar, and *Layers > Metadata > Features table
    widget* lists them.
    Returns ``None`` if the table has no centroid columns.
    """
    path = Path(path)
    df = pd.read_csv(path)
    for ycol, xcol in CENTROID_COLUMNS:
        if ycol in df.columns and xcol in df.columns:
            coords = df[[ycol, xcol]].to_numpy(dtype=float)
            return viewer.add_points(
                coords,
                features=df,
                name=_stem(path),
                size=10,
                face_color='yellow',
            )
    return None


def _stem(path: Path) -> str:
    name = Path(path).name
    for suffix in ('.ome.tiff', '.ome.tif'):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


def load_path(viewer, path: Path, root: Path | None = None):
    """Load ``path`` into ``viewer`` according to its kind.

    Returns the created layer(s), or ``None`` if the file is not something
    that can be displayed as a layer (e.g. text files).
    """
    path = Path(path)
    kind = file_kind(path)
    if kind == 'image':
        return load_image(viewer, path, find_markers(path, stop=root))
    if kind == 'labels':
        return load_labels(viewer, path)
    if kind == 'table':
        return load_table(viewer, path)
    if kind == 'other':
        return viewer.open(str(path))
    return None
