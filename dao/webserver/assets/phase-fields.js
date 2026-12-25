// Controls shared by top-level heating fields and schema-based device cards.
const lines = ['L1', 'L2', 'L3']

function element(tag, classes = '', text = '') {
    const node = document.createElement(tag)
    node.className = classes
    node.textContent = text
    return node
}

function select(label, options, value) {
    const node = element('select', 'form-control')
    node.setAttribute('aria-label', label)
    for (const [key, title] of options) node.add(new Option(title, key))
    node.value = value
    return node
}

function number(label, value, max) {
    const input = element('input', 'form-control')
    input.setAttribute('aria-label', label)
    input.type = 'number'
    input.step = 'any'
    input.min = '0'
    input.max = String(max)
    input.value = value
    return input
}

function field(title, control, help, text, hint) {
    const row = element('div', 'mb-2')
    const heading = element('div', 'config-schema-heading fw-semibold mb-1')
    heading.append(element('span', '', title))
    row.append(heading)
    if (text) help(heading, row, {'x-help': text}, title)
    row.append(control)
    if (hint) row.append(element('div', 'form-text', hint))
    return row
}

function choices(label, items, selected, change) {
    const group = element('div', 'd-flex flex-wrap gap-2')
    group.setAttribute('role', 'group')
    group.setAttribute('aria-label', label)
    const buttons = items.map(([key, text]) => {
        const button = element('button', '', text)
        button.type = 'button'
        button.addEventListener('click', () => {
            const parent = group.parentElement
            update(key)
            change(key)
            // A measurement choice may rebuild its buttons before change bubbles.
            const target = group.isConnected || !parent ? group : parent
            target.dispatchEvent(new Event('change', {bubbles: true}))
        })
        group.append(button)
        return [key, button]
    })
    function update(value) {
        for (const [key, button] of buttons) {
            button.className = key === value ? 'btn btn-sm btn-solid theme-primary' : 'btn btn-sm btn-outline theme-secondary'
            button.setAttribute('aria-pressed', String(key === value))
        }
    }
    update(selected)
    return {group, update}
}

