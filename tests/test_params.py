import pytest
import yaml

from napari_mcmicro._params import (
    DEFAULT_OPTIONS,
    WorkflowSettings,
    check,
    dump_yaml,
    from_params,
    input_folders,
    input_warnings,
    to_params,
)


def test_defaults_match_demo():
    """No params.yml (exemplar-001 demo) == MCMICRO config/defaults.yml."""
    s, notes = from_params({})
    assert notes == []
    assert s == WorkflowSettings()
    assert s.ticked == ['registration', 'segmentation', 'quantification']
    wf = to_params(s)['workflow']
    assert wf['start-at'] == 'registration'
    assert wf['stop-at'] == 'quantification'
    assert wf['segmentation'] == 'unmicst'
    assert wf['segmentation-channel'] == 1
    assert wf['tma'] is False and wf['background'] is False
    assert wf['viz'] is False
    assert to_params(s)['options'] == DEFAULT_OPTIONS
    assert check(s) == []
    assert input_folders(s) == (['raw'], ['illumination'])


def test_import_reflects_and_round_trips():
    params = {
        'workflow': {
            'start-at': 'illumination',
            'stop-at': 'downstream',
            'tma': True,
            'segmentation': ['ilastik', 'unmicst'],
            'segmentation-channel': '1 5',
            'segmentation-recyze': True,
            'downstream': '[scimap, fastpg]',
            'viz': True,
            'multi-formats': '{.xdce}',  # not shown in the GUI
        },
        'options': {
            'ashlar': '--flip-y -c 5',
            's3seg': '--maxima-footprint-size 5',
            'mymodule': '--foo',  # not shown in the GUI
        },
        'modules': {'watershed': {'version': '1.4.0-large'}},
    }
    s, notes = from_params(params)
    assert notes == []
    assert s.ticked == [
        'illumination',
        'registration',
        'dearray',
        'segmentation',
        'quantification',
        'downstream',
    ]
    assert s.tma
    assert s.segmentation == ['ilastik', 'unmicst']
    assert s.segmentation_channel == '1 5'
    assert s.segmentation_recyze
    assert s.downstream == ['scimap', 'fastpg']
    assert s.options['ashlar'] == '--flip-y -c 5'
    assert s.options['cypository'] == DEFAULT_OPTIONS['cypository']
    assert check(s) == []

    out = yaml.safe_load(dump_yaml(to_params(s)))
    wf = out['workflow']
    assert wf['start-at'] == 'illumination'
    assert wf['stop-at'] == 'downstream'
    assert wf['illumination'] is True
    assert wf['segmentation'] == ['ilastik', 'unmicst']
    assert wf['downstream'] == ['scimap', 'fastpg']
    assert wf['multi-formats'] == '{.xdce}'
    assert out['options']['mymodule'] == '--foo'
    assert out['options']['s3seg'] == '--maxima-footprint-size 5'
    assert out['modules'] == {'watershed': {'version': '1.4.0-large'}}
    # Importing the export gives the same settings
    assert from_params(out)[0] == s


@pytest.mark.parametrize(
    ('workflow', 'ticked'),
    [
        ({'start-at': 'segmentation'}, ['segmentation', 'quantification']),
        ({'stop-at': 'registration'}, ['registration']),
        ({'stop-at': 'segmentation'}, ['registration', 'segmentation']),
        (
            {'start-at': 'illumination', 'illumination': False},
            ['registration', 'segmentation', 'quantification'],
        ),
        (
            {'start-at': 'background', 'background': True},
            ['background', 'segmentation', 'quantification'],
        ),
        (
            {'start-at': 'staging', 'stop-at': 'registration'},
            ['staging', 'illumination', 'registration'],
        ),
    ],
)
def test_step_mapping(workflow, ticked):
    s, _ = from_params({'workflow': workflow})
    assert s.ticked == ticked
    wf = to_params(s)['workflow']
    expected_start = workflow.get('start-at', 'registration')
    if expected_start == 'illumination' and not workflow.get(
        'illumination', True
    ):
        expected_start = 'registration'
    assert wf['start-at'] == expected_start


def test_precomputed_background_and_tma():
    s, _ = from_params(
        {
            'workflow': {
                'start-at': 'segmentation',
                'background': True,
                'tma': True,
            }
        }
    )
    assert s.ticked == ['segmentation', 'quantification']
    assert s.precomputed_background and s.tma
    wf = to_params(s)['workflow']
    assert wf['background'] is True and wf['tma'] is True
    assert input_folders(s)[0] == ['dearray']


def test_invalid_files():
    with pytest.raises(ValueError, match='start-at'):
        from_params({'workflow': {'start-at': 'nope'}})
    with pytest.raises(ValueError, match='after'):
        from_params({'workflow': {'start-at': 'downstream'}})
    _, notes = from_params({'workflow': {'segmentation': 'mymethod'}})
    assert any('mymethod' in n for n in notes)


def test_check():
    s = WorkflowSettings()
    s.steps['segmentation'] = False
    assert any('Segmentation' in e for e in check(s))

    s = WorkflowSettings()
    s.steps['dearray'] = True
    assert any('TMA' in e for e in check(s))

    s = WorkflowSettings(tma=True)
    assert any('dearray' in e for e in check(s))

    s = WorkflowSettings(segmentation=[])
    assert any('segmentation method' in e for e in check(s))

    s = WorkflowSettings()
    s.steps = dict.fromkeys(s.steps, False)
    assert check(s) == ['Tick at least one workflow step.']


def test_input_warnings(tmp_path):
    s, _ = from_params({'workflow': {'start-at': 'segmentation'}})
    assert 'registration/' in input_warnings(s, tmp_path)[0]
    (tmp_path / 'registration').mkdir()
    assert input_warnings(s, tmp_path) == []
