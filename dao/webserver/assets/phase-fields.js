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

function measurement(root, initial, help, sensor, charger) {
    let mode = initial?.total != null ? 'total' : initial?.per_phase ? 'per_phase' : 'off'
    let state = {phases: lines, total: !charger || mode === 'total'}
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
        const options = [['off', 'Not set']]
        if (total) options.push(['total', 'Total'])
        if (phases.length > 1) options.push(['per_phase', charger ? 'Per terminal' : 'Per phase'])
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
        const hint = mode === 'total'
            ? charger ? 'Existing total only. Charger phase history requires measurements per terminal.'
                : phases.length === 1 ? 'Total AC measurement on ' + phases[0] + '.' : 'Uses the configured fixed power shares.'
            : charger ? 'Use local charger terminal numbers. DAO maps them to grid phases.'
                : 'Leave unmeasured phases blank. Missing readings are not zero.'
        content.append(element('div', 'form-text mb-2', hint))
        for (const key of mode === 'total' ? ['total'] : phases) content.append(channel(key).container)
    }
    root.append(controls, content)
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
        if (!Object.keys(per_phase).length) throw new Error('Choose at least one measurement or select Not set.')
        return {per_phase}
    }
}

export function phaseField(key, value, help, sensor, charger = false) {
    const node = element('div')
    node.dataset.schemaNode = 'phase'
    node.dataset.phaseField = key
    if (key === 'phase_connection') connection(node, value, help)
    else measurement(node, value, help, sensor, charger)
    return node
}