function connection(root, initial, help) {
    const original = initial?.phases || []
    let count = original.length
    let single = original[0] || 'L1'
    const pairs = [['L1','L2'], ['L2','L3'], ['L1','L3']]
    const pair = select('Grid phase pair', pairs.map(p => [p.join(), p.join(' + ')]),
        (pairs.find(p => p.every(x => original.includes(x))) || pairs[0]).join())
    const wiring = select('Connection type', [
        ['line_to_neutral', 'Two phase-to-neutral loads (230 V each)'],
        ['line_to_line', 'One line-to-line load (400 V)'],
    ], initial?.connection || 'line_to_neutral')
    const factor = number('Power factor', initial?.power_factor ?? 1, 1)
    const custom = element('input', 'form-check-input')
    custom.type = 'checkbox'
    custom.checked = Boolean(initial?.power_fractions)
    custom.setAttribute('aria-label', 'Fixed power distribution')
    const shares = Object.fromEntries(lines.map(p => {
        const fraction = initial?.power_fractions?.[original.indexOf(p)]
        return [p, number(p + ' share (%)', fraction == null ? '' : fraction * 100, 100)]
    }))
    const mode = choices('Device connection', [[0, 'Not set'], [1, 'Single phase'], [3, 'Three phases']], count, setCount)
    const phase = choices('Grid phase', lines.map(p => [p, p]), single, p => { single = p })
    const active = element('div', 'mt-2')
    const advanced = element('details', 'mt-2 phase-advanced')
    const summary = element('summary', 'btn btn-sm btn-outline theme-secondary d-inline-flex align-items-center mb-2')
    const arrow = element('i', 'bi bi-chevron-right')
    arrow.setAttribute('aria-hidden', 'true')
    summary.append(arrow, element('span', '', 'Advanced'))
    const indicator = element('small', 'form-text ms-2')
    summary.append(indicator)
    advanced.append(summary)
    const two = element('input', 'form-check-input')
    two.type = 'checkbox'
    two.setAttribute('aria-label', 'Use two grid phases')
    const extra = element('div')
    const distribution = element('div')
    const weights = element('div', 'd-flex gap-2')
    const weightsRow = field('Fixed power distribution', custom, help,
        'Planning assumes equal shares by default. Only specify percentages when the split is known and constant. A multi-phase total meter needs an explicit split.')
    const factorRow = field('Power factor', factor, help,
        'Power factor is active power (kW) divided by apparent power (kVA). A lower factor means more current at the same voltage and active power. At 230 V on one phase, 2,300 W draws 10 A at 1.00 or 11.1 A at 0.90.',
        'Default 1. Use a measured or manufacturer-specified value when known.')
    const twoFields = element('div')
    twoFields.append(field('Grid phase pair', pair), field('Connection type', wiring, help,
        'Two phase-to-neutral loads can have different power shares. One line-to-line load draws the same current magnitude on both phases.'))
    advanced.append(field('Use two grid phases', two, help,
        'Only for two distinct grid phases. Two circuits on the same phase count as a single phase.'), extra)
    root.append(mode.group, active, advanced)
    let previous = count === 2 ? 0 : count
    function setCount(next) {
        if (next === 2) previous = count
        count = next
        mode.update(count)
        render()
    }
    function phases() {
        const chosen = count === 3 ? lines : count === 2 ? pair.value.split(',') : count ? [single] : []
        // Preserve the phase order and the matching fractions of existing configurations.
        return chosen.length === original.length && chosen.every(p => original.includes(p)) ? original : chosen
    }
    const lineLoad = () => count === 2 && wiring.value === 'line_to_line'
    function render() {
        two.checked = count === 2
        active.replaceChildren()
        if (count === 1) active.append(phase.group)
        if (count === 2) active.append(element('strong', '', pair.value.split(',').join(' + ') + ' · ' + (lineLoad() ? '400 V' : '2 × 230 V')))
        if (count === 3) active.append(element('span', '', 'L1 + L2 + L3'))
        extra.replaceChildren()
        if (count === 2) extra.append(twoFields)
        if (count) extra.append(factorRow)
        if (count > 1 && !lineLoad()) {
            extra.append(distribution)
            distribution.replaceChildren(weightsRow)
            if (custom.checked) {
                weights.replaceChildren(...phases().map(p => field(p + ' (%)', shares[p])))
                distribution.append(weights, element('div', 'form-text', 'Positive shares must add up to 100%.'))
            }
        }
    }
    function markAdvanced() {
        indicator.textContent = count && (count === 2 || Number(factor.value) !== 1 || (count > 1 && custom.checked))
            ? 'Custom' : ''
    }
    root.addEventListener('input', markAdvanced)
    root.addEventListener('change', markAdvanced)
    markAdvanced()
    two.addEventListener('change', () => setCount(two.checked ? 2 : previous))
    for (const input of [wiring, pair, custom]) input.addEventListener('change', render)
    render()
    root.phaseState = () => ({
        phases: phases(),
        total: count === 1 || (count > 1 && !lineLoad() && custom.checked),
    })
    root.readPhase = () => {
        if (!count) return null
        const result = {phases: phases()}
        if (lineLoad() || initial?.connection != null) result.connection = lineLoad() ? 'line_to_line' : 'line_to_neutral'
        const pf = Number(factor.value)
        if (!(pf > 0 && pf <= 1)) throw new Error('Power factor must be greater than 0 and at most 1.')
        if (pf !== 1 || initial?.power_factor != null) result.power_factor = pf
        if (!lineLoad() && custom.checked && count > 1) {
            const values = result.phases.map(p => Number(shares[p].value) / 100)
            if (values.some(x => !(x > 0)) || Math.abs(values.reduce((a,b) => a+b, 0) - 1) > 1e-9) {
                throw new Error('Set positive power shares totalling 100% under Advanced.')
            }
            result.power_fractions = values
        } else if (count === 1 && original.length === 1 && initial.power_fractions) {
            result.power_fractions = initial.power_fractions
        }
        return result
    }
}

