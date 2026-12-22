"""Qt-free helpers to prepare and launch an MCMICRO run.

MCMICRO has no output-directory option: every result is published inside the
project directory given with ``--in``. To honour a user-chosen output folder
we stage a mirror of the input project at ``<output>/<project name>`` (the
project name doubles as the sample name in MCMICRO) and run on the mirror,
leaving the original input folder untouched.
"""

from __future__ import annotations

import os
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

MCMICRO_PIPELINE = 'labsyspharm/mcmicro'
GENERATED_PARAMS = 'mcmicro-params.yml'
# MCMICRO profile enabling GPUs in Docker (--gpus all) / Singularity (--nv)
GPU_PROFILE = 'GPU'

STAGING_MODES = ('link', 'copy', 'symlink')

# Folders that are never staged: Nextflow state and MCMICRO bookkeeping (qc/
# files such as qc/params.yml are rewritten in place, which would modify the
# input through a hard link)
_SKIP_DIRS = {'work', '.nextflow', 'qc'}
# Top-level files that are never staged: the parameters are passed explicitly
_SKIP_FILES = {'params.yml'}


@dataclass
class McmicroConfig:
    input_dir: Path
    output_dir: Path
    params_file: Path | None = None
    # Parameters to write to ``<output>/mcmicro-params.yml`` (overrides
    # ``params_file``)
    params: dict | None = None
    nextflow: str = 'nextflow'
    pipeline: str = MCMICRO_PIPELINE
    revision: str = ''
    profile: str = ''
    gpu: bool = False
    resume: bool = False
    extra_args: str = ''
    staging_mode: str = 'link'

    def __post_init__(self):
        self.input_dir = Path(self.input_dir).expanduser()
        self.output_dir = Path(self.output_dir).expanduser()
        if self.params_file:
            self.params_file = Path(self.params_file).expanduser()
        else:
            self.params_file = None

    @property
    def in_place(self) -> bool:
        """True when results should be written directly in the input."""
        return _same_path(self.input_dir, self.output_dir) or _same_path(
            self.input_dir, self.output_dir / self.input_dir.name
        )

    @property
    def project_dir(self) -> Path:
        """Directory passed to MCMICRO with ``--in``."""
        if self.in_place:
            return self.input_dir
        return self.output_dir / self.input_dir.name

    @property
    def work_dir(self) -> Path:
        return self.output_dir / 'work'

    @property
    def profiles(self) -> list[str]:
        """Nextflow profiles, with the GPU profile appended if requested."""
        profiles = [p.strip() for p in self.profile.split(',') if p.strip()]
        if self.gpu and GPU_PROFILE not in profiles:
            profiles.append(GPU_PROFILE)
        return profiles

    @property
    def params_path(self) -> Path | None:
        """Parameter file passed to MCMICRO with ``--params``."""
        if self.params is not None:
            return self.output_dir / GENERATED_PARAMS
        return self.params_file


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def validate(config: McmicroConfig) -> tuple[list[str], list[str]]:
    """Return ``(errors, warnings)`` for a configuration."""
    errors, warnings = [], []
    inp = config.input_dir
    if not inp.is_dir():
        errors.append(f'Input folder does not exist: {inp}')
    elif not (inp / 'markers.csv').is_file():
        errors.append(f'No markers.csv found in {inp}')
    if (
        config.params is None
        and config.params_file is not None
        and not config.params_file.is_file()
    ):
        errors.append(f'Parameter file does not exist: {config.params_file}')
    if not str(config.output_dir).strip() or str(config.output_dir) == '.':
        errors.append('Please select an output folder.')
    elif config.output_dir.exists() and not config.output_dir.is_dir():
        errors.append(f'Output path is not a folder: {config.output_dir}')
    elif not config.in_place and config.output_dir.resolve().is_relative_to(
        inp.resolve()
    ):
        errors.append(
            'The output folder cannot be inside the input folder '
            '(choose the input folder itself to write results in place).'
        )
    if config.staging_mode not in STAGING_MODES:
        errors.append(f'Unknown staging mode: {config.staging_mode}')
    if shutil.which(config.nextflow) is None:
        errors.append(
            f'Nextflow executable "{config.nextflow}" not found. Install '
            'Nextflow or set the full path in the advanced options.'
        )
    try:
        shlex.split(config.extra_args)
    except ValueError as e:
        errors.append(f'Cannot parse extra arguments: {e}')
    return errors, warnings


def build_command(config: McmicroConfig) -> list[str]:
    """Build the ``nextflow run`` command line for a configuration."""
    cmd = [config.nextflow, 'run', config.pipeline]
    if config.revision.strip():
        cmd += ['-r', config.revision.strip()]
    if config.profiles:
        cmd += ['-profile', ','.join(config.profiles)]
    cmd += ['-w', str(config.work_dir), '-ansi-log', 'false']
    if config.resume:
        cmd.append('-resume')
    cmd += ['--in', str(config.project_dir)]
    if config.params_path is not None:
        cmd += ['--params', str(config.params_path)]
    cmd += shlex.split(config.extra_args)
    return cmd


def format_command(cmd: list[str]) -> str:
    return shlex.join(cmd)


def write_params(config: McmicroConfig) -> Path | None:
    """Write ``config.params`` to the output folder, if set."""
    if config.params is None:
        return config.params_file
    from ._params import dump_yaml

    config.output_dir.mkdir(parents=True, exist_ok=True)
    path = config.params_path
    path.write_text(dump_yaml(config.params))
    return path


def _stage_file(src: Path, dst: Path, mode: str) -> None:
    if dst.exists() or dst.is_symlink():
        return
    if mode == 'symlink':
        dst.symlink_to(src.resolve())
        return
    if mode == 'link':
        try:
            os.link(src, dst)
            return
        except OSError:
            pass  # e.g. different file systems: fall back to a copy
    shutil.copy2(src, dst)


def stage_project(config: McmicroConfig) -> Path:
    """Mirror the input project into the output folder.

    Top-level files (``markers.csv``, ...) are always copied, except
    ``params.yml``: parameters are passed with ``--params`` instead.
    Files inside input sub-folders are hard-linked (falling back to a copy),
    copied or symlinked depending on ``config.staging_mode``. Existing files
    are left alone so that staging again for ``-resume`` is cheap.

    Note: symlinks may not be visible inside Docker/Singularity containers,
    which is why hard links are the default.
    """
    project = config.project_dir
    config.output_dir.mkdir(parents=True, exist_ok=True)
    if config.in_place:
        return project
    project.mkdir(parents=True, exist_ok=True)

    for item in config.input_dir.iterdir():
        if item.name.startswith('.') or item.name in _SKIP_DIRS:
            continue
        if item.is_file():
            if item.name in _SKIP_FILES:
                continue
            _stage_file(item, project / item.name, 'copy')
        elif item.is_dir():
            for root, dirs, files in os.walk(item):
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                rel = Path(root).relative_to(config.input_dir)
                (project / rel).mkdir(parents=True, exist_ok=True)
                for name in files:
                    _stage_file(
                        Path(root) / name,
                        project / rel / name,
                        config.staging_mode,
                    )
    return project
