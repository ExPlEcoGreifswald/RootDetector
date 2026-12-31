# Root Detector

Root Detector helps researchers and students analyze minirhizotron root images. It can identify roots, calculate root and skeleton measurements, and compare images from different dates to visualize root growth and decay.

![Root Detector interface](images/screenshot.jpg)

## What You Can Do

- Detect roots in PNG, JPEG, TIFF, and TIF images.
- Create segmentation and skeleton images automatically.
- Compare consecutive observations of the same sample.
- Visualize unchanged roots, new growth, and decay.
- Review tracking results and make manual corrections when necessary.
- Export images, statistics, and tracking metadata as ZIP and CSV files.

## Install and Start on Windows

Start at [ExPlEco's official releases](https://github.com/ExPlEcoGreifswald/RootDetector/releases). These instructions describe the RC10 preview. If it is not published yet, follow the instructions for your version. The **Source code** archives and **models-v1** are not Windows apps.

- **Online Setup (recommended for updates):** run `RootDetector-Windows-Online-Setup.exe`. It reuses verified libraries and reference models already installed. On a new computer, choose **CPU only** for a smaller download or **NVIDIA GPU and CPU** for GPU support. Downloading GPU libraries for the first time can take longer than using Offline Setup.
- **Offline Setup:** run `RootDetector-Windows-Setup.exe` for a complete installation with all five reference models and CPU and NVIDIA GPU support. Choose this for offline computers or an unreliable connection.
- **Portable ZIP:** extract **all** of `RootDetector-Windows-portable.zip` into a writable folder and open `RootDetector.exe`. The first start needs internet access for the processing libraries and models. Keep the folder together.

If the desktop window cannot open, install the Microsoft Edge WebView2 Runtime or use **Root Detector (browser fallback)** from Start. For the portable ZIP, use `StartRootDetector.bat`. Keep the console open while using the browser. The older `main.bat` is no longer included.

After either installer finishes, open **Root Detector** from Start. Both work offline after setup. To use a compatible NVIDIA card, install GPU support and enable it in **Settings**. To add GPU support later, rerun Setup. If the GPU cannot start, select CPU explicitly.

When you download Detection or Tracking results from the application window, choose where to save the ZIP in the Windows Save dialog. The browser fallback uses your browser's usual download behavior. A preparation message means an archive is being assembled; it does **not** mean the file has been saved.

The Windows package is currently unsigned, so Windows may show a security warning. Only run an archive obtained from a release you trust. Developers who want to run or modify the source should use the [Technical Guide](TECHNICAL-GUIDE.md).

**Updating:** save your results and close Root Detector first. For RC8 or earlier, download the new package manually from ExPlEco. From RC9, choose **About → Check for updates** to find compatible ExPlEco releases. Nothing installs automatically. Run Setup again to keep settings and local models, or extract a new portable ZIP into a separate folder. Retain the old copy until your work is verified.

If you saved your own model under a reference model’s name, keep a separate copy before upgrading. Root Detector restores the official model and keeps any differing file as an inactive `.unverified` backup. See [model recovery](TECHNICAL-GUIDE.md#runtime-and-model-distribution) before using it again.

Only use model files from a trusted source: model packages can contain executable code. Images and result archives are data and should be imported through the app, not copied into its models folder.

## Prepare Your Images

Most supported images can be loaded directly; cropping is optional. If a scan needs a smaller region, open **Detection → Advanced image preparation (optional) → Prepare / Crop Images** before analysis. Inspect the preview, enter crop bounds in original-image pixels, and choose **Apply crop to new copy** for individual review or **Apply same crop to batch** for equally sized scans. Batch mode skips incompatible or failed images, reports them, and can stop after the current image. Cropping preserves pixel values and scale; it does not resize or align scans. Keep the untouched originals and confirm that each date shows the same physical location before using batch mode.

Use **Import prepared copies** immediately, or download the prepared ZIP and later choose **Detection → Advanced image preparation (optional) → Load Prepared Images**. Keep the manifest with the images: it records their original names, hashes, and crop bounds and accompanies result exports. When loading annotations or exclusion masks, matching original-size masks can be cropped to the same bounds after your explicit confirmation; already-cropped masks must match the prepared image dimensions. Cropping does not make an annotation a reviewed training label.

The built-in preparation path currently supports single-page 8-bit RGB/grayscale PNG, JPEG, and TIFF sources up to 64 MiB and 16 million decoded pixels. The resulting crop must be at least 1280 × 1280 pixels for the released detection model; smaller crops cause its patch-stitching code to fail. Larger, multi-page, rotated, or higher-bit-depth scans need external preparation; this limit is separate from the normal upload limit. A larger upload setting alone does not make a large scan safe to crop in the app.

Tracking depends on filenames that identify both the sample and observation date. Keep the sample portion identical and include a supported date separated by underscores:

```text
Sample_A_17.10.18_image.tiff
Sample_A_13.11.18_image.tiff
```

Supported date forms include `DD.MM.YY`, `DD.MM.YYYY`, and `YYYY.MM.DD`. Root Detector groups matching samples, sorts them by date, and proposes consecutive tracking pairs.

## Run an Analysis

1. Select **Files → Load Input Images** or **Load Input Folder**.
2. Confirm that all images appear in the Detection tab.
3. Open the Tracking tab and check the proposed image pairs.
4. Open **Settings** if you need to choose the WM or beech model, enable an exclusion-mask model, change the root threshold, or select tracking point sampling.
5. Select **Run Analysis** once.
6. Wait for the progress window to reach 100%. Detection runs for every image, followed by tracking for every valid pair.

One failed image no longer stops unrelated images. The summary identifies completed, failed, skipped, or review-required items. Use **Retry failed** after correcting a recoverable problem.

Input preparation is resumable while the application remains open. If a local upload is interrupted, Root Detector retries it up to two times and keeps already accepted files ready for the next **Run Analysis** attempt. The progress window labels upload separately from detection and tracking.

## Review and Export Results

The Detection tab provides root segmentation and skeleton overlays. The Tracking tab shows turnover results:

- White: root present at both dates.
- Green: new root growth.
- Pink/red: root decay.
- Red mask: excluded material such as tape.

Use **Download All** in the relevant tab before closing the application. Detection ZIP names include their preparation time (UTC); tracking uses `RootDetector-tracking-results.zip`. Verify that your saved ZIP exists and opens. If the save fails, choose **Files → Download Last Detection ZIP** to download the prepared copy again without repeating analysis, even after restarting. Check the timestamp and any **Previous image selection** warning before using it. The app keeps its latest prepared copy until a replacement is ready and the old copy is no longer being transferred. This does not remove saved downloads or archives made by older versions.

ZIPs keep their per-image folders and statistics files. A failed tracking rerun is not exported as if it were successful; a pair marked for review remains available for inspection and export. The working cache and run history are temporary and are cleared when a new image set is loaded or the application restarts.

For repeat tests of a tracking pair, choose **Settings → Tracking point sampling → Seeded sampling** before analysis. The default **Original sampling** preserves earlier behavior and may produce different turnover counts on repeated runs. Seeded sampling repeats point selection for identical images, segmentations, models, and settings, but does not guarantee identical results across CPU and GPU. Also in Settings, the default exclusion-mask policy uses the first observation; optional policies use the second, either, or both observations. **Either** and **Both** require a mask for each observation if one is present. These choices can change turnover counts, so identify them in comparisons and visually and ecologically review results. Download each variant before changing settings: the app displays only the latest result for a pair. Tracking ZIPs have distinct names and record the selected result ID, policy, and matcher provenance.

## Train a Model (Optional)

Training is separate from ordinary analysis. You do not need to review or label every image you analyze. For training, prepare a smaller, representative set of original images with matching PNG masks that a person has independently checked and corrected where needed. Load the originals, open **Training → Import Reviewed Labels**, and select those masks. Confirm their review in the Training tab before **Start Training** becomes available. Automatically produced detection masks—including masks in a results ZIP—are predictions, not verified training labels. To reopen an earlier prediction for inspection, use **Files → Restore Detection Results**; this does not add a training label. Keep different tubes/sites and dates out of the evaluation set so you can test the new model on genuinely unseen images.

### Models from earlier installations

Your own models remain on disk. A model file can run code. In **Settings → Review local models**, approve only models you trained or verified with their provider. Check the SHA-256 fingerprint, choose **Trust model**, select the model and save Settings. If you're unsure, select a supplied model instead. You do not need to approve the five supplied models.

## Common Problems

- **The installed app won't start:** check free disk space. To replace missing or damaged libraries or models, close Root Detector and rerun Online Setup with an internet connection or use Offline Setup.
- **Portable startup is slow or stops:** check free space and access to GitHub and PyTorch downloads. Try `StartRootDetector.bat` for details. Completed verified files are reused.
- **An image is rejected:** use PNG, JPEG, TIFF, or TIF and ensure the file is not damaged.
- **An image exceeds the upload limit:** the default is 256 MiB per file. Ask a maintainer to adjust the local limit after checking available memory and the image's dimensions; the [Technical Guide](TECHNICAL-GUIDE.md) explains how.
- **No tracking pair appears:** verify that at least two filenames share the same sample name and contain supported dates.
- **Tracking says “too many roots”:** this safety limit prevents excessive memory use. Use a suitable lower-root pair for tracking; raise the threshold only for a deliberate expert run on adequately resourced hardware.
- **Tracking requires review:** too few reliable automatic matches were found. Inspect or correct the pair manually.
- **An error needs technical help:** choose **Download diagnostics** in the analysis window. The ZIP excludes input images, results, and environment variables. Its logs can contain research filenames and technical paths, so review it before sharing.

## Data and Privacy

Root Detector processes images on your computer and does not upload them to a cloud service.

**Offline Setup** includes the processing libraries and all five reference models. **Online Setup** reuses verified components and downloads any that are missing or need replacing. The **portable ZIP** downloads missing components when you start the app. All versions contact GitHub Releases when you choose **Check for updates**.

## Further Documentation

- [Technical Guide](TECHNICAL-GUIDE.md) — architecture, development, testing, API, and Windows release process.
- [Scientific and user guide](AI%20Analysis%20of%20Minirhizotron%20Imagery%20Using%20RootDetector.pdf).

## License and Citation

Root Detector source is distributed under the [MIT License](LICENSE). See [reference models](MODELS.md) and [third-party notices](THIRD_PARTY_NOTICES.md) for accompanying components.

For root detection, cite Peters, B. et al., “As good as but much more efficient and reproducible than human experts in detecting plant roots in minirhizotron images: The Convolutional Neural Network RootDetector,” *Scientific Reports* (2023), [doi:10.1038/s41598-023-28400-x](https://doi.org/10.1038/s41598-023-28400-x).

For root tracking, cite Gillert, A. et al., “Tracking Growth and Decay of Plant Roots in Minirhizotron Images,” *WACV* (2023), [doi:10.1109/WACV56688.2023.00369](https://doi.org/10.1109/WACV56688.2023.00369).