function measurement(root, initial, help, sensor, charger, grid = false) {
    let mode = initial?.total != null ? 'total' : initial?.per_phase ? 'per_phase' : 'off'
    let state = {phases: lines, total: !grid && (!charger || mode === 'total')}
    let conflict = ''
    const controls = element('div')
    const content = element('div', 'mt-2')
    const channels = new Map()
    function channel(key) {
        if (channels.has(key)) return channels.get(key)
        const value = key === 'total' ? initial?.total : initial?.per_phase?.[key]
        const label = key === 'total' ? 'Total AC measurement' : (charger ? 'Terminal ' : 'Grid ') + key
        const kind = select(label, [['single', 'One sensor'], ['pair', 'Separate import and export']],
            value?.entity_import ? 'pair' : 'single')
        function picker(name, id) {
            const control = sensor(id || '')
            const input = control.querySelector('input')
            input.setAttribute('aria-label', label + ' ' + name)
            input.placeholder = name
            return {control, read: () => input.value.trim()}
        }
        const one = picker('Sensor', typeof value === 'string' ? value : '')
        const incoming = picker('Import sensor', value?.entity_import)
        const outgoing = picker('Export sensor', value?.entity_export)
        const inputs = element('div', 'vstack gap-1 mt-1')
        const container = field(label, kind)
        container.append(inputs)
        const show = () => inputs.replaceChildren(...(kind.value === 'pair'
            ? [incoming.control, outgoing.control] : [one.control]))
        kind.addEventListener('change', show)
        show()
        const read = () => {
            if (kind.value === 'single') return one.read() || null
            const a = incoming.read(), b = outgoing.read()
            if (!a && !b) return null
            if (!a || !b || a === b) throw new Error(label + ' needs two different directional sensors.')
            return {entity_import: a, entity_export: b}
        }
        const hasInput = () => kind.value === 'single' ? one.read() : incoming.read() || outgoing.read()
        channels.set(key, {container, read, hasInput})
        return channels.get(key)
    }
    // Keep channel drafts by physical phase. Never silently move a reading
    // when the user changes a phase pair or switches to a different phase.
    let confirmed = null
    let lastState
    function render() {
        const {phases, total} = state
        const options = [['off', grid ? 'Off' : 'Not set']]
        if (total) options.push(['total', 'Total'])
        if (phases.length > 1) options.push(['per_phase', grid ? 'Use grid history' : charger ? 'Per terminal' : 'Per phase'])
        const savedSingle = phases.length === 1 && mode === 'per_phase'
            && Object.keys(initial?.per_phase || {}).length === 1 && initial.per_phase[phases[0]]
        const selected = savedSingle ? 'total' : mode
        const selector = choices('Measurements', options, selected, next => {
            if (!(savedSingle && next === 'total')) mode = next
            confirmed = phases.join()
            render()
            controls.querySelector('[aria-pressed="true"]')?.focus()
        })
        controls.replaceChildren(selector.group)
        content.replaceChildren()
        conflict = ''
        if (mode === 'off') return
        const removed = mode === 'per_phase' && lines.some(p =>
            !phases.includes(p) && (initial?.per_phase?.[p] || channels.get(p)?.hasInput()))
        const changedTotal = mode === 'total' && confirmed !== null
            && confirmed !== phases.join() && (initial?.total || channels.get('total')?.hasInput())
        if (changedTotal || !options.some(([key]) => key === selected) || (removed && confirmed !== phases.join())) {
            conflict = 'The previous measurement does not match these phases. Restore the connection or choose a measurement option to replace it.'
            content.append(element('div', 'form-text fg-danger', conflict))
            return
        }
        const hint = state.gridPhase ? 'AC measurement on grid ' + state.gridPhase + ' (charger terminal L1).'
            : grid ? 'Use signed power (positive import, negative export) or separate import and export sensors. Leave unmeasured phases blank.'
            : mode === 'total'
            ? charger ? 'Existing total only. Charger phase history requires measurements per terminal.'
                : phases.length === 1 ? 'Total AC measurement on ' + phases[0] + '.' : 'Uses the configured fixed power shares.'
            : charger ? 'Use local charger terminal numbers. DAO maps them to grid phases.'
                : 'Leave unmeasured phases blank. Missing readings are not zero.'
        content.append(element('div', 'form-text mb-2', hint))
        for (const key of mode === 'total' ? ['total'] : phases) content.append(channel(key).container)
    }
    root.append(controls, content)
    root.hasLegacyTotal = Boolean(initial?.total)
    root.hasMeasurement = () => mode !== 'off'
    root.setConnection = next => {
        const signature = JSON.stringify(next)
        if (lastState === signature) return
        // A shared boiler can inherit the heat pump connection. Do not
        // invalidate a saved measurement solely because no local mapping exists.
        if (lastState === undefined && !next.phases.length && mode !== 'off') {
            lastState = signature
            return
        }
        if (lastState === undefined && mode !== 'off') confirmed = next.phases.join()
        lastState = signature
        state = next
        render()
    }
    render()
    root.readPhase = () => {
        if (conflict) throw new Error(conflict)
        if (mode === 'off') return null
        if (mode === 'total') {
            const total = channel('total').read()
            if (!total) throw new Error('Choose a total measurement or select Not set.')
            return {total}
        }
        const per_phase = {}
        for (const p of state.phases) {
            const signal = channel(p).read()
            if (signal) per_phase[p] = signal
        }
        if (!Object.keys(per_phase).length) throw new Error('Choose at least one measurement or turn measurements off.')
        const ids = Object.values(per_phase).flatMap(signal => typeof signal === 'string' ? [signal] : Object.values(signal))
        if (new Set(ids).size !== ids.length) throw new Error('Use different sensors for each phase and direction.')
        return {per_phase}
    }
}

