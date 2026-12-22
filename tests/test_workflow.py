import yaml

from napari_mcmicro._workflow import WorkflowWidget


def test_workflow_defaults(qtbot):
    widget = WorkflowWidget()
    qtbot.addWidget(widget)
    boxes = widget.step_boxes
    assert [k for k, b in boxes.items() if b.isChecked()] == [
        'registration',
        'segmentation',
        'quantification',
    ]
    assert not boxes['illumination'].isChecked()
    assert not boxes['dearray'].isEnabled()
    assert widget.segmentation_methods['unmicst'].isChecked()
    assert widget.option_edits['ashlar'].text() == '-m 30'
    assert widget.errors() == []
    preview = yaml.safe_load(widget.yaml_preview.toPlainText())
    assert preview['workflow']['start-at'] == 'registration'


def test_workflow_import_export(qtbot, tmp_path):
    widget = WorkflowWidget()
    qtbot.addWidget(widget)
    params = tmp_path / 'params.yml'
    params.write_text(
        'workflow:\n'
        '  start-at: illumination\n'
        '  stop-at: segmentation\n'
        '  tma: true\n'
        '  segmentation: [mesmer, ilastik]\n'
        '  segmentation-channel: 1 5\n'
        '  ilastik-model: /models/my.ilp\n'
        'options:\n'
        '  mesmer: --image-mpp 0.65\n'
        'modules:\n'
        '  watershed:\n'
        '    version: 1.4.0-large\n'
    )
    with qtbot.waitSignal(widget.imported):
        assert widget.import_file(params) == []

    checked = [k for k, b in widget.step_boxes.items() if b.isChecked()]
    assert checked == ['illumination', 'registration', 'dearray',
                       'segmentation']  # fmt: skip
    assert widget.tma.isChecked() and widget.step_boxes['dearray'].isEnabled()
    assert widget.segmentation_methods['mesmer'].isChecked()
    assert widget.segmentation_methods['ilastik'].isChecked()
    assert not widget.segmentation_methods['unmicst'].isChecked()
    assert widget.segmentation_channel.text() == '1 5'
    assert widget.ilastik_model.line_edit.text() == '/models/my.ilp'
    assert widget.option_edits['mesmer'].text() == '--image-mpp 0.65'
    assert not widget.option_edits['mesmer'].isHidden()
    assert widget.option_edits['unmicst'].isHidden()

    # Edit in the GUI, then export
    widget.step_boxes['quantification'].setChecked(True)
    widget.viz.setChecked(True)
    out = tmp_path / 'exported.yml'
    widget.export_file(out)
    exported = yaml.safe_load(out.read_text())
    assert exported['workflow']['stop-at'] == 'quantification'
    assert exported['workflow']['viz'] is True
    assert exported['workflow']['segmentation'] == ['mesmer', 'ilastik']
    assert exported['modules'] == {'watershed': {'version': '1.4.0-large'}}

    widget.reset()
    assert widget.source == 'demo defaults'
    assert not widget.tma.isChecked()
    assert widget.segmentation_methods['unmicst'].isChecked()


def test_workflow_validation_and_tma(qtbot):
    widget = WorkflowWidget()
    qtbot.addWidget(widget)
    widget.step_boxes['segmentation'].setChecked(False)
    assert widget.errors()
    assert not widget.errors_label.isHidden()
    widget.step_boxes['segmentation'].setChecked(True)
    assert widget.errors() == []

    widget.step_boxes['illumination'].setChecked(True)
    assert widget.params()['workflow']['start-at'] == 'illumination'

    widget.tma.setChecked(True)
    assert widget.step_boxes['dearray'].isChecked()
    widget.tma.setChecked(False)
    assert not widget.step_boxes['dearray'].isChecked()
    assert not widget.step_boxes['dearray'].isEnabled()
