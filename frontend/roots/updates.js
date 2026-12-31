RootUpdates = class {
    static request_id = 0

    static reset_downloads(){
        $('#updates-release-link').hide().removeAttr('href')
        $('#updates-downloads').prop('hidden', true)
        $('#updates-options').text('')
        $('#updates-transfer').text('')
    }

    static async open(){
        const request = ++this.request_id
        const dialog = $('#updates-dialog')
        $('#updates-installed-version').text('Loading…')
        $('#updates-status').text('')
        this.reset_downloads()
        $('#updates-check-button').prop('disabled', true)
        dialog.modal('show')
        try {
            const info = await RootSecurity.request('/api/version', 'GET')
            if(request !== this.request_id) return
            const label = info.version ?? 'Unknown'
            const kind = info.package == 'source' ? ' (source checkout)' : ''
            $('#updates-installed-version').text(label + kind)
            this.installed = info.package === 'installer'
            $('#updates-check-button').prop('disabled', false)
        } catch(error) {
            if(request !== this.request_id) return
            $('#updates-installed-version').text('Unavailable')
            $('#updates-status').text(RootSecurity.error_message(error, 'Could not read this installation’s version.'))
        }
    }

    static show_downloads(downloads){
        const online = 'RootDetector-Windows-Online-Setup.exe'
        const offline = 'RootDetector-Windows-Setup.exe'
        const portable = 'RootDetector-Windows-portable.zip'
        const options = this.installed ? [online, offline] : [portable]
        const names = new Set()
        if(!Array.isArray(downloads) || !downloads.length || downloads.length > options.length)
            throw new Error('No compatible download was found.')
        const lines = downloads.map(item => {
            if(!item || !options.includes(item.name) || names.has(item.name)
                    || !Number.isSafeInteger(item.size) || item.size <= 0 || item.size >= 2 ** 31)
                throw new Error('The update package was not recognized.')
            names.add(item.name)
            const size = item.size >= 1e9 ? (item.size / 1e9).toFixed(2) + ' GB'
                : item.size >= 1e6 ? (item.size / 1e6).toFixed(1) + ' MB'
                : Math.ceil(item.size / 1e3) + ' KB'
            const type = item.name === online ? 'Online Setup' : item.name === offline ? 'Offline Setup' : 'Portable ZIP'
            return `${type} (${size})\n${item.name}`
        })
        let note = 'Extract the ZIP into a separate folder. First launch downloads the runtime and models.'
        if(names.has(online))
            note = 'Online Setup checks your existing runtime and reference models. It reuses compatible files and downloads any missing or changed components separately.'
        else if(names.has(offline))
            note = 'Offline Setup includes the runtime and all five reference models.'
        $('#updates-options').text(lines.join('\n\n'))
        $('#updates-transfer').text(note)
        $('#updates-downloads').prop('hidden', false)
    }

    static async check(){
        const request = ++this.request_id
        const button = $('#updates-check-button')
        button.prop('disabled', true)
        this.reset_downloads()
        $('#updates-status').text('Checking published releases…')
        try {
            const result = await RootSecurity.request('/api/updates/check', 'POST')
            if(request !== this.request_id) return
            if(result.status == 'available'){
                const prefix = 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/'
                const version = result.version
                if(typeof version !== 'string' || version.length > 64
                        || !/^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-rc\.[1-9][0-9]*)?$/.test(version)
                        || (result.url !== prefix + 'v' + version && result.url !== prefix + version))
                    throw new Error('The release link was not recognized.')
                this.show_downloads(result.downloads)
                $('#updates-status').text(`Version ${result.version} is available.`)
                $('#updates-release-link').attr('href', result.url).show()
            } else if(result.status == 'current') {
                $('#updates-status').text('No newer compatible release is published.')
            } else {
                $('#updates-status').text(result.message ?? 'The update check is unavailable. Try again later.')
            }
        } catch(error) {
            if(request !== this.request_id) return
            $('#updates-status').text(RootSecurity.error_message(error, 'The update check could not finish.'))
        } finally {
            if(request === this.request_id){
                button.prop('disabled', false)
                $('#updates-dialog').modal('refresh')
            }
        }
    }
}