// All current tuples use physical grid order. Zero is valid for an unused
// grid phase, but charger groups require three strictly positive limits.
function currents(title, initial, group = false) {
    const row = element('div', 'phase-currents')
    const inputs = lines.map((p, index) => {
        const input = number(title + ' ' + p + ' (A)', initial?.[index] ?? '', 1000)
        row.append(field(p + ' (A)', input))
        return input
    })
    return {
        row,
        read: () => inputs.map((input, index) => {
            const value = Number(input.value)
            if (input.value === '' || !Number.isFinite(value) || value > 1000 || value < 0 || (group && value === 0)) {
                throw new Error(title + ' ' + lines[index] + (group
                    ? ' must be above 0 and at most 1000 A.' : ' must be between 0 and 1000 A.'))
            }
            return value
        }),
    }
}

function gridLimits(root, initial, help) {
    const enabled = element('input', 'form-check-input')
    enabled.type = 'checkbox'
    enabled.checked = Boolean(initial)
    enabled.setAttribute('aria-label', 'Use phase limits')
    const maximum = currents('Maximum', initial?.max_current_per_phase)
    const reserve = currents('Reserve', initial?.reserve_current_per_phase ?? [0, 0, 0])
    const panel = element('div')
    const available = element('div', 'form-text')
    panel.append(field('Maximum current', maximum.row, help,
        'Enter the nominal limit for each physical grid phase. For a single-phase supply, set the other phases to zero. The total grid power limit still applies.'),
        field('Reserve current', reserve.row, help,
            'Reserve headroom for unplanned loads and forecast errors. DAO subtracts it from each limit in both directions. This is a planning estimate, not real-time protection.'), available)
    panel.append(element('div', 'form-text',
        'Without a usable phase history, reserve current for household loads missing from the phase balance.'))
    const auto = element('input', 'form-check-input')
    auto.type = 'checkbox'
    auto.checked = Boolean(initial?.auto_max_power)
    root.linkPower = input => {
        if (!input) return
        const label = element('label', 'd-flex align-items-center gap-2 mt-2')
        label.append(auto, element('span', '', 'Calculate max power from phase limits (230 V)'))
        panel.append(label)
        // Keep the named manual input intact for submission and for switching back.
        const preview = element('input', 'form-control')
        preview.readOnly = true
        preview.setAttribute('aria-label', 'Calculated max power (kW)')
        input.after(preview)
        const refresh = () => {
            const active = enabled.checked && auto.checked
            input.hidden = active
            preview.hidden = !active
            if (!active) return
            try {
                preview.value = Number((maximum.read().reduce((a, b) => a + b, 0) * 0.23).toFixed(6))
            } catch {
                preview.value = ''
            }
        }
        root.addEventListener('input', refresh)
        root.addEventListener('change', refresh)
        refresh()
    }
    const toggle = element('label', 'd-inline-flex align-items-center gap-2 mb-2')
    toggle.append(enabled, element('span', '', 'Use phase limits'))
    const body = element('div')
    root.append(toggle, body)
    const show = () => body.replaceChildren(...(enabled.checked ? [panel] : []))
    enabled.addEventListener('change', show)
    show()
    root.limitsEnabled = () => enabled.checked
    root.readPhase = () => {
        available.textContent = ''
        if (!enabled.checked) return null
        const max = maximum.read()
        const margin = reserve.read()
        const remaining = max.map((value, i) => {
            if (margin[i] > value) throw new Error('Reserve exceeds the limit on ' + lines[i] + '.')
            return lines[i] + ' ' + Number((value - margin[i]).toFixed(6)) + ' A'
        })
        available.textContent = 'Available after reserve · ' + remaining.join(' · ')
        const result = {max_current_per_phase: max}
        if (auto.checked && !max.some(Boolean)) throw new Error('Enter a positive current on at least one phase.')
        if (auto.checked || initial?.auto_max_power) result.auto_max_power = auto.checked
        if (initial?.reserve_current_per_phase || margin.some(Boolean)) result.reserve_current_per_phase = margin
        return result
    }
}

