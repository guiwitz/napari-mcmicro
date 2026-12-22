"""Qt-free model of the MCMICRO workflow parameters (``params.yml``).

MCMICRO runs a contiguous range of steps (``start-at`` .. ``stop-at``);
illumination, background subtraction and dearray are additionally switched
on/off with the ``illumination``, ``background`` and ``tma`` flags. This module
maps a set of ticked steps to those parameters and back.

Defaults reproduce the MCMICRO demo (exemplar-001 with ``config/defaults.yml``
and no ``params.yml``): registration -> segmentation (UnMicst + S3segmenter)
-> quantification, using the precomputed illumination profiles.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Step order used internally by MCMICRO (lib/mcmicro/Flow.groovy)
STEP_ORDER = (
    'staging',
    'raw',
    'illumination',
    'registration',
    'background',
    'dearray',
    'segmentation',
    'watershed',
    'quantification',
    'downstream',
)


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    description: str
    # Optional steps may be skipped inside the run range (controlled by a flag)
    optional: bool = False


STEPS = (
    Step(
        'staging',
        'Staging (PhenoImager2MC)',
        'Convert PhenoImager data in staging/ into OME-TIFF cycles.',
    ),
    Step(
        'illumination',
        'Illumination correction (BaSiC)',
        'Compute flat- and dark-field profiles. When unticked, precomputed '
        'profiles in illumination/ are used if present (as in the demo).',
        optional=True,
    ),
    Step(
        'registration',
        'Stitching and registration (ASHLAR)',
        'Stitch and register the raw tiles into a single OME-TIFF mosaic.',
    ),
    Step(
        'background',
        'Background subtraction',
        'Subtract autofluorescence/background from the registered image.',
        optional=True,
    ),
    Step(
        'dearray',
        'TMA dearray (Coreograph)',
        'Split a tissue microarray into individual cores (requires "Input is '
        'a TMA").',
        optional=True,
    ),
    Step(
        'segmentation',
        'Segmentation',
        'Probability maps followed by watershed (S3segmenter) when needed.',
    ),
    Step(
        'quantification',
        'Quantification (MCQuant)',
        'Single-cell mean intensities and morphological features.',
    ),
    Step(
        'downstream',
        'Downstream analysis',
        'Cell phenotyping / clustering of the quantification tables.',
    ),
)
STEP_KEYS = tuple(step.key for step in STEPS)

STAGING_METHODS = ('phenoimager2mc',)
BACKGROUND_METHODS = ('backsub', 'imagej-rolling-ball')
SEGMENTATION_METHODS = (
    'unmicst',
    'cypository',
    'ilastik',
    'mesmer',
    'cellpose',
    'mccellpose',
)
DOWNSTREAM_METHODS = ('scimap', 'naivestates', 'fastpg', 'scanpy', 'flowsom')
QC_FILES_MODES = ('inherit', 'copy', 'move', 'link', 'symlink')

# Modules whose ``options`` are editable in the GUI, grouped by step
STEP_MODULES = {
    'staging': STAGING_METHODS,
    'illumination': (),
    'registration': ('ashlar',),
    'background': BACKGROUND_METHODS,
    'dearray': ('coreograph',),
    'segmentation': (*SEGMENTATION_METHODS, 's3seg'),
    'quantification': ('mcquant',),
    'downstream': DOWNSTREAM_METHODS,
}
OPTION_MODULES = tuple(m for mods in STEP_MODULES.values() for m in mods)

# config/defaults.yml (options namespace)
DEFAULT_OPTIONS = {
    'ashlar': '-m 30',
    'cypository': '--model zeisscyto',
    'ilastik': '--num_channels 1',
    'mcquant': '--masks cell*.tif *_cp_masks*.tif',
    'naivestates': '-p png',
    'backsub': '--compression zlib',
    'imagej-rolling-ball': '100 -n=4 -j="-Xmx4g"',
}

# Workflow keys handled by WorkflowSettings; any other key is preserved
_WORKFLOW_KEYS = {
    'start-at',
    'stop-at',
    'illumination',
    'background',
    'background-method',
    'staging-method',
    'tma',
    'segmentation',
    'segmentation-channel',
    'segmentation-recyze',
    'segmentation-max-projection',
    'ilastik-model',
    'downstream',
    'naivestates-model',
    'viz',
    'qc-files',
}


def _default_steps() -> dict[str, bool]:
    return {
        key: key in ('registration', 'segmentation', 'quantification')
        for key in STEP_KEYS
    }


@dataclass
class WorkflowSettings:
    steps: dict[str, bool] = field(default_factory=_default_steps)
    tma: bool = False
    staging_method: str = 'phenoimager2mc'
    background_method: str = 'backsub'
    segmentation: list[str] = field(default_factory=lambda: ['unmicst'])
    segmentation_channel: str = '1'
    segmentation_recyze: bool = False
    segmentation_max_projection: bool = False
    ilastik_model: str = ''
    downstream: list[str] = field(default_factory=lambda: ['scimap'])
    naivestates_model: str = ''
    viz: bool = False
    qc_files: str = 'inherit'
    options: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_OPTIONS)
    )
    # Background subtraction ran before the start step: use background/
    precomputed_background: bool = False
    # Everything from an imported file that is not represented above
    extra: dict = field(default_factory=dict)

    @property
    def ticked(self) -> list[str]:
        return [key for key in STEP_KEYS if self.steps.get(key)]

    @property
    def start_at(self) -> str | None:
        ticked = self.ticked
        return ticked[0] if ticked else None

    @property
    def stop_at(self) -> str | None:
        ticked = self.ticked
        return ticked[-1] if ticked else None

    @property
    def background_flag(self) -> bool:
        start = self.start_at
        before_start = start is not None and STEP_ORDER.index(
            start
        ) > STEP_ORDER.index('background')
        return self.steps['background'] or (
            self.precomputed_background and before_start
        )


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        # Accept "[a, b]", "a,b" and "a b" when given as a single string
        value = value.strip().strip('[]').replace(',', ' ').split()
    return [str(v).strip() for v in value if str(v).strip()]


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ('true', 'yes', '1', 'on')
    return bool(value)


def from_params(params: dict | None) -> tuple[WorkflowSettings, list[str]]:
    """Create settings from a parsed ``params.yml``.

    Missing values take the demo defaults. Returns ``(settings, notes)``
    where ``notes`` lists values that could not be represented exactly.
    """
    params = copy.deepcopy(params or {})
    if not isinstance(params, dict):
        raise ValueError('The parameter file must contain a YAML mapping.')
    notes = []
    wf = params.pop('workflow', None) or {}
    options = params.pop('options', None) or {}
    if not isinstance(wf, dict) or not isinstance(options, dict):
        raise ValueError('"workflow" and "options" must be YAML mappings.')

    s = WorkflowSettings()
    start = str(wf.get('start-at', 'registration'))
    stop = str(wf.get('stop-at', 'quantification'))
    for name, value in (('start-at', start), ('stop-at', stop)):
        if value not in STEP_ORDER:
            raise ValueError(f'Unknown {name} value: {value!r}')
    if start == 'raw':
        start = 'illumination'
    if start == 'watershed':
        notes.append(
            'start-at: watershed (precomputed probability maps) is shown '
            'as starting at segmentation.'
        )
        start = 'segmentation'
    si, ei = STEP_ORDER.index(start), STEP_ORDER.index(stop)
    if si > ei:
        raise ValueError(f'start-at ({start}) is after stop-at ({stop}).')

    def in_range(key):
        return si <= STEP_ORDER.index(key) <= ei

    s.tma = _as_bool(wf.get('tma', False))
    background = _as_bool(wf.get('background', False))
    s.steps = {
        'staging': start == 'staging',
        'illumination': in_range('illumination')
        and _as_bool(wf.get('illumination', True)),
        'registration': in_range('registration'),
        'background': in_range('background') and background,
        'dearray': in_range('dearray') and s.tma,
        'segmentation': in_range('segmentation') or in_range('watershed'),
        'quantification': in_range('quantification'),
        'downstream': in_range('downstream'),
    }
    s.precomputed_background = background and si > STEP_ORDER.index(
        'background'
    )

    s.staging_method = str(wf.get('staging-method', s.staging_method))
    s.background_method = str(
        wf.get('background-method', s.background_method)
    )
    if 'segmentation' in wf:
        s.segmentation = _as_list(wf['segmentation'])
    if 'segmentation-channel' in wf:
        s.segmentation_channel = str(wf['segmentation-channel'])
    s.segmentation_recyze = _as_bool(wf.get('segmentation-recyze', False))
    s.segmentation_max_projection = _as_bool(
        wf.get('segmentation-max-projection', False)
    )
    s.ilastik_model = str(wf.get('ilastik-model') or '')
    if 'downstream' in wf:
        s.downstream = _as_list(wf['downstream'])
    s.naivestates_model = str(wf.get('naivestates-model') or '')
    s.viz = _as_bool(wf.get('viz', False))
    s.qc_files = str(wf.get('qc-files', s.qc_files))

    for name, values, known in (
        ('segmentation', s.segmentation, SEGMENTATION_METHODS),
        ('downstream', s.downstream, DOWNSTREAM_METHODS),
    ):
        unknown = [v for v in values if v not in known]
        if unknown:
            notes.append(
                f'Unknown {name} module(s) {", ".join(unknown)} are kept but '
                'not shown.'
            )

    extra_options = {}
    for module, value in options.items():
        if module in OPTION_MODULES:
            s.options[module] = '' if value is None else str(value)
        else:
            extra_options[module] = value

    extra_workflow = {k: v for k, v in wf.items() if k not in _WORKFLOW_KEYS}
    s.extra = {
        key: value
        for key, value in (
            ('workflow', extra_workflow),
            ('options', extra_options),
        )
        if value
    }
    s.extra.update(params)  # modules and any other top-level section
    return s, notes


def to_params(s: WorkflowSettings) -> dict:
    """Return the ``params.yml`` mapping for settings.

    All workflow keys handled by the GUI are written explicitly so that the
    file fully overrides a ``params.yml`` found in the project folder.
    """
    extra = copy.deepcopy(s.extra)
    wf = {}
    start, stop = s.start_at, s.stop_at
    if start is not None:
        wf['start-at'] = start
        wf['stop-at'] = stop
    wf['illumination'] = bool(s.steps['illumination'])
    wf['background'] = s.background_flag
    wf['background-method'] = s.background_method
    if s.steps['staging']:
        wf['staging-method'] = s.staging_method
    wf['tma'] = s.tma
    wf['segmentation'] = (
        s.segmentation[0] if len(s.segmentation) == 1 else list(s.segmentation)
    )
    channel = s.segmentation_channel.strip()
    wf['segmentation-channel'] = int(channel) if channel.isdigit() else channel
    wf['segmentation-recyze'] = s.segmentation_recyze
    wf['segmentation-max-projection'] = s.segmentation_max_projection
    if s.ilastik_model.strip():
        wf['ilastik-model'] = s.ilastik_model.strip()
    wf['downstream'] = (
        s.downstream[0] if len(s.downstream) == 1 else list(s.downstream)
    )
    if s.naivestates_model.strip():
        wf['naivestates-model'] = s.naivestates_model.strip()
    wf['viz'] = s.viz
    wf['qc-files'] = s.qc_files
    wf.update(extra.pop('workflow', None) or {})

    options = {
        module: value.strip()
        for module, value in s.options.items()
        if value and value.strip()
    }
    options.update(extra.pop('options', None) or {})

    params = {'workflow': wf}
    if options:
        params['options'] = options
    params.update(extra)
    return params


def check(s: WorkflowSettings) -> list[str]:
    """Return a list of errors that would prevent the workflow from running."""
    ticked = s.ticked
    if not ticked:
        return ['Tick at least one workflow step.']
    errors = []
    first, last = STEP_KEYS.index(ticked[0]), STEP_KEYS.index(ticked[-1])
    titles = {step.key: step.title for step in STEPS}
    for step in STEPS[first + 1 : last]:
        if step.key == 'dearray':
            if s.tma and not s.steps['dearray']:
                errors.append(
                    'For a TMA, dearray always runs between registration '
                    'and segmentation: tick it or change the range.'
                )
        elif not step.optional and not s.steps[step.key]:
            errors.append(
                f'"{titles[step.key]}" must be ticked: MCMICRO runs every '
                f'step between "{titles[ticked[0]]}" and '
                f'"{titles[ticked[-1]]}".'
            )
    if s.steps['dearray'] and not s.tma:
        errors.append('TMA dearray requires "Input is a TMA".')
    if s.steps['segmentation'] and not s.segmentation:
        errors.append('Select at least one segmentation method.')
    if s.steps['downstream'] and not s.downstream:
        errors.append('Select at least one downstream method.')
    if s.steps['segmentation'] and not s.segmentation_channel.strip():
        errors.append('Specify the segmentation channel(s).')
    return errors


def input_folders(s: WorkflowSettings) -> tuple[list[str], list[str]]:
    """Return ``(required, optional)`` project sub-folders for the start step.

    These are the precomputed inputs MCMICRO reads (see
    ``mcmicro.Flow.precomputed``).
    """
    start = s.start_at
    if s.tma:
        image = 'dearray'
    elif s.background_flag:
        image = 'background'
    else:
        image = 'registration'
    return {
        None: ([], []),
        'staging': (['staging'], []),
        'illumination': (['raw'], []),
        'registration': (['raw'], ['illumination']),
        'background': (['registration'], []),
        'dearray': (
            ['background' if s.background_flag else 'registration'],
            [],
        ),
        'segmentation': ([image], []),
        'quantification': ([image, 'segmentation'], []),
        'downstream': (['quantification'], []),
    }[start]


def input_warnings(s: WorkflowSettings, input_dir: Path) -> list[str]:
    required, _ = input_folders(s)
    missing = [d for d in required if not (Path(input_dir) / d).is_dir()]
    if not missing:
        return []
    return [
        f'The workflow starts at "{s.start_at}", which needs '
        f'{", ".join(d + "/" for d in missing)} in {input_dir}.'
    ]


def load_yaml(path: Path) -> dict:
    with open(path) as f:
        data = yaml.safe_load(f)
    return data or {}


def dump_yaml(params: dict) -> str:
    return yaml.safe_dump(params, sort_keys=False, default_flow_style=False)
