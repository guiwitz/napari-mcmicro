from napari_mcmicro import McmicroWidget


def _make_project(root):
    proj = root / 'exemplar-001'
    (proj / 'raw').mkdir(parents=True)
    (proj / 'markers.csv').write_text('marker_name\nDNA\n')
    (proj / 'params.yml').write_text(
        'workflow:\n  start-at: segmentation\n  segmentation: mesmer\n'
    )
    return proj


def test_widget_command_preview(make_napari_viewer, qtbot, tmp_path):
    viewer = make_napari_viewer()
    widget = McmicroWidget(viewer)
    qtbot.addWidget(widget)
    assert 'Select an input' in widget.preview.toPlainText()

    proj = _make_project(tmp_path)
    widget.input_dir.set_path(proj)
    # params.yml next to markers.csv is picked up and shown in Workflow
    assert widget.params_file.path() == proj / 'params.yml'
    assert widget.workflow.source == str(proj / 'params.yml')
    assert widget.workflow.segmentation_methods['mesmer'].isChecked()
    assert not widget.workflow.step_boxes['registration'].isChecked()

    widget.output_dir.set_path(tmp_path / 'out')
    widget.profile.setCurrentText('singularity')
    widget.resume.setChecked(True)
    preview = widget.preview.toPlainText()
    assert preview.startswith('nextflow run labsyspharm/mcmicro')
    assert f'--in {tmp_path / "out" / "exemplar-001"}' in preview
    assert '-profile singularity ' in preview
    widget.gpu.setChecked(True)
    preview = widget.preview.toPlainText()
    assert '-profile singularity,GPU ' in preview
    assert '-resume' in preview
    assert f'--params {tmp_path / "out" / "mcmicro-params.yml"}' in preview

    # Resetting the Workflow tab clears the imported file
    widget.workflow.reset()
    assert widget.params_file.path() is None
    # Importing from the Workflow tab is reflected in the Run tab
    other = tmp_path / 'other.yml'
    other.write_text('workflow:\n  viz: true\n')
    widget.workflow.import_file(other)
    assert widget.params_file.path() == other
    assert widget.workflow.viz.isChecked()


def test_widget_does_not_run_without_nextflow(
    make_napari_viewer, qtbot, tmp_path, monkeypatch
):
    viewer = make_napari_viewer()
    widget = McmicroWidget(viewer)
    qtbot.addWidget(widget)
    proj = _make_project(tmp_path)
    widget.input_dir.set_path(proj)
    widget.output_dir.set_path(tmp_path / 'out')
    widget.nextflow.setText('definitely-not-nextflow')

    shown = []
    monkeypatch.setattr(
        'napari_mcmicro._widget.QMessageBox.critical',
        lambda *args: shown.append(args[2]),
    )
    widget.run()
    assert shown and 'not found' in shown[0]
    assert widget.process is None
    assert not (tmp_path / 'out').exists()


def test_browser_root(make_napari_viewer, qtbot, tmp_path):
    viewer = make_napari_viewer()
    widget = McmicroWidget(viewer)
    qtbot.addWidget(widget)
    proj = _make_project(tmp_path)
    widget.browser.set_root(proj)
    assert widget.browser.model.rootPath() == str(proj)