// Compare both sides of a clock change. A repeated or skipped wall time
// needs an explicit offset. Never use the browser's local time zone.
function installationOffset(local, zone) {
    if (!local || !zone) return ''
    const wall = Date.parse(local + 'Z')
    if (!Number.isFinite(wall)) return ''
    try {
        const format = new Intl.DateTimeFormat('en-GB', {
            timeZone: zone, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric',
            hour: 'numeric', minute: 'numeric', second: 'numeric',
        })
        const delta = t => {
            const parts = Object.fromEntries(format.formatToParts(t).map(p => [p.type, Number(p.value)]))
            return Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second) - t
        }
        const offsets = new Set([delta(wall - 86400000), delta(wall + 86400000)])
        const valid = [...offsets].filter(ms => delta(wall - ms) === ms)
        if (valid.length !== 1) return ''
        const minutes = Math.abs(valid[0]) / 60000
        const pad = n => String(n).padStart(2, '0')
        return (valid[0] < 0 ? '-' : '+') + pad(Math.floor(minutes / 60)) + ':' + pad(minutes % 60)
    } catch {
        return ''
    }
}

// Preserve the offset at the original instant. Never infer the installation
// time zone from the computer that happens to be editing the form.
function historyStart(initial, help) {
    const raw = initial == null ? '' : String(initial)
    const parts = raw.match(/^([0-9-]+)[T ](\d\d:\d\d(?::\d\d)?)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$/i)
    const date = element('input', 'form-control')
    date.type = 'datetime-local'
    date.step = '1'
    date.setAttribute('aria-label', 'History start')
    date.value = parts ? parts[1] + 'T' + parts[2] : ''
    const offset = element('input', 'form-control')
    offset.setAttribute('aria-label', 'UTC offset')
    offset.value = parts ? parts[3].replace(/^z$/i, '+00:00') : ''
    const originalDate = date.value, originalOffset = offset.value
    const box = element('div')
    const controls = element('div', 'd-flex gap-2 align-items-center')
    const calculate = element('button', 'btn btn-sm btn-outline theme-secondary text-nowrap')
    calculate.type = 'button'
    calculate.disabled = !date.value
    const icon = element('i', 'bi bi-arrow-clockwise me-1')
    icon.setAttribute('aria-hidden', 'true')
    calculate.append(icon, element('span', '', 'Calculate offset'))
    controls.append(offset, calculate)
    const hint = element('div', 'form-text')
    const presets = element('datalist')
    presets.id = 'grid-history-offsets'
    for (let hour = -12; hour <= 14; hour++) {
        const value = (hour < 0 ? '-' : '+') + String(Math.abs(hour)).padStart(2, '0') + ':00'
        presets.append(new Option(value, value))
    }
    offset.setAttribute('list', presets.id)
    box.append(controls, presets, hint)
    hint.setAttribute('role', 'status')
    let zone, revision = 0, pending
    const homeAssistantZone = async () => {
        const url = document.getElementById('config-form')?.dataset.haTimeZoneUrl
        if (!url) return ''
        try {
            const response = await fetch(url, {headers: {Accept: 'application/json'}})
            if (!response.ok) return ''
            const data = await response.json()
            return typeof data.time_zone === 'string' ? data.time_zone.trim() : ''
        } catch {
            return ''
        }
    }
    const compute = async () => {
        const local = date.value
        if (!local) return
        const current = ++revision
        const configured = zone?.value.trim()
        let effective = configured
        if (!configured) {
            hint.textContent = 'Checking Home Assistant time zone…'
            pending ??= homeAssistantZone().finally(() => { pending = undefined })
            effective = await pending
            // A late response must not replace a manual edit or a newer calculation.
            if (current !== revision || local !== date.value) return
        }
        const result = installationOffset(local, effective)
        if (!effective) {
            hint.textContent = 'No time zone available. Set the DAO time zone or enter the UTC offset manually.'
        } else if (!result) {
            hint.textContent = 'Check the time zone and date. For a skipped or repeated hour, enter the UTC offset manually.'
        } else {
            offset.value = result
            hint.textContent = (configured ? 'DAO time zone: ' : 'Home Assistant time zone: ') + effective
        }
        offset.dispatchEvent(new Event('change', {bubbles: true}))
    }
    calculate.addEventListener('click', compute)
    offset.addEventListener('input', () => {
        revision++
        hint.textContent = ''
    })
    const changed = () => {
        revision++
        calculate.disabled = !date.value
        hint.textContent = ''
        if (!date.value) return
        if (!offset.value) void compute()
        else hint.textContent = 'Offset unchanged. Choose Calculate offset to update it.'
    }
    date.addEventListener('input', changed)
    const linkZone = input => {
        zone = input
        zone?.addEventListener('input', changed)
    }
    const row = element('div', 'd-flex flex-wrap gap-2')
    row.append(field('History start (optional)', date, help,
        'Exclude earlier history after changes to wiring or metering. DAO uses complete hours only. Clear the date to remove the cutoff.'),
        field('UTC offset', box, help, 'Calculate the UTC offset for the selected date using the DAO or Home Assistant time zone, or enter it manually.'))
    if (raw && !originalDate) row.append(element('div', 'form-text', 'Retained until replaced: ' + raw))
    return {row, linkZone, read() {
        if (date.value === originalDate && offset.value === originalOffset) return initial
        if (!date.value) return undefined
        if (!/^[+-](?:[01]\d|2[0-3]):[0-5]\d$/.test(offset.value.trim())) {
            throw new Error(hint.textContent || 'Enter the UTC offset for the history start, e.g. +01:00.')
        }
        return date.value + offset.value.trim()
    }}
}

