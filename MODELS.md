# Root Detector — reference models v1

These are the original, unchanged pretrained packages used in Root Detector
RC8. ExPlEco distributes the five files together for use with Root Detector.
Version **models-v1** identifies the set, not a new training run, an accuracy
claim or an application update.

| Purpose | Package | Original distribution |
| --- | --- | --- |
| Detection, WM | 2023-03-22_028a_WM.pt.zip | ExPlEco 2023 assets |
| Detection, beech | 2023-03-22_028b_beech.pt.zip | ExPlEco 2023 assets |
| Exclusion, WM | 2023-03-22_028c_WM_exmask.pt.zip | ExPlEco 2023 assets |
| Exclusion, beech | 2023-03-22_028c_beech_exmask.pt.zip | ExPlEco 2023 assets |
| Tracking | 2022-01-10_030_roottracking.stage2.pt.zip | Root-Tracking |

Original sources: [detection and exclusion models](https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/assets_v2023-03-22)
and [Alexander Gillert's tracking model reference](https://github.com/alexander-g/Root-Tracking/blob/main/fetch_models.py).

**Offline Setup** includes all five reference models. **Online Setup** verifies
installed copies and downloads only missing or changed models. After either
installation, Root Detector can use the models offline. Portable and source
installations can fetch them from the [ExPlEco model release](https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/models-v1).

Compare SHA-256 against the version of `models/pretrained_models.txt` shipped
with the application. The release includes the same digests in `SHA256SUMS.txt`.
Do not unpack individual models or replace their contents. Model packages
include executable Python code; only load packages from a trusted source.

## Credits and use

Original work: Alexander Gillert and collaborators in the DIG-IT! project,
University of Greifswald and Fraunhofer IGD. Distribution of these packages
with Root Detector does not assign a new licence to the trained weights.
Retain the accompanying copyright and third-party notices, including
Torchvision, in `LICENSE` and `THIRD_PARTY_NOTICES.md`.

- Detection: Peters, B. et al. (2023), [RootDetector, Scientific Reports](https://doi.org/10.1038/s41598-023-28400-x).
- Tracking: Gillert, A., Peters, B., Freiherr von Lukas, U., Kreyling, J. and
  Blume-Werry, G. (2023), [Tracking Growth and Decay of Plant Roots in Minirhizotron Images, WACV](https://doi.org/10.1109/WACV56688.2023.00369).

For reproducibility, record the application version, model names, input
provenance, thresholds, mask and sampling settings. Validate predictions on
the intended site and scanner. An automatic segmentation is not a reviewed
training annotation.
