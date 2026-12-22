from pathlib import Path

import pytest

from napari_mcmicro._runner import (
    McmicroConfig,
    build_command,
    stage_project,
    validate,
    write_params,
)


@pytest.fixture
def project(tmp_path) -> Path:
    proj = tmp_path / 'exemplar-001'
    (proj / 'raw').mkdir(parents=True)
    (proj / 'raw' / 'cycle1.ome.tiff').write_bytes(b'tile1')
    (proj / 'raw' / 'sub').mkdir()
    (proj / 'raw' / 'sub' / 'cycle2.ome.tiff').write_bytes(b'tile2')
    (proj / 'markers.csv').write_text('cycle,marker_name\n1,DNA\n1,CD45\n')
    (proj / 'params.yml').write_text('workflow:\n  stop-at: segmentation\n')
    (proj / 'work').mkdir()  # must not be staged
    (proj / 'work' / 'junk').write_text('x')
    return proj


def test_build_command(tmp_path, project):
    out = tmp_path / 'out'
    params = project / 'params.yml'
    config = McmicroConfig(
        project,
        out,
        params,
        revision='v1.0',
        profile='singularity',
        resume=True,
        extra_args="--start-at segmentation --segmentation-channel '1 5'",
    )
    cmd = build_command(config)
    assert cmd[:3] == ['nextflow', 'run', 'labsyspharm/mcmicro']
    assert cmd[cmd.index('-r') + 1] == 'v1.0'
    assert cmd[cmd.index('-profile') + 1] == 'singularity'
    assert cmd[cmd.index('-w') + 1] == str(out / 'work')
    assert cmd[cmd.index('--in') + 1] == str(out / 'exemplar-001')
    assert cmd[cmd.index('--params') + 1] == str(params)
    assert '-resume' in cmd
    assert cmd[-2:] == ['--segmentation-channel', '1 5']


def test_generated_params(tmp_path, project):
    out = tmp_path / 'out'
    config = McmicroConfig(
        project, out, project / 'params.yml', params={'workflow': {'viz': True}}
    )
    cmd = build_command(config)
    assert cmd[cmd.index('--params') + 1] == str(out / 'mcmicro-params.yml')
    path = write_params(config)
    assert path == out / 'mcmicro-params.yml'
    assert path.read_text() == 'workflow:\n  viz: true\n'


@pytest.mark.parametrize(
    ('profile', 'gpu', 'expected'),
    [
        ('singularity', True, 'singularity,GPU'),
        ('', True, 'GPU'),
        ('singularity, GPU', True, 'singularity,GPU'),
        ('docker', False, 'docker'),
    ],
)
def test_gpu_profile(tmp_path, project, profile, gpu, expected):
    config = McmicroConfig(project, tmp_path / 'out', profile=profile, gpu=gpu)
    cmd = build_command(config)
    assert cmd[cmd.index('-profile') + 1] == expected


def test_build_command_minimal(tmp_path, project):
    cmd = build_command(McmicroConfig(project, tmp_path / 'out'))
    assert '--params' not in cmd
    assert '-profile' not in cmd
    assert '-r' not in cmd
    assert '-resume' not in cmd


@pytest.mark.parametrize('output', ['self', 'parent'])
def test_in_place(project, output):
    out = project if output == 'self' else project.parent
    config = McmicroConfig(project, out)
    assert config.in_place
    assert config.project_dir == project
    assert stage_project(config) == project


@pytest.mark.parametrize('mode', ['link', 'copy', 'symlink'])
def test_stage_project(tmp_path, project, mode):
    out = tmp_path / 'out'
    config = McmicroConfig(project, out, staging_mode=mode)
    staged = stage_project(config)
    assert staged == out / 'exemplar-001'
    assert (staged / 'markers.csv').read_text().startswith('cycle')
    assert not (staged / 'markers.csv').is_symlink()
    nested = staged / 'raw' / 'sub' / 'cycle2.ome.tiff'
    assert nested.read_bytes() == b'tile2'
    assert nested.is_symlink() == (mode == 'symlink')
    assert not (staged / 'work').exists()
    # Parameters are passed explicitly, not via the project's params.yml
    assert not (staged / 'params.yml').exists()
    # Staging twice (e.g. for -resume) is harmless
    stage_project(config)
    # The input folder is untouched
    assert sorted(p.name for p in project.iterdir()) == [
        'markers.csv',
        'params.yml',
        'raw',
        'work',
    ]


def test_validate(tmp_path, project, monkeypatch):
    monkeypatch.setattr('shutil.which', lambda exe: f'/usr/bin/{exe}')
    errors, warnings = validate(McmicroConfig(project, tmp_path / 'out'))
    assert errors == [] and warnings == []

    errors, _ = validate(
        McmicroConfig(tmp_path / 'missing', tmp_path / 'out', 'nope.yml')
    )
    assert any('does not exist' in e for e in errors)
    assert any('nope.yml' in e for e in errors)

    errors, _ = validate(McmicroConfig(project, project / 'results'))
    assert any('inside the input' in e for e in errors)

    (project / 'markers.csv').unlink()
    errors, _ = validate(McmicroConfig(project, tmp_path / 'out'))
    assert any('markers.csv' in e for e in errors)


def test_validate_missing_nextflow(tmp_path, project, monkeypatch):
    monkeypatch.setattr('shutil.which', lambda exe: None)
    errors, _ = validate(McmicroConfig(project, tmp_path / 'out'))
    assert any('Nextflow' in e for e in errors)