function gridHistory(root, initial, help, sensor) {
    const meter = element('div')
    measurement(meter, initial, help, sensor, false, true)
    const start = historyStart(initial?.history_start, help)
    const note = element('div', 'form-text fg-warning')
    const body = element('div')
    root.append(meter, body, note)
    const refresh = () => body.replaceChildren(...(meter.hasMeasurement() ? [start.row] : []))
    meter.addEventListener('change', refresh)
    refresh()
    root.linkZone = start.linkZone
    root.linkLimits = limits => {
        const update = () => {
            note.textContent = meter.hasMeasurement() && !limits.limitsEnabled()
                ? 'Enable phase limits to use grid history in planning.' : ''
        }
        limits.addEventListener('change', update)
        meter.addEventListener('change', update)
        update()
    }
    root.readPhase = () => {
        const result = meter.readPhase()
        if (!result) return null
        const since = start.read()
        if (since != null) result.history_start = since
        return result
    }
}

function chargerMapping(root, initial) {
    const orders = ['123', '231', '312', '132', '213', '321'].map(order => [...order].map(n => 'L' + n))
    let single = initial?.length === 1
    root.startedSingle = single
    let gridPhase = initial?.[0] ?? 'L1'
    const grid = choices('Grid phase', lines.map(p => [p, p]), gridPhase, next => { gridPhase = next })
    const mapping = select('Grid phases at charger terminals L1, L2, L3',
        orders.map(order => [order.join(','), order.join(' / ')]), (single ? lines : initial ?? lines).join(','))
    const preview = element('div', 'form-text')
    const body = element('div', 'mt-2')
    const render = () => body.replaceChildren(...(single ? [grid.group] : [mapping, preview]))
    const wiring = choices('Charger connection', [['single', 'Single phase'], ['three', 'Three phases']],
        single ? 'single' : 'three', next => {
            single = next === 'single'
            render()
        })
    root.append(wiring.group, body)
    render()
    root.order = () => single ? [gridPhase] : mapping.value.split(',')
    root.readPhase = () => {
        if (single) return [gridPhase]
        if (!mapping.value) throw new Error('Select the physical phase order of the charger.')
        return initial == null && mapping.value === lines.join(',') ? undefined : root.order()
    }
    const show = () => {
        preview.textContent = lines.map((p, i) => 'Terminal ' + p + ' → grid ' + mapping.value.split(',')[i]).join(' · ')
    }
    mapping.addEventListener('change', show)
    show()
}

