from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def read(relative_path):
    return (ROOT / relative_path).read_text(encoding='utf-8')


def test_file_import_controls_are_fomantic_menu_links_with_disabled_guards():
    template = read('templates/roots/top_menu.html')
    pipeline = read('frontend/roots/pipeline.js')
    app = read('frontend/roots/app.js')
    styles = read('frontend/roots/styles.css')

    for control_id in [
        'load-input-images-button',
        'load-input-folder-button',
        'load-results-button',
        'load-exclude-masks-button',
    ]:
        assert 'id="{}"'.format(control_id) in template
    assert template.count('<a href="#" class="ui') >= 6
    assert "if(this.classList.contains('disabled')) return false" in template
    assert 'aria-disabled="true"' in template
    assert "attr('tabindex', run_disabled ? '-1' : '0')" in pipeline
    assert "keydown.rootdetector-menu" in app
    assert 'event.target !== event.currentTarget' in app
    assert 'id="file-import-menu"' in template
    assert 'id="results-input"' in template
    assert 'id="load-annotations-button"' not in template
    training_tab = read('templates/roots/training_tab.html')
    assert 'id="load-annotations-button"' in training_tab
    assert 'id="annotations-input"' in training_tab
    assert 'Import Reviewed Labels' in training_tab
    assert 'Restore Detection Results' in template
    assert 'Load images → Run Analysis' in template
    assert 'no second upload is needed' in template
    assert 'aria-expanded="false"' in template
    assert "$('#file-import-menu').dropdown({action: 'hide'})" in app
    assert "addClass('keyboard-open')" in app
    assert "focusout.rootdetector-files-menu" in app
    assert "keydown.rootdetector-files-menu" in app
    assert "mouseenter.rootdetector-files-menu mouseleave.rootdetector-files-menu" in app
    assert "find('.menu a.item:not(.disabled)').first().trigger('focus')" in app
    assert '#file-import-menu.keyboard-open > .menu' in styles


def test_optional_preparation_uses_original_pixel_bounds_and_separate_preview():
    menu = read('templates/roots/top_menu.html')
    detection_tab = read('templates/roots/detection_tab.html')
    modal = read('templates/roots/modals.html')
    scripts = read('templates/roots/scripts.html')
    preparation = read('frontend/roots/preparation.js')

    assert 'id="prepare-images-button"' not in menu
    assert 'id="load-prepared-images-button"' not in menu
    assert '<details class="ui segment" id="image-preparation-tools">' in detection_tab
    assert 'Advanced image preparation (optional)' in detection_tab
    assert 'Cropping is not required for ordinary detection' in detection_tab
    assert 'id="prepare-images-button"' in detection_tab
    assert 'id="load-prepared-images-button"' in detection_tab
    assert 'roots/preparation.js' in scripts
    assert 'id="preparation-preview"' in modal
    assert 'original pixels' in modal
    assert 'id="crop-left"' in modal and 'id="crop-width"' in modal
    assert 'RootSecurity.request(\'/api/preparation/apply\'' in preparation
    assert 'file.preparation = result.manifest' in preparation
    assert 'RootDetector-prepared-images.zip' in preparation


def test_narrow_top_menu_keeps_run_analysis_visible():
    styles = read('frontend/roots/styles.css')
    template = read('templates/roots/top_menu.html')

    assert 'class="ui container menu page-wide"' in template
    assert 'id="pipeline-run-button"' in template
    assert '@media (max-width: 480px)' in styles
    assert '.ui.menu.page-wide {' in styles
    assert 'flex-wrap: wrap;' in styles
    assert '.ui.menu.page-wide > #pipeline-run-button {' in styles
    assert 'flex: 1 0 100%;' in styles


def test_settings_actions_are_keyboard_focusable():
    template = read('templates/roots/modals.html')
    styles = read('frontend/roots/styles.css')

    assert 'aria-label="Close settings"' in template
    assert '<button type="button" class="ui negative button"' in template
    assert '<button type="button" class="ui positive right labeled icon button"' in template
    assert '</div>\n    <div class="actions">' in template
    assert '#settings-dialog > .content' in styles
    assert 'max-height: calc(100vh - 11rem)' in styles
    assert 'overflow-y: auto' in styles


def test_modal_close_icons_are_centered_in_their_buttons():
    template = read('templates/roots/modals.html')
    styles = read('frontend/roots/styles.css')

    assert 'aria-label="Close About"' in template
    assert 'aria-label="Close settings"' in template
    assert '#updates-dialog > .close.button,\n#settings-dialog > .close.button {' in styles
    assert 'align-items: center;' in styles
    assert 'justify-content: center;' in styles
    assert 'padding: 0;' in styles
    assert '#updates-dialog > .close.button,\n#settings-dialog > .close.button {' in styles
    assert '#updates-dialog > .close.button,\n#settings-dialog > .close.button {\n    top: 0.7rem;' in styles
    assert '#updates-dialog > .header,\n#settings-dialog > .header {' in styles
    assert '#updates-dialog > .actions {' in styles
    assert 'class="ui primary button" id="updates-check-button"' in template
    assert 'class="ui basic button" onclick="$(\'#updates-dialog\').modal(\'hide\')">Close' in template


def test_visible_app_name_has_spaces_without_renaming_compatibility_paths():
    page = read('templates/index.html')
    modals = read('templates/roots/modals.html')
    desktop = read('desktop_main.py')
    installer = read('packaging/windows/RootDetector.iss')

    assert '<title>Root Detector</title>' in page
    assert 'About Root Detector' in modals
    assert "            'Root Detector'," in desktop
    assert 'AppName=Root Detector' in installer
    assert 'Name: "{autoprograms}\\Root Detector"' in installer
    assert 'Name: "{autodesktop}\\Root Detector"' in installer
    assert 'DefaultDirName={localappdata}\\Programs\\RootDetector' in installer
    assert 'Filename: "{app}\\RootDetector.exe"' in installer


