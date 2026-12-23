# napari-mcmicro

A [napari] plugin to run the [MCMICRO] multiplexed imaging pipeline and to
browse and visualise its outputs.

> [!WARNING]
> This plugin is experimental and may change in future releases. It is primarily developed to run MCMICRO within the [VIBE] platform of the University of Bern. Use with caution.

## Features

The **MCMICRO** dock widget (`Plugins > MCMICRO`) has three tabs.

**Run**

- **Input folder**: an MCMICRO project folder with `markers.csv` and `raw/`,
  or the precomputed folders needed by the first selected step (e.g.
  `registration/` when starting at segmentation).
- **Parameters**: a `params.yml` file that is loaded into the **Workflow**
  tab. A `params.yml` inside the input folder is filled in automatically.
- **Output folder**: MCMICRO always writes results inside its `--in` project
  folder. To keep the input folder unchanged, the plugin mirrors the project
  to `<output>/<input folder name>/` and runs MCMICRO there. MCMICRO uses the
  folder name as the sample name, which is why it is kept. Input files are
  hard-linked, which takes no extra disk space and falls back to copying
  across file systems. The advanced options also offer `copy` and `symlink`.
  The project's own `params.yml` and `qc/` folder are not mirrored. Select
  the input folder itself as the output folder to write results in place.
  Nextflow's `work/` folder, `.nextflow.log` and the generated
  `mcmicro-params.yml` are placed in the output folder.
- **Advanced options**: Nextflow executable, pipeline, revision (`-r`),
  profile (`-profile docker|singularity|…`), a *GPU* checkbox that adds
  MCMICRO's `GPU` profile (e.g. `-profile singularity,GPU`), `-resume` and any extra MCMICRO
  arguments, e.g. `--start-at segmentation`.
- A live preview of the `nextflow run` command, the streamed log and a
  **Stop** button.

**Workflow**

Each MCMICRO step is a tickable box that contains its main options. The
ticked steps define `start-at`/`stop-at` and the `illumination`,
`background` and `tma` flags:

| Step                              | Options                                                                  |
| --------------------------------- | ------------------------------------------------------------------------ |
| Staging (PhenoImager2MC)          | method, options                                                          |
| Illumination correction (BaSiC)   | — (when unticked, precomputed profiles in `illumination/` are used)      |
| Stitching and registration (ASHLAR) | `ashlar` options                                                       |
| Background subtraction            | method (`backsub`, `imagej-rolling-ball`), options                       |
| TMA dearray (Coreograph)          | options; needs *Input is a TMA*                                          |
| Segmentation                      | methods (`unmicst`, `cypository`, `ilastik`, `mesmer`, `cellpose`, `mccellpose`), channel(s), recyze, max projection, ilastik model, per-method and `s3seg` options |
| Quantification (MCQuant)          | `mcquant` options                                                        |
| Downstream analysis               | methods (`scimap`, `naivestates`, `fastpg`, `scanpy`, `flowsom`), naivestates model, per-method options |

The *General* section has *Input is a TMA*, *Use precomputed background/
images*, *Visualization (Auto-Minerva)* and *QC files*.

- **Defaults match the MCMICRO demo** (exemplar-001, which has no
  `params.yml`): registration → segmentation (UnMicst + S3segmenter) →
  quantification, using the precomputed illumination profiles. Click *Reset
  to demo* to restore them.
- **Import YAML…** loads a `params.yml` and reflects it in the tab.
  Settings without a control, such as the `modules:` section, unknown
  workflow keys and options of other modules, are kept and written back
  unchanged. **Export YAML…** saves the current settings.
- MCMICRO always runs every step between the first and the last selected
  step. Only illumination, background subtraction and dearray can be left
  out within that range, and errors are shown below the steps.
- The generated `params.yml` is previewed at the bottom of the tab and passed
  to MCMICRO with `--params`.

**Outputs**

A file browser rooted at the project folder, which is set automatically after
a run. Double-click a file, or select several and click *Load selected*:

| File                                                             | Loaded as                                                   |
| ---------------------------------------------------------------- | ----------------------------------------------------------- |
| `registration/*.ome.tif`, `probability-maps/**`, other TIFFs     | image layers, one per channel, named from `markers.csv`; pyramids are loaded lazily |
| `segmentation/**/*.ome.tif`, `*mask*.tif`                        | labels layers; the matching MCQuant table (`quantification/<sample>--<method>_<mask>.csv`, e.g. `exemplar-001--unmicst_cell.csv`) is attached as features, matched on `CellID` |
| `quantification/*.csv`                                           | points at `Y_centroid, X_centroid`, with all columns as features |
| `*.yml`, `*.log`, `*.sh`, other text, CSVs without centroids     | read-only text viewer                                       |
| `*.html` (e.g. Nextflow reports)                                 | system browser                                              |
| anything else (e.g. `.png` thumbnails)                           | napari's built-in readers                                   |

Hovering a point or a cell of a mask with an attached table shows its values
in the status bar. *Layers → Metadata → Features table widget* lists the
whole table. Use **Colour cells by feature** at the bottom of the Outputs tab
to colour points or whole cells by any numeric column, for example a marker
intensity or the area. You can choose a colormap and, by default, values are
clipped to the 1st–99th percentile. Cells missing from the table are
transparent, and **Reset colours** restores the original colours.

## Requirements

Running MCMICRO requires [Nextflow] and a container engine (Docker or
Singularity) on the machine running napari. See the [MCMICRO installation
instructions](https://mcmicro.org/tutorials/installation.html). Browsing
existing results does not require either.

## Installation

```bash
conda activate napari-mcmicro
pip install -e .            # napari must already be installed
# or, including napari and Qt:
pip install -e ".[all]"
```

## Development

```bash
pip install -e . --group dev
pytest
```

## License

Distributed under the terms of the [BSD] license.

[napari]: https://napari.org
[MCMICRO]: https://mcmicro.org
[Nextflow]: https://www.nextflow.io
[VIBE]: https://vibe.unibe.ch
[BSD]: https://opensource.org/licenses/BSD-3-Clause