function singleTerminal(root, initial) {
    let terminal = initial ?? 'L1'
    const info = element('div', 'form-text')
    const selector = choices('Single-phase terminal', lines.map(p => [p, p]), terminal, next => { terminal = next })
    root.append(selector.group, info)
    let single = false
    root.linkMapping = (mapping, meter) => {
        const row = root.closest('[data-model-key]')
        const show = () => {
            const order = mapping.order()
            single = order.length === 1
            row.hidden = single
            info.textContent = single ? '' : 'Single-phase charging uses grid ' + order[lines.indexOf(terminal)] + '.'
            meter.setConnection(single
                ? {phases: ['L1'], total: true, gridPhase: order[0]}
                : {phases: lines, total: !mapping.startedSingle && meter.hasLegacyTotal})
        }
        root.addEventListener('change', show)
        mapping.addEventListener('change', show)
        show()
    }
    root.readPhase = () => single || (initial == null && terminal === 'L1') ? undefined : terminal
}

export function phaseField(key, value, help, sensor, charger = false) {
    const node = element('div')
    node.dataset.schemaNode = 'phase'
    node.dataset.phaseField = key
    if (key === 'phase_connection') connection(node, value, help)
    else if (key === 'phase_limits') gridLimits(node, value, help)
    else if (key === 'phase_history') gridHistory(node, value, help, sensor)
    else if (key === 'phase_mapping') chargerMapping(node, value)
    else if (key === 'single_phase_terminal') singleTerminal(node, value)
    else if (key === 'max_current_per_phase') {
        const limits = currents('Group maximum', value, true)
        node.append(limits.row)
        node.readPhase = limits.read
    } else measurement(node, value, help, sensor, charger)
    return node
}