def test_training_can_be_closed_or_retried_after_interruption():
    template = read('templates/roots/modals.html')
    training = read('frontend/roots/training.js')
    training_tab = read('templates/roots/training_tab.html')

    assert 'id="retry-training-button"' in template
    assert 'id="close-training-button"' in template
    assert 'Training interrupted. You can retry' in training
    assert "run.state" in training
    assert "Math.min(Number(run.progress) * 100, 99)" in training
    assert "$('#training-new-modelname-field').hide()" in training
    assert '[INTERRUPTED - NOT SAVABLE]' in training
    assert '<button type="button" class="ui violet basic fluid button"' in training_tab
    assert 'for="training-learning-rate"' in training_tab
    assert 'for="training-number-of-epochs"' in training_tab


def test_pipeline_cancel_waits_for_backend_acknowledgement():
    template = read('templates/roots/modals.html')
    pipeline = read('frontend/roots/pipeline.js')

    assert 'class="ui red button" id="pipeline-cancel-button"' in template
    assert 'Cancelling analysis. Waiting for the active operation to stop safely' in pipeline
    assert "run.state == 'cancelling'" in pipeline


def test_large_batch_upload_is_resumable_and_errors_are_readable():
    template = read('templates/roots/modals.html')
    pipeline = read('frontend/roots/pipeline.js')
    file_input = read('frontend/roots/file_input.js')
    security = read('frontend/roots/security.js')
    styles = read('frontend/roots/styles.css')
    scripts = read('templates/roots/scripts.html')

    assert 'id="pipeline-diagnostics-button"' in template
    assert 'RootsFileInput.ensure_uploaded' in pipeline
    assert 'Already uploaded in this session.' in pipeline
    assert 'max_attempts: 3' in pipeline
    assert 'RootSecurity.is_transient_request_error(error)' in file_input
    assert 'status == 0' in security
    assert '[object Object]' not in pipeline
    assert 'responseJSON?.message' in security
    assert 'The connection to the local Root Detector process was interrupted.' in security
    assert 'report_client_error' in security
    assert 'overflow-wrap: anywhere' in styles
    assert 'max-width: calc(100vw - 1.75rem)' in styles
    assert 'href="roots/styles.css"' in scripts


def test_root_page_has_mixed_release_recovery_bootstrap():
    template = read('templates/index.html')
    security = read('frontend/roots/security.js')

    assert 'RootDetectorBoot.start()' in template
    assert 'Root Detector could not load its browser files.' in template
    assert 'Root Detector is not reachable.' in template
    assert 'This tab belongs to a different Root Detector version.' in template
    assert 'StartRootDetector.bat' in template
    assert "error?.code == 'asset_schema_mismatch'" in template
    assert "error?.status == 0" in template
    assert 'rootdetector-web-app-rc10-1' in security


def test_tracking_tab_explains_detection_only_runs():
    template = read('templates/roots/tracking_tab.html')
    pipeline = read('frontend/roots/pipeline.js')
    tracking = read('frontend/roots/tracking.js')

    assert 'No tracking pairs were found' in template
    assert 'same prefix before the date' in template
    assert 'Some observations were not paired' in template
    assert 'Same-day duplicates' in template
    assert 'plan_tracking_pairs(files)' in tracking
    assert "issue.code == 'duplicate_date'" in tracking
    assert 'Starting detection only; no valid tracking pairs were found.' in pipeline


def test_packaged_startup_failures_remain_actionable():
    startup = read('main.py')

    assert 'packaged_startup_error' in startup
    assert 'logs\\\\rootdetector.log' in startup
    assert 'raise SystemExit(exit_code)' in startup
    assert 'StartRootDetector.bat' in startup
    assert 'Online Setup' in startup and 'Offline Setup' in startup
    assert 'window or browser tab' in startup


def test_windows_workflow_uploads_only_the_full_portable_zip():
    workflow = read('.github/workflows/build.yml')

    assert 'actions/checkout@v5' in workflow
    assert 'actions/setup-python@v6' in workflow
    assert 'actions/upload-artifact@v6' in workflow
    assert 'Get-ChildItem tests/testcases_js/test_*.js' in workflow
    assert 'builds/RootDetector-Windows-portable.zip' in workflow
    assert 'builds/RootDetector-Windows-portable.sha256' in workflow
    assert 'path: builds/*.zip' not in workflow


def test_portable_build_contains_exact_provenance():
    build_script = read('build.py')

    assert "os.environ.get('GITHUB_SHA'" in build_script
    assert "os.environ.get('GITHUB_RUN_ID'" in build_script
    assert "build_dir+'/BUILD-INFO.txt'" in build_script


def test_portable_build_has_one_clearly_named_launcher():
    build_script = read('build.py')
    recovery_template = read('templates/index.html')

    assert "open(build_dir+'/StartRootDetector.bat'" in build_script
    assert "open(build_dir+'/main.bat'" not in build_script
    assert "launchers != {'StartRootDetector.bat'}" in build_script
    assert 'StartRootDetector.bat' in recovery_template


def test_training_help_is_user_facing_and_cli_alias_stays_technical():
    template = read('templates/roots/training_tab.html')
    technical_guide = read('TECHNICAL-GUIDE.md')

    assert '--lr' not in template
    assert '--lr' in technical_guide
