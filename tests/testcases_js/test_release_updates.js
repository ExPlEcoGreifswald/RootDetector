const assert = require('assert')
const fs = require('fs')
const path = require('path')
const vm = require('vm')

const state = {}
const element = selector => {
    if(!state[selector]) state[selector] = {text: '', visible: false, href: undefined, disabled: false}
    const target = state[selector]
    return {
        modal: action => {target.modal = action; return element(selector)},
        text: value => {target.text = value; return element(selector)},
        hide: () => {target.visible = false; return element(selector)},
        show: () => {target.visible = true; return element(selector)},
        attr: (name, value) => {target[name] = value; return element(selector)},
        removeAttr: name => {delete target[name]; return element(selector)},
        prop: (name, value) => {target[name] = value; return element(selector)},
    }
}
global.$ = element
let updateResult = {status: 'current'}
let packageKind = 'installer'
const offline = {name: 'RootDetector-Windows-Setup.exe', size: 1553829081}
const online = {name: 'RootDetector-Windows-Online-Setup.exe', size: 90000000}
const portable = {name: 'RootDetector-Windows-portable.zip', size: 89854774}
const requests = []
global.RootSecurity = {
    request: async (url, method) => {
        requests.push([url, method])
        return url == '/api/version' ? {version: '0.1.0-rc.10', package: packageKind} : updateResult
    },
    error_message: error => error.message,
}
vm.runInThisContext(fs.readFileSync(path.resolve(__dirname, '../../frontend/roots/updates.js'), 'utf8'))

async function main(){
    await RootUpdates.open()
    assert.strictEqual(state['#updates-installed-version'].text, '0.1.0-rc.10')
    assert.strictEqual(state['#updates-downloads'].hidden, true)
    assert.deepStrictEqual(requests, [['/api/version', 'GET']])
    const prefix = 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/'
    const available = {status: 'available', version: '0.1.0', url: prefix + 'v0.1.0', downloads: [online, offline]}
    updateResult = available
    await RootUpdates.check()
    assert.deepStrictEqual(requests[1], ['/api/updates/check', 'POST'])
    assert.strictEqual(state['#updates-release-link'].visible, true)
    assert.strictEqual(state['#updates-release-link'].href, updateResult.url)
    assert.strictEqual(state['#updates-downloads'].hidden, false)
    assert.ok(state['#updates-options'].text.includes(online.name))
    assert.ok(state['#updates-options'].text.includes(offline.name))
    assert.ok(state['#updates-options'].text.includes('90.0 MB'))
    assert.ok(state['#updates-options'].text.includes('1.55 GB'))
    assert.match(state['#updates-transfer'].text, /downloads .* separately/)
    for(const downloads of [null, [], [null], [portable], [online, online], [{...online, size: -1}],
        [{...online, size: true}], [{...online, size: '90'}], [{...online, size: 2 ** 31}],
        [{...online, name:'<invalid>'}]]){
        updateResult = {...available, downloads}
        await RootUpdates.check()
        assert.strictEqual(state['#updates-release-link'].href, undefined)
        assert.strictEqual(state['#updates-downloads'].hidden, true)
    }
    for(const url of [
        'https://github.com/YohannesTesfay/Root-Detector/releases/tag/v0.1.0',
        'https://evil.example/update.exe', prefix + 'v0.1.1', prefix + 'v0.1.0?redirect',
        prefix + 'v0.1.0/asset.exe', prefix + 'models-v1', null,
    ]){
        updateResult = {...available, url}
        await RootUpdates.check()
        assert.strictEqual(state['#updates-release-link'].visible, false)
        assert.strictEqual(state['#updates-release-link'].href, undefined)
        assert.strictEqual(state['#updates-check-button'].disabled, false)
    }
    updateResult = {...available, version: '../other', url: prefix + '../other'}
    await RootUpdates.check()
    assert.strictEqual(state['#updates-release-link'].visible, false)
    updateResult = {...available, version: '0.1.0-rc.11', url: prefix + 'v0.1.0-rc.11', downloads: [offline]}
    await RootUpdates.check()
    assert.strictEqual(state['#updates-release-link'].href, updateResult.url)
    assert.match(state['#updates-transfer'].text, /Offline Setup includes/)
    assert.ok(!state['#updates-options'].text.includes(online.name))
    let finish
    updateResult = new Promise(resolve => {finish = resolve})
    const slowCheck = RootUpdates.check()
    packageKind = 'portable'
    await RootUpdates.open()
    finish(available)
    await slowCheck
    assert.strictEqual(state['#updates-release-link'].visible, false)
    updateResult = {...available, downloads: [portable]}
    await RootUpdates.check()
    assert.match(state['#updates-transfer'].text, /separate folder/)
    assert.ok(state['#updates-options'].text.includes(portable.name))
    assert.ok(state['#updates-options'].text.includes('89.9 MB'))
    assert.strictEqual(state['#updates-release-link'].href, updateResult.url)
    updateResult = {status: 'current'}
    await RootUpdates.check()
    assert.strictEqual(state['#updates-release-link'].visible, false)
    assert.strictEqual(state['#updates-downloads'].hidden, true)
    assert.strictEqual(state['#updates-options'].text, '')
    assert.ok(requests.every(([url]) => ['/api/version', '/api/updates/check'].includes(url)))
    console.log('Manual update display and release-link guard passed.')
}
main().catch(error => {console.error(error); process.exitCode = 1})
