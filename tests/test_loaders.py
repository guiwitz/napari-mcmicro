import numpy as np
import pandas as pd
import pytest
import tifffile

from napari_mcmicro._loaders import (
    file_kind,
    find_markers,
    find_quantification,
    load_path,
)


@pytest.fixture
def outputs(tmp_path):
    proj = tmp_path / 'exemplar-001'
    for sub in ('registration', 'segmentation/unmicst-exemplar-001',
                'quantification', 'qc'):  # fmt: skip
        (proj / sub).mkdir(parents=True)
    pd.DataFrame({'marker_name': ['DNA', 'CD45', 'CD3']}).to_csv(
        proj / 'markers.csv', index=False
    )
    image = np.random.randint(0, 1000, (3, 256, 256), dtype=np.uint16)
    path = proj / 'registration' / 'exemplar-001.ome.tif'
    with tifffile.TiffWriter(path, ome=True) as tif:
        options = {'metadata': {'axes': 'CYX'}, 'tile': (64, 64)}
        tif.write(image, subifds=1, **options)
        tif.write(image[:, ::2, ::2], subfiletype=1, tile=(64, 64))
    labels = np.zeros((256, 256), dtype=np.int32)
    labels[10:20, 10:20] = 1
    labels[50:70, 30:40] = 2
    tifffile.imwrite(
        proj / 'segmentation' / 'unmicst-exemplar-001' / 'cell.ome.tif',
        labels,
        ome=True,
    )
    pd.DataFrame(
        {
            'CellID': [1, 2],
            'DNA': [10.0, 20.0],
            'X_centroid': [15.0, 35.0],
            'Y_centroid': [15.0, 60.0],
        }
    ).to_csv(proj / 'quantification' / 'exemplar-001--unmicst_cell.csv',
             index=False)  # fmt: skip
    (proj / 'qc' / 'params.yml').write_text('workflow: {}\n')
    return proj


def test_file_kind(outputs):
    assert file_kind(outputs / 'registration' / 'x.ome.tif') == 'image'
    assert file_kind(outputs / 'segmentation' / 'a' / 'cell.ome.tif') == (
        'labels'
    )
    assert file_kind(outputs / 'dearray' / 'masks' / '1_mask.tif') == 'labels'
    assert file_kind(outputs / 'quantification' / 'x.csv') == 'table'
    assert file_kind(outputs / 'qc' / 'params.yml') == 'text'
    assert file_kind(outputs / 'report.html') == 'html'
    assert file_kind(outputs / 'qc' / 'thumb.png') == 'other'


def test_find_markers(outputs):
    path = outputs / 'registration' / 'exemplar-001.ome.tif'
    assert find_markers(path) == ['DNA', 'CD45', 'CD3']
    assert find_markers(path, stop=outputs / 'registration') is None


def test_load_outputs(make_napari_viewer, outputs):
    viewer = make_napari_viewer()

    layers = load_path(
        viewer, outputs / 'registration' / 'exemplar-001.ome.tif', outputs
    )
    assert [layer.name for layer in layers] == [
        'DNA [exemplar-001]',
        'CD45 [exemplar-001]',
        'CD3 [exemplar-001]',
    ]
    assert layers[0].multiscale
    assert layers[0].visible and not layers[1].visible

    labels = load_path(
        viewer,
        outputs / 'segmentation' / 'unmicst-exemplar-001' / 'cell.ome.tif',
    )
    assert labels.name == 'cell'
    assert int(np.asarray(labels.data).max()) == 2
    # The matching MCQuant table is attached, keyed by label value
    assert labels.features['index'].tolist() == [1, 2]
    assert labels.features['DNA'].tolist() == [10.0, 20.0]
    assert labels.metadata['quantification'].endswith(
        'exemplar-001--unmicst_cell.csv'
    )
    status = labels.get_status(position=(60, 35), world=True)['coordinates']
    assert 'DNA: 20' in status

    points = load_path(
        viewer, outputs / 'quantification' / 'exemplar-001--unmicst_cell.csv'
    )
    np.testing.assert_allclose(points.data, [[15, 15], [60, 35]])
    assert 'DNA' in points.features.columns

    assert load_path(viewer, outputs / 'markers.csv') is None
    assert load_path(viewer, outputs / 'qc' / 'params.yml') is None


def test_find_quantification(outputs):
    seg = outputs / 'segmentation' / 'unmicst-exemplar-001'
    quant = outputs / 'quantification'
    # Naming used by MCMICRO: <image>--<method>_<mask>.csv
    assert find_quantification(seg / 'cell.ome.tif') == (
        quant / 'exemplar-001--unmicst_cell.csv'
    )
    # nuclei masks are not quantified by default
    assert find_quantification(seg / 'nuclei.ome.tif') is None
    assert find_quantification(outputs / 'dearray' / 'masks' / '1.tif') is None

    # Naming shown in the MCMICRO docs: <method>-<image>_<mask>.csv
    (quant / 'exemplar-001--unmicst_cell.csv').rename(
        quant / 'unmicst-exemplar-001_cell.csv'
    )
    assert find_quantification(seg / 'cell.ome.tif') == (
        quant / 'unmicst-exemplar-001_cell.csv'
    )
    # TMA cores and image names containing hyphens
    core = outputs / 'segmentation' / 'mesmer-my-sample-3'
    core.mkdir()
    (quant / 'my-sample-3--mesmer_cell.csv').write_text('CellID\n1\n')
    assert find_quantification(core / 'cell.ome.tif') == (
        quant / 'my-sample-3--mesmer_cell.csv'
    )
