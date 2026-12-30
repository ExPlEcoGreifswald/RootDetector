

RootsSettings = class extends BaseSettings{

    static settings_keydown_handler = undefined
    static blocked_models = {}

    static async on_settings(){
        try {
            await this.load_settings()
        } catch(error) {
            $('body').toast({
                message:`Could not load settings: ${RootSecurity.error_message(error)}`,
                class:'error',
            })
            return
        }
        const $dialog = $('#settings-dialog')
        $dialog.modal({onApprove: _ => this.on_save_settings()}).modal('show')
        const dialog = $dialog[0]
        if(this.settings_keydown_handler)
            dialog.removeEventListener('keydown', this.settings_keydown_handler, true)
        this.settings_keydown_handler = event => {
            if(event.key != 'Tab')
                return
            const selector = [
                'button:not([disabled])',
                'input:not([type="hidden"]):not([disabled])',
                '.ui.dropdown[tabindex]:not(.disabled)',
                '[tabindex]:not([tabindex="-1"])',
            ].join(',')
            const focusable = [...new Set($dialog.find(selector).filter(':visible').get())]
            if(!focusable.length)
                return
            const current = focusable.indexOf(document.activeElement)
            const direction = event.shiftKey ? -1 : 1
            const next = current < 0
                ? 0
                : (current + direction + focusable.length) % focusable.length
            event.preventDefault()
            event.stopPropagation()
            focusable[next].focus()
        }
        dialog.addEventListener('keydown', this.settings_keydown_handler, true)
        setTimeout(() => $dialog.find('button.close')[0]?.focus(), 0)
    }

    //override
    static async load_settings(){
        const data = await super.load_settings();

        this.update_gpu_info(data);
        this.show_model_review(data)
    }

    static show_model_review(data){
        const warning = $('#settings-model-warning')
        const panel = $('#settings-model-review')
        const list = $('#settings-model-candidates').empty()
        const pending = data.pending_models ?? []
        const blocked = Object.entries(data.blocked_models ?? {})
        if(blocked.length && !Object.keys(this.blocked_models).length)
            $('body').toast({class: 'warning', message: 'A saved model needs review. Open Settings before processing.'})
        this.blocked_models = data.blocked_models ?? {}
        warning.toggle(!!blocked.length).text(blocked.length
            ? 'Not loaded: ' + blocked.map(([kind, name]) => kind + '/' + name).join(', ')
                + '. Review your local models or select a replacement, then save Settings.'
            : '')
        if(this.blocked_models.exclusion_mask)
            $('#settings-exclusionmask-model-field').show()
        panel.toggle(!!pending.length)
        for(const candidate of pending){
            const label = candidate.kind + '/' + candidate.filename
            const item = $('<div>').addClass('item').appendTo(list)
            $('<div>').text(label).appendTo(item)
            $('<code>').text('SHA-256: ' + candidate.sha256).appendTo(item)
            $('<button type="button" class="ui small basic button">Trust model…</button>')
                .on('click', () => this.review_model(candidate)).appendTo(item)
        }
    }

    static async review_model(candidate){
        try {
            const label = candidate.kind + '/' + candidate.filename
            const approved = await RootDialogs.confirm(
                'Model files can run code on this computer. Only trust a file you trained yourself '
                + 'or verified with its provider. Trust ' + label + ' with SHA-256 ' + candidate.sha256 + '?',
                {title: 'Trust this exact model?', confirmLabel: 'Trust model'}
            )
            if(!approved)
                return
            await RootSecurity.request('/api/models/trust', 'POST', {...candidate, trust: true})
            const data = await $.get('/settings')
            GLOBAL.available_models = data.available_models
            const suffix = /\.(pt\.zip|pt|pkl)$/
            const selected = candidate.filename.replace(suffix, '')
            const dropdown = {
                detection: '#settings-active-model',
                exclusion_mask: '#settings-exclusionmask-model',
                tracking: '#settings-tracking-model',
            }[candidate.kind]
            const control = $(dropdown)
            const current = control.dropdown('get value')
            this.update_model_selection_dropdown(
                data.available_models[candidate.kind],
                this.blocked_models[candidate.kind] == selected ? selected : current,
                control
            )
            this.show_model_review(data)
            $('body').toast({class: 'success', message: 'Model approved. Check your selections and save Settings.'})
        } catch(error) {
            $('body').toast({class: 'error', message: RootSecurity.error_message(error)})
        }
    }

    //override
    static update_settings_modal(models){
        super.update_settings_modal(models)

        const settings = GLOBAL.settings;
        $('#settings-exclusionmask-enable')
            .checkbox({onChange: _ => this.on_exmask_checkbox()})
            .checkbox(settings.exmask_enabled? 'check' : 'uncheck');
        $('#settings-too-many-roots-input')[0].value = settings.too_many_roots;
        $('#settings-tracking-exclusion-policy')
            .dropdown('set selected', settings.tracking_exclusion_policy ?? 'first');
        $('#settings-tracking-sampling-mode')
            .dropdown('set selected', settings.tracking_sampling_mode ?? 'legacy');
        if(models['exclusion_mask'])
            this.update_model_selection_dropdown(
                models['exclusion_mask'], settings.active_models['exclusion_mask'], $("#settings-exclusionmask-model")
            )
        if(models['tracking'])
            this.update_model_selection_dropdown(
                models['tracking'], settings.active_models['tracking'], $("#settings-tracking-model")
            )
    }


    //override
    static apply_settings_from_modal(){
        GLOBAL.settings.active_models['detection']      = $("#settings-active-model").dropdown('get value');
        GLOBAL.settings.active_models['exclusion_mask'] = $("#settings-exclusionmask-model").dropdown('get value');
        GLOBAL.settings.active_models['tracking']       = $("#settings-tracking-model").dropdown('get value');

        GLOBAL.settings.use_gpu
            = $('#settings-gpu-enable').checkbox('is checked')
        GLOBAL.settings.too_many_roots
            = Number($("#settings-too-many-roots-input")[0].value);
        GLOBAL.settings.tracking_exclusion_policy
            = $('#settings-tracking-exclusion-policy').dropdown('get value');
        GLOBAL.settings.tracking_sampling_mode
            = $('#settings-tracking-sampling-mode').dropdown('get value');
    }

    static on_exmask_checkbox(){
        var enabled = $('#settings-exclusionmask-enable').checkbox('is checked');
        GLOBAL.settings.exmask_enabled = enabled;
        $("#settings-exclusionmask-model-field").toggle(enabled)
    }

    static update_gpu_info(data){
        if(data['available_gpu']){
            $('#settings-no-gpu-warning').hide()
            $('#settings-gpu-available-box').show()
            $('#settings-gpu-name').text(data['available_gpu'])
        } else {
            $('#settings-no-gpu-warning')
                .text(data.device_status?.warning ?? 'GPU not available. CPU processing is supported.')
                .show()
            // Keep the control accessible so a saved GPU preference can be
            // explicitly changed to CPU after a driver/device becomes unavailable.
            $('#settings-gpu-available-box').show()
            $('#settings-gpu-name').text('Unavailable')
        }
        console.log(data.settings)
        $('#settings-gpu-enable').checkbox(!!data.settings['use_gpu']? 'check' : 'uncheck')
    }
}
