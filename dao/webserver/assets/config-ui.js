import { createPopper } from '@popperjs/core'
import MarkdownIt from 'markdown-it'
import TomSelect from 'tom-select'
import { phaseField } from './phase-fields.js'
import './config-ui.scss'

const form = document.getElementById('config-form')
const search = document.getElementById('config-search')
const helpMarkdown = new MarkdownIt({ html: false })
const entityToggleSelector = '[data-max-gap-toggle], [data-flex-enum-toggle], [data-flex-toggle]'

function fieldContext(field) {
    const parents = 'details, [data-search-label], [data-model-item-index], [data-schema-array-row]'
    const labels = []
    for (let parent = field.parentElement.closest(parents); parent && form.contains(parent); parent = parent.parentElement.closest(parents)) {
        const label = parent.dataset.searchLabel ?? parent.querySelector(':scope > summary > span, :scope > div > button > [data-model-item-title]')?.textContent.trim()
        if (parent.matches('[data-schema-array-row]')) {
            const index = Array.prototype.indexOf.call(parent.parentElement.children, parent)
            labels.unshift(`Row ${index + 1}`)
        } else if (label && label !== (labels[0] ?? field.dataset.searchLabel)) {
            labels.unshift(label)
        }
    }
    return labels.join(' / ')
}

function searchOptions() {
    return [...form.querySelectorAll('[data-search-name]')]
        .filter(field => !field.closest('[hidden]:not([data-schema-editor]), .d-none'))
        .map((field, index) => ({
            value: String(index),
            text: field.dataset.searchLabel,
            name: field.dataset.searchName,
            help: field.dataset.searchHelp,
            context: fieldContext(field),
            field,
        }))
}

function focusField(field) {
    const accordion = field.closest('#config-accordion')
    accordion.classList.add('config-search-jump')
    requestAnimationFrame(() => accordion.classList.remove('config-search-jump'))
    for (let section = field.closest('details'); section; section = section.parentElement.closest('details')) {
        section.open = true
    }
    const card = field.closest('[data-model-item-index]')
    const toggle = card?.querySelector('[data-model-item-toggle]')
    if (toggle?.getAttribute('aria-expanded') === 'false') toggle.click()

    const value = field.querySelector(':scope > .config-col-value') ?? field
    const editor = value.querySelector('[data-code-editor]')
    if (editor) {
        editor.scrollIntoView({ block: 'center' })
        if (!editor.dispatchEvent(new Event('config:focus-editor', { cancelable: true }))) return
    }
    const controls = [...value.querySelectorAll('input:not([type="hidden"]):enabled, select:enabled, textarea:enabled, button:enabled:not([data-help-trigger])')]
        .filter(control => control.getClientRects().length)
    const target = controls.find(control => control.matches('[data-config-path], [data-schema-scalar], [data-flex-fixed], [data-flex-entity], [data-optional-value]'))
        ?? controls.find(control => !control.matches('button')) ?? controls[0] ?? field
    if (target === field) field.tabIndex = -1
    target.focus({ preventScroll: true })
    target.scrollIntoView({ block: 'center' })
}

let cachedEntities = null
let fetchInFlight = null
let entityChoicesPosition = null
const message = document.getElementById('config-message')

function validateExclusiveBound(input) {
    if (!input.matches('[data-exclusive-min], [data-exclusive-max]')) return
    const value = input.valueAsNumber
    let error = ''
    if (input.type === 'number' && Number.isFinite(value)) {
        if (input.dataset.exclusiveMin !== undefined && value <= Number(input.dataset.exclusiveMin)) error = `Value must be greater than ${input.dataset.exclusiveMin}.`
        if (input.dataset.exclusiveMax !== undefined && value >= Number(input.dataset.exclusiveMax)) error = `Value must be less than ${input.dataset.exclusiveMax}.`
    }
    input.setCustomValidity(error)
}
function setNumericStep(input, stepsize, fallback) {
    input.step = stepsize ?? fallback
    if (stepsize !== undefined) input.dataset.advisoryStep = stepsize
}

form.addEventListener('input', event => validateExclusiveBound(event.target))
form.addEventListener('change', event => validateExclusiveBound(event.target))
form.querySelectorAll('[data-exclusive-min], [data-exclusive-max]').forEach(validateExclusiveBound)
form.addEventListener('invalid', event => {
    const card = event.target.closest('[data-model-item-index]')
    const toggle = card?.querySelector('[data-model-item-toggle]')
    if (toggle?.getAttribute('aria-expanded') === 'false') toggle.click()
    let section = event.target.closest('details')
    while (section) {
        section.open = true
        section = section.parentElement.closest('details')
    }
}, true)

form.addEventListener('click', event => {
    const button = event.target.closest('[data-help-trigger]')
    if (!button) return
    const content = document.getElementById(button.getAttribute('aria-controls'))
    const section = button.closest('summary')?.parentElement
    const expanded = section?.open === false || button.getAttribute('aria-expanded') !== 'true'
    if (section) {
        event.preventDefault()
        if (expanded) section.open = true
    }
    if (expanded && !content.hasAttribute('data-help-rendered')) {
        content.innerHTML = helpMarkdown.render(content.textContent)
        content.dataset.helpRendered = ''
    }
    button.setAttribute('aria-expanded', String(expanded))
    content.classList.toggle('d-none', !expanded)
})

function showMessage(text) {
    message.textContent = text
    message.hidden = !text
}

function updateEntityUnit(picker) {
    if (picker.dataset.supportedUnits) return
    const group = picker.querySelector('.input-group')
    if (!group) return
    const input = group.querySelector('input[type="text"]:not([disabled])')
    let addon = group.querySelector('[data-ha-unit]')
    const entity = input && cachedEntities?.find(item => item.entity_id.toLowerCase() === input.value.trim().toLowerCase())
    const unit = entity?.unit || addon?.dataset.haUnit
    if (!unit) {
        addon?.remove()
        return
    }
    if (!addon) {
        addon = document.createElement('span')
        addon.className = 'input-group-text'
        addon.dataset.haUnit = ''
        group.append(addon)
    }
    addon.textContent = unit
}

function hideEntityChoices(picker) {
    if (entityChoicesPosition?.state.elements.reference !== picker) return
    const choices = entityChoicesPosition.state.elements.popper
    entityChoicesPosition.destroy()
    entityChoicesPosition = null
    if (choices.isConnected) choices.hidePopover?.()
    choices.hidden = true
}

function showEntityChoices(picker, input, filterText = input.value) {
    if (!cachedEntities || input.disabled || input.type !== 'text') return
    input.removeAttribute('list')
    const filters = (picker.dataset.domainFilter || '').toLowerCase().split(',').map(value => value.trim()).filter(Boolean)
    const query = filterText.toLowerCase()
    let choices = picker.querySelector('[data-ha-choices]')
    if (!choices) {
        choices = document.createElement('div')
        choices.dataset.haChoices = ''
        choices.className = 'config-entity-choices'
        choices.setAttribute('popover', 'manual')
        choices.hidden = true
        picker.append(choices)
    }
    choices.replaceChildren()
    cachedEntities.filter(entity =>
        (!filters.length || filters.some(filter => entity.entity_id.toLowerCase().startsWith(`${filter}.`))) &&
        (!query || `${entity.entity_id} ${entity.friendly_name || ''}`.toLowerCase().includes(query))
    ).forEach(entity => {
        const button = document.createElement('button')
        button.type = 'button'
        button.className = 'config-entity-choice'
        button.textContent = entity.friendly_name && entity.friendly_name !== entity.entity_id
            ? `${entity.friendly_name} (${entity.entity_id})` : entity.entity_id
        button.addEventListener('click', () => {
            input.value = entity.entity_id
            input.dispatchEvent(new Event('input', {bubbles: true}))
            input.dispatchEvent(new Event('change', {bubbles: true}))
            hideEntityChoices(picker)
        })
        choices.append(button)
    })
    if (!choices.childElementCount) {
        hideEntityChoices(picker)
    } else if (choices.hidden) {
        if (entityChoicesPosition) hideEntityChoices(entityChoicesPosition.state.elements.reference)
        choices.hidden = false
        choices.showPopover?.()
        entityChoicesPosition = createPopper(picker, choices, {
            placement: 'bottom-start',
            strategy: 'fixed',
            modifiers: [{
                name: 'matchPickerWidth',
                enabled: true,
                phase: 'beforeMain',
                fn({ state }) {
                    state.rects.popper.width = state.rects.reference.width
                    state.styles.popper.width = `${state.rects.reference.width}px`
                },
                effect({ instance }) {
                    const observer = new ResizeObserver(instance.update)
                    observer.observe(picker)
                    observer.observe(document.getElementById('config-accordion'))
                    return () => observer.disconnect()
                },
            }],
        })
    } else {
        entityChoicesPosition.update()
    }
}

async function loadEntitySuggestions(picker, button = null) {
    const endpoint = form.dataset.haEntitiesUrl
    if (!endpoint) return
    if (cachedEntities && !button) {
        updateEntityUnit(picker)
        const input = picker.querySelector('input[type="text"]:not([disabled])')
        if (input) showEntityChoices(picker, input)
        return
    }
    if (button) {
        button.disabled = true
        button.setAttribute('aria-busy', 'true')
    }
    if (!fetchInFlight) fetchInFlight = (async () => {
        try {
            const response = await fetch(endpoint, {
                headers: {Accept: 'application/json'}
            })
            if (!response.ok) throw new Error(`HTTP ${response.status}`)
            const data = await response.json()
            if (!Array.isArray(data.entities)) throw new Error('Invalid entity response')
            cachedEntities = data.entities
            document.querySelectorAll('[data-ha-entity-picker]').forEach(updateEntityUnit)
            return cachedEntities
        } catch (error) {
            return null
        } finally {
            fetchInFlight = null
        }
    })()
    const entities = await fetchInFlight
    if (entities) {
        const input = picker.querySelector('input[type="text"]:not([disabled])')
        if (input && picker.contains(document.activeElement)) showEntityChoices(picker, input)
    }
    else showMessage('Could not load entity suggestions from Home Assistant.')
    if (button) {
        const toggle = picker.querySelector(entityToggleSelector)
        button.disabled = toggle ? !toggle.checked : false
        button.removeAttribute('aria-busy')
    }
}

form.addEventListener('focusin', event => {
    const input = event.target.closest('[data-ha-entity-picker] input[type="text"]')
    if (input) loadEntitySuggestions(input.closest('[data-ha-entity-picker]'))
})

form.addEventListener('input', event => {
    const input = event.target.closest('[data-ha-entity-picker] input[type="text"]')
    if (input) {
        const picker = input.closest('[data-ha-entity-picker]')
        updateEntityUnit(picker)
        showEntityChoices(picker, input, input.value)
    }
})
form.addEventListener('focusout', event => {
    const picker = event.target.closest('[data-ha-entity-picker]')
    if (picker && !picker.contains(event.relatedTarget)) hideEntityChoices(picker)
})

form.addEventListener('change', event => {
    const toggle = event.target.closest(entityToggleSelector)
    if (!toggle) return
    const picker = toggle.closest('[data-ha-entity-picker]')
    if (!toggle.checked) hideEntityChoices(picker)

    if (toggle.matches('[data-flex-enum-toggle]')) {
        const fixed = picker.querySelector('[data-flex-enum-fixed]')
        const entity = picker.querySelector('[data-flex-enum-entity]')
        const id = fixed.id || entity.id
        fixed.removeAttribute('id')
        entity.removeAttribute('id')
        ;(toggle.checked ? entity : fixed).id = id
        fixed.hidden = fixed.disabled = toggle.checked
        entity.hidden = entity.disabled = !toggle.checked
        picker.querySelector('[data-ha-refresh]').disabled = !toggle.checked
        ;(toggle.checked ? entity : fixed).focus()
    } else if (toggle.matches('[data-max-gap-toggle]')) {
        const input = picker.querySelector('[data-max-gap-input]')
        input.type = toggle.checked ? 'text' : 'number'
        validateExclusiveBound(input)
        picker.querySelector('[data-ha-refresh]').disabled = !toggle.checked
        input.focus()
    }
    updateEntityUnit(picker)
})

form.addEventListener('click', event => {
    const refresh = event.target.closest('[data-ha-refresh]')
    if (refresh) {
        loadEntitySuggestions(refresh.closest('[data-ha-entity-picker]'), refresh)
    }
})

let schemaPickerId = 0

function asText(value) {
    if (value === null || value === undefined) return ''
    return String(value)
}

function dereferenceSchema(schema, rootSchema) {
    if (!schema || !schema.$ref) return schema || {}
    const parts = schema.$ref.replace(/^#\//, '').split('/')
    const referenced = parts.reduce((value, part) => value && value[part], rootSchema) || {}
    return {...referenced, ...schema}
}

function schemaVariant(schema, rootSchema, value) {
    schema = dereferenceSchema(schema, rootSchema)
    const variants = schema.anyOf || schema.oneOf
    if (!variants) return {schema, nullable: false}
    const resolved = variants.map(variant => dereferenceSchema(variant, rootSchema))
    const nullVariant = resolved.find(variant => variant.type === 'null')
    const nullable = Boolean(nullVariant)
    if (value === null && nullable) {
        return {
            schema: resolved.find(variant => variant.type !== 'null') || {},
            nullable: true,
            isNull: true
        }
    }
    const valueType = jsonTypeOf(value)
    const selected = resolved.find(variant => {
        if (variant.type === 'null') return false
        if (variant.enum) return variant.enum.includes(value)
        if (!variant.type) return false
        if (variant.type === 'integer' || variant.type === 'number') return valueType === 'number'
        return variant.type === valueType
    }) || resolved.find(variant => variant.type !== 'null') || {}
    return {schema: selected, nullable}
}

function schemaDefault(rawSchema, rootSchema, required = true) {
    const raw = dereferenceSchema(rawSchema, rootSchema)
    if (Object.hasOwn(raw, 'default')) return JSON.parse(JSON.stringify(raw.default))
    const variants = raw.anyOf || raw.oneOf
    if (variants) {
        const resolved = variants.map(variant => dereferenceSchema(variant, rootSchema))
        const nullable = resolved.find(variant => variant.type === 'null')
        if (!required && nullable) return null
        return schemaDefault(resolved.find(variant => variant.type !== 'null') || {}, rootSchema, required)
    }
    if (raw.enum && raw.enum.length) return raw.enum[0]
    if (raw.type === 'object' || raw.properties) {
        const result = Object.create(null)
        const requiredKeys = raw.required || []
        Object.entries(raw.properties || {}).forEach(([key, propertySchema]) => {
            if (!Object.hasOwn(dereferenceSchema(propertySchema, rootSchema), 'default')) {
                result[key] = schemaDefault(propertySchema, rootSchema, requiredKeys.includes(key))
            }
        })
        return result
    }
    if (raw.type === 'array') return []
    if (raw.type === 'boolean') return false
    if (raw.type === 'number' || raw.type === 'integer') return ''
    if (raw.type === 'null') return null
    return ''
}

function schemaDefaultText(value) {
    if (value === true) return 'True'
    if (value === false) return 'False'
    if (value === '') return 'Empty'
    return String(value)
}

function setSchemaDefaultPlaceholder(input, defaultValue, value, configured, nullable) {
    if (!['string', 'number'].includes(typeof defaultValue)) return
    if (configured && (nullable || (value === '' && defaultValue !== ''))) return
    input.placeholder = `[Not set, defaults to:] ${schemaDefaultText(defaultValue)}`
    input.dataset.defaultWhenEmpty = ''
    if (!configured && value === defaultValue) input.value = ''
}

function addSchemaDefaultOption(select, defaultValue, selectDefault) {
    let value = ''
    const choices = new Set([...select.options].map(option => option.value))
    while (choices.has(value)) value += '_'
    const option = new Option(`[Not set, defaults to:] ${schemaDefaultText(defaultValue)}`, value)
    option.dataset.defaultValue = asText(defaultValue)
    select.prepend(option)
    if (selectDefault) option.selected = true
}

function usesSchemaDefault(input) {
    return input.selectedOptions?.[0]?.hasAttribute('data-default-value')
        || (input.hasAttribute('data-default-when-empty') && input.value === '' && !input.validity.badInput)
}

function schemaTitle(schema, fallback) {
    return schema.title || fallback.replace(/[_-]/g, ' ').replace(/^./, character => character.toUpperCase())
}

function setFieldSearchData(row, key, label, schema) {
    row.dataset.searchName = key
    row.dataset.searchLabel = label
    row.dataset.searchHelp = [schema['x-help'], schema.description, schema['x-validation-hint']].filter(Boolean).join(' ')
}

let schemaHelpId = 0

function addSchemaHelp(heading, container, schema, label) {
    const text = schema['x-help'] || schema.description
    if (!text) return

    const help = document.createElement('div')
    help.id = `config-schema-help-${schemaHelpId++}`
    help.className = 'config-help-content d-none'
    help.dataset.helpContent = ''
    help.textContent = text

    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'config-help-btn'
    button.dataset.helpTrigger = ''
    button.title = 'Toggle help'
    button.setAttribute('aria-label', `Toggle help for ${label}`)
    button.setAttribute('aria-controls', help.id)
    button.setAttribute('aria-expanded', 'false')
    button.innerHTML = '<i class="bi bi-question-circle-fill" aria-hidden="true"></i>'

    heading.prepend(button)
    container.append(help)
}

function listItemLabel(title) {
    const text = (title || 'item').replace(/_/g, ' ').trim().toLowerCase()
    if (text.startsWith('entities ')) return text.slice(9) + ' entity'
    if (text.endsWith('ies')) return text.slice(0, -3) + 'y'
    if (text.endsWith('s') && !text.endsWith('ss')) return text.slice(0, -1)
    return text
}

const measurementHelp = 'DAO uses historical AC readings to remove separately planned devices from the household baseload and avoid double counting. Select active power (W or kW) or cumulative energy (Wh, kWh or MWh).'

function linkPhaseFields(connection, meter, row) {
    if (!connection || !meter) return
    const update = () => {
        const state = connection.phaseState()
        meter.setConnection(state)
        row.hidden = state.phases.length === 0 && !meter.hasMeasurement()
    }
    connection.addEventListener('change', update)
    meter.addEventListener('change', update)
    update()
}

function phaseSensor(value) {
    return newSchemaNode({type: 'string', 'x-ui-widget-filter': 'sensor'}, value, {})
}

function newSchemaNode(rawSchema, value, rootSchema) {
    const outerSchema = dereferenceSchema(rawSchema, rootSchema)
    const defaultValue = outerSchema.default
    const configured = value !== undefined
    if (!configured) value = schemaDefault(rawSchema, rootSchema, false)
    const flexRefs = [rawSchema, ...(rawSchema.anyOf || []), ...(rawSchema.oneOf || [])]
    const flexRef = flexRefs.find(item => /\/(FlexFloat|FlexInt|FlexBool)$/.test(item.$ref || ''))
    if (flexRef) {
        const type = flexRef.$ref.split('/').pop()
        const nullable = flexRefs.some(item => item.type === 'null')
        const entityMode = typeof value === 'string' && /^[a-zA-Z_][a-zA-Z0-9_]*\.[a-zA-Z0-9_]+$/.test(value)
        const node = document.createElement('div')
        node.dataset.schemaNode = 'flex'
        node.dataset.flexType = type
        node.dataset.flexNullable = String(nullable)
        const picker = document.createElement('div')
        picker.dataset.haEntityPicker = ''
        picker.dataset.domainFilter = rawSchema['x-ui-widget-filter'] || ''
        const group = document.createElement('div')
        group.className = 'input-group'
        const checkboxWrapper = document.createElement('span')
        checkboxWrapper.className = 'input-group-text'
        const toggle = document.createElement('input')
        toggle.type = 'checkbox'
        toggle.className = 'form-check-input mt-0'
        toggle.checked = entityMode
        toggle.dataset.flexToggle = ''
        toggle.setAttribute('aria-label', 'Use a Home Assistant entity ID')
        toggle.title = 'Use an entity instead of a fixed value'
        checkboxWrapper.append(toggle)
        const refresh = document.createElement('button')
        refresh.type = 'button'
        refresh.className = 'input-group-btn btn-outline theme-secondary'
        refresh.dataset.haRefresh = ''
        refresh.title = 'Load entity suggestions'
        refresh.setAttribute('aria-label', refresh.title)
        refresh.innerHTML = '<i class="bi bi-magic" aria-hidden="true"></i>'
        const fixed = document.createElement(type === 'FlexBool' ? 'select' : 'input')
        fixed.className = 'form-control'
        fixed.dataset.flexFixed = ''
        if (type === 'FlexBool') {
            const hasDefault = typeof defaultValue === 'boolean'
            if (nullable && !hasDefault) fixed.add(new Option('[Not set]', ''))
            fixed.add(new Option('True', 'true'))
            fixed.add(new Option('False', 'false'))
            fixed.value = value == null ? '' : String(value).toLowerCase()
            if (hasDefault) addSchemaDefaultOption(fixed, defaultValue, !configured || value == null)
        } else {
            fixed.type = 'number'
            setNumericStep(fixed, outerSchema['x-ui-step'], type === 'FlexInt' ? '1' : 'any')
            fixed.placeholder = nullable ? '[Not set]' : ''
            fixed.value = entityMode ? '' : (value ?? '')
            setSchemaDefaultPlaceholder(fixed, defaultValue, value, configured, nullable)
        }
        const entity = document.createElement('input')
        entity.type = 'text'
        entity.className = 'form-control'
        entity.dataset.flexEntity = ''
        entity.placeholder = '[Not set]'
        entity.value = entityMode ? value : ''
        setSchemaDefaultPlaceholder(entity, defaultValue, value, configured, nullable)
        const update = () => {
            fixed.hidden = fixed.disabled = toggle.checked
            entity.hidden = entity.disabled = !toggle.checked
            fixed.classList.toggle('d-none', toggle.checked)
            entity.classList.toggle('d-none', !toggle.checked)
            refresh.disabled = !toggle.checked
        }
        toggle.addEventListener('change', update)
        group.append(checkboxWrapper, refresh, fixed, entity)
        if (rawSchema['x-unit']) {
            const unit = document.createElement('span')
            unit.className = 'input-group-text'
            unit.dataset.haUnit = rawSchema['x-unit']
            unit.textContent = rawSchema['x-unit']
            group.append(unit)
        }
        picker.append(group)
        node.append(picker)
        update()
        return node
    }
    const selected = schemaVariant(rawSchema, rootSchema, value)
    const variants = outerSchema.anyOf || outerSchema.oneOf || []
    const nonNullVariants = variants.map(variant => dereferenceSchema(variant, rootSchema)).filter(variant => variant.type !== 'null')
    const nullableNumber = selected.nullable && nonNullVariants.length === 1 && ['number', 'integer'].includes(nonNullVariants[0].type)
    const nullableChoice = selected.nullable && nonNullVariants.length === 1 && Array.isArray(nonNullVariants[0].enum)
    const nullableText = selected.nullable && nonNullVariants.length === 1 && nonNullVariants[0].type === 'string'
    const inlineNullable = nullableNumber || nullableText || nullableChoice
    const schema = inlineNullable ? {...selected.schema, ...outerSchema} : selected.schema
    if (selected.nullable && !inlineNullable) {
        const optional = document.createElement('div')
        optional.dataset.schemaNode = 'optional'
        const select = document.createElement('select')
        select.className = 'form-control form-control-sm mb-2'
        select.dataset.optionalValue = ''
        ;[['null', 'Not set'], ['set', 'Configure']].forEach(([key, label]) => {
            const option = document.createElement('option')
            option.value = key
            option.textContent = label
            option.selected = (selected.isNull && key === 'null') || (!selected.isNull && key === 'set')
            select.append(option)
        })
        const childSchema = outerSchema['x-ui-widget'] ? {...schema, 'x-ui-widget': outerSchema['x-ui-widget']} : schema
        const child = newSchemaNode(childSchema, selected.isNull ? schemaDefault(schema, rootSchema) : value, rootSchema)
        child.classList.toggle('d-none', selected.isNull)
        optional.append(select, child)
        select.addEventListener('change', () => child.classList.toggle('d-none', select.value === 'null'))
        return optional
    }

    if ((schema.type === 'object' || schema.properties) && schema.properties) {
        const node = document.createElement('div')
        node.className = 'p-3'
        node.dataset.schemaNode = 'object'
        const extras = Object.create(null)
        Object.entries(value || {}).forEach(([key, child]) => {
            if (!Object.hasOwn(schema.properties, key)) extras[key] = child
        })
        node.dataset.extras = JSON.stringify(extras)
        const required = schema.required || []
        const properties = Object.entries(schema.properties)
        properties.sort(([a], [b]) => (a === 'from' ? -1 : b === 'from' ? 1 : 0))
        const isTable = schema['x-ui-widget'] === 'object-table'
        let tableRow = null
        let tableHeader = null
        if (isTable) {
            node.dataset.objectTable = 'true'
            const wrapper = document.createElement('div')
            wrapper.className = 'table-responsive'
            const table = document.createElement('table')
            table.className = 'table table-sm align-top mb-2'
            const head = document.createElement('thead')
            tableHeader = document.createElement('tr')
            head.append(tableHeader)
            const body = document.createElement('tbody')
            tableRow = document.createElement('tr')
            body.append(tableRow)
            table.append(head, body)
            wrapper.append(table)
            node.append(wrapper)
        }
        let connection, meter, meterRow, mapping, terminal
        if (schema.properties.phase_connection && schema.properties.historical_measurement) {
            const index = properties.findIndex(([key]) => key === 'historical_measurement')
            const [reading] = properties.splice(index, 1)
            properties.splice(properties.findIndex(([key]) => key === 'phase_connection') + 1, 0, reading)
        }
        if (schema.properties.phase_mapping) {
            properties.sort(([a], [b]) => Number(a === 'historical_measurement') - Number(b === 'historical_measurement'))
        }
        properties.forEach(([key, propertySchema]) => {
            const phaseSetting = key === 'phase_connection' || key === 'historical_measurement'
                || (schema.title === 'ChargerConfig' && ['phase_mapping', 'single_phase_terminal'].includes(key))
                || (schema.title === 'ChargerGroupConfig' && key === 'max_current_per_phase')
            // DC panels share the battery inverter's AC connection. Keep any existing
            // values on round-trip without offering a second AC measurement.
            if (phaseSetting && rootSchema.properties?.solar && schema.title === 'SolarConfig') {
                if (Object.hasOwn(value || {}, key)) extras[key] = value[key]
                node.dataset.extras = JSON.stringify(extras)
                return
            }
            const row = document.createElement(isTable ? 'td' : 'div')
            if (!isTable) row.className = 'config-horizontal mb-2'
            row.dataset.modelKey = key
            const label = document.createElement('label')
            label.className = 'fw-semibold'
            const title = key === 'historical_measurement' ? 'Measurements'
                : key === 'phase_mapping' ? 'Phase connection' : schemaTitle(propertySchema, key)
            label.textContent = title
            const resolvedProperty = {...dereferenceSchema(propertySchema, rootSchema)}
            if (key === 'historical_measurement') {
                resolvedProperty['x-help'] = measurementHelp + ' ' + (resolvedProperty['x-help'] || '')
            }
            setFieldSearchData(row, key, title, resolvedProperty)
            if (required.includes(key)) {
                label.innerHTML += ' <span class="fg-danger" title="Required">*</span>'
            }
            const heading = document.createElement('span')
            heading.className = 'config-schema-heading'
            heading.append(label)
            const control = document.createElement('div')
            if (!isTable) addSchemaHelp(heading, control, resolvedProperty, title)
            const widget = phaseSetting
                ? phaseField(key, value?.[key], addSchemaHelp, phaseSensor, Boolean(schema.properties.phase_mapping))
                : newSchemaNode(propertySchema, value?.[key], rootSchema)
            control.append(widget)
            if (key === 'phase_mapping') mapping = widget
            if (key === 'single_phase_terminal') terminal = widget
            if (key === 'phase_connection') connection = widget
            if (key === 'historical_measurement') {
                meter = widget
                meterRow = row
            }
            const propertyVariant = schemaVariant(propertySchema, rootSchema, (value || {})[key]).schema
            if (!phaseSetting && (propertyVariant.type === 'object' || propertyVariant.properties)) row.classList.add('config-horizontal-section')
            if (resolvedProperty['x-validation-hint']) {
                const hint = document.createElement('div')
                hint.className = 'form-text fw-normal'
                hint.textContent = resolvedProperty['x-validation-hint']
                control.append(hint)
            }
            if (isTable) {
                const header = document.createElement('th')
                header.scope = 'col'
                header.append(heading)
                addSchemaHelp(heading, header, resolvedProperty, title)
                tableHeader.append(header)
                row.append(control)
                tableRow.append(row)
            } else {
                row.append(heading, control)
                node.append(row)
            }
        })
        if (mapping && terminal) terminal.linkMapping(mapping, meter)
        linkPhaseFields(connection, meter, meterRow)
        return node
    }

    if (schema.type === 'array') {
        const node = document.createElement('div')
        node.className = 'p-2'
        node.dataset.schemaNode = 'array'
        node.dataset.itemsSchema = JSON.stringify(schema.items || {})
        const itemDefinition = dereferenceSchema(schema.items || {}, rootSchema)
        const itemProperties = itemDefinition.properties || {}
        const itemKeys = Object.keys(itemProperties)
        const isStageTable = itemKeys.length > 0 && itemKeys.length <= 3
        const children = document.createElement(isStageTable ? 'tbody' : 'div')
        if (!isStageTable) children.className = 'vstack gap-2'
        children.dataset.schemaArrayItems = ''
        if (isStageTable) {
            node.dataset.stageTable = 'true'
            const wrapper = document.createElement('div')
            wrapper.className = 'table-responsive'
            const table = document.createElement('table')
            table.className = 'table table-sm align-top mb-2'
            const header = document.createElement('thead')
            const headerRow = document.createElement('tr')
            itemKeys.forEach(key => {
                const th = document.createElement('th')
                th.scope = 'col'
                const property = itemProperties[key]
                const title = schemaTitle(property, key)
                const heading = document.createElement('span')
                heading.className = 'config-schema-heading'
                heading.textContent = title
                th.append(heading)
                addSchemaHelp(heading, th, dereferenceSchema(property, rootSchema), title)
                headerRow.append(th)
            })
            header.append(headerRow)
            table.append(header)
            table.append(children)
            wrapper.append(table)
            node.append(wrapper)
        }
        ;(Array.isArray(value) ? value : []).forEach(item => children.append(isStageTable ? newStageTableRow(schema.items || {}, item, rootSchema) : newSchemaArrayRow(schema.items || {}, item, rootSchema)))
        const add = document.createElement('button')
        add.type = 'button'
        add.className = 'btn btn-sm btn-outline theme-secondary mt-2'
        const addIcon = document.createElement('i')
        addIcon.className = 'bi bi-plus'
        addIcon.setAttribute('aria-hidden', 'true')
        add.append(addIcon, ` Add ${listItemLabel(schema.title)}`)
        add.dataset.schemaArrayAdd = ''
        if (!isStageTable) node.append(children)
        node.append(add)
        return node
    }

    if ((schema.type === 'object' && !schema.properties) || (!schema.type && schema.additionalProperties)) {
        const node = newJsonNode('object', value || {})
        node.dataset.schemaNode = 'generic'
        return node
    }

    const node = document.createElement('div')
    node.dataset.schemaNode = 'scalar'
    if (schema.enum) {
        const select = document.createElement('select')
        select.className = 'form-control form-control-sm'
        select.dataset.schemaScalar = 'choice'
        const hasDefault = defaultValue != null && schema.enum.includes(defaultValue)
        if (nullableChoice && !hasDefault) {
            select.dataset.nullableChoice = 'true'
            select.add(new Option('[Not set]', '', false, value == null))
        }
        schema.enum.forEach(choice => {
            const option = document.createElement('option')
            option.value = String(choice)
            option.textContent = String(choice)
            option.selected = choice === value
            select.append(option)
        })
        if (hasDefault) addSchemaDefaultOption(select, defaultValue, !configured || value == null)
        node.append(select)
        return node
    }
    if (schema.type === 'boolean') {
        const input = document.createElement('input')
        input.type = 'checkbox'
        input.className = 'form-check-input'
        input.dataset.schemaScalar = 'boolean'
        input.checked = value === true
        input.setAttribute('aria-label', schema.title || 'Boolean value')
        node.append(input)
        return node
    }
    const input = document.createElement('input')
    input.className = 'form-control form-control-sm'
    input.dataset.schemaScalar = schema.type || 'string'
    input.type = schema.type === 'integer' || schema.type === 'number' ? 'number' : 'text'
    if (nullableNumber) {
        input.dataset.nullableNumber = 'true'
        input.placeholder = '[Not set]'
    }
    if (nullableText) {
        input.dataset.nullableText = 'true'
        input.placeholder = '[Not set]'
    }
    if (input.type === 'number') setNumericStep(input, schema['x-ui-step'], schema.type === 'integer' ? '1' : 'any')
    if (schema.minimum !== undefined) input.min = schema.minimum
    if (schema.maximum !== undefined) input.max = schema.maximum
    if (schema.exclusiveMinimum !== undefined && typeof schema.exclusiveMinimum === 'number') input.min = schema.exclusiveMinimum
    if (schema.exclusiveMaximum !== undefined && typeof schema.exclusiveMaximum === 'number') input.max = schema.exclusiveMaximum
    if (typeof schema.exclusiveMinimum === 'number') input.dataset.exclusiveMin = schema.exclusiveMinimum
    if (typeof schema.exclusiveMaximum === 'number') input.dataset.exclusiveMax = schema.exclusiveMaximum
    input.value = value ?? ''
    setSchemaDefaultPlaceholder(input, defaultValue, value, configured, nullableNumber || nullableText)
    validateExclusiveBound(input)
    if (input.type === 'text' && schema['x-ui-widget-filter']) {
        const picker = document.createElement('div')
        picker.dataset.haEntityPicker = ''
        picker.dataset.domainFilter = schema['x-ui-widget-filter']
        if (schema['x-supported-units']) picker.dataset.supportedUnits = schema['x-supported-units']
        const group = document.createElement('div')
        group.className = 'input-group'
        const suggestionsId = `schema-entity-suggestions-${schemaPickerId++}`
        input.className = 'form-control'
        input.setAttribute('list', suggestionsId)
        input.autocomplete = 'off'
        const refresh = document.createElement('button')
        refresh.type = 'button'
        refresh.className = 'input-group-btn btn-outline theme-secondary'
        refresh.dataset.haRefresh = ''
        refresh.title = 'Load entity suggestions'
        refresh.setAttribute('aria-label', refresh.title)
        const icon = document.createElement('i')
        icon.className = 'bi bi-magic'
        icon.setAttribute('aria-hidden', 'true')
        refresh.append(icon)
        const datalist = document.createElement('datalist')
        datalist.id = suggestionsId
        group.append(refresh, input)
        if (picker.dataset.supportedUnits) {
            const unitAddon = document.createElement('span')
            unitAddon.className = 'input-group-text'
            unitAddon.dataset.supportedUnits = ''
            unitAddon.title = 'Supported units'
            unitAddon.textContent = picker.dataset.supportedUnits
            group.append(unitAddon)
        }
        picker.append(group, datalist)
        node.append(picker)
        updateEntityUnit(picker)
    } else if (schema['x-unit']) {
        const group = document.createElement('div')
        group.className = 'input-group'
        const unit = document.createElement('span')
        unit.className = 'input-group-text'
        unit.textContent = schema['x-unit']
        group.append(input, unit)
        node.append(group)
    } else {
        node.append(input)
    }
    return node
}

function newStageTableRow(itemSchema, value, rootSchema) {
    const schema = dereferenceSchema(itemSchema, rootSchema)
    const row = document.createElement('tr')
    row.dataset.schemaArrayRow = ''
    row.dataset.schemaNode = 'object'
    row.dataset.extras = JSON.stringify(Object.fromEntries(Object.entries(value || {}).filter(([key]) => !Object.hasOwn(schema.properties, key))))
    const keys = Object.keys(schema.properties)
    for (const key of keys) {
        const cell = document.createElement('td')
        cell.dataset.modelKey = key
        const property = schema.properties[key]
        const label = schemaTitle(property, key)
        setFieldSearchData(cell, key, label, dereferenceSchema(property, rootSchema))
        const child = newSchemaNode(property, value?.[key], rootSchema)
        const input = child.querySelector('input')
        if (input) input.setAttribute('aria-label', label)
        cell.append(child)
        if (key === keys[keys.length - 1]) {
            const remove = document.createElement('button')
            remove.type = 'button'
            remove.className = 'input-group-btn btn-outline theme-danger'
            remove.dataset.schemaArrayRemove = ''
            remove.setAttribute('aria-label', 'Remove item')
            remove.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
            const group = child.querySelector(':scope > .input-group, :scope > [data-ha-entity-picker] > .input-group')
            if (group) group.append(remove)
            else cell.append(remove)
        }
        row.append(cell)
    }
    return row
}

function newSchemaArrayRow(itemSchema, value, rootSchema) {
    const row = document.createElement('div')
    row.className = 'd-flex align-items-start gap-2'
    row.dataset.schemaArrayRow = ''
    const child = document.createElement('div')
    child.className = 'flex-grow-1 min-w-0'
    child.append(newSchemaNode(itemSchema, value, rootSchema))
    const remove = document.createElement('button')
    remove.type = 'button'
    remove.className = 'input-group-btn btn-outline theme-danger'
    remove.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
    remove.setAttribute('aria-label', 'Remove item')
    remove.dataset.schemaArrayRemove = ''
    const scalar = child.querySelector(':scope > [data-schema-node="scalar"]')
    const scalarGroup = scalar?.querySelector(':scope > .input-group, :scope > [data-ha-entity-picker] > .input-group')
    const scalarInput = scalar?.querySelector(':scope > input, :scope > select')
    if (scalarGroup) {
        scalarGroup.append(remove)
        row.append(child)
    } else if (scalarInput) {
        const group = document.createElement('div')
        group.className = 'input-group'
        scalarInput.before(group)
        group.append(scalarInput, remove)
        row.append(child)
    } else {
        const group = document.createElement('div')
        group.className = 'input-group'
        group.append(child, remove)
        row.append(group)
    }
    return row
}

function jsonTypeOf(value) {
    if (value === null) return 'null'
    if (Array.isArray(value)) return 'array'
    if (typeof value === 'object') return 'object'
    if (typeof value === 'boolean') return 'boolean'
    if (typeof value === 'number') return 'number'
    return 'string'
}

function emptyJsonValue(type) {
    return ({string: '', number: 0, boolean: false, object: {}, array: [], null: null})[type]
}

function newJsonNode(type, value, numberType = null) {
    const node = document.createElement('div')
    node.className = 'p-2'
    node.dataset.jsonNode = ''
    node.dataset.jsonType = type
    if (numberType) node.dataset.jsonNumberType = numberType
    if (type === 'object' || type === 'array') {
        const children = document.createElement('div')
        children.className = 'vstack gap-2'
        children.dataset.jsonChildren = ''
        const addBar = document.createElement('div')
        addBar.className = 'd-flex align-items-center gap-2 mt-2'
        const select = document.createElement('select')
        select.className = 'form-control form-control-sm'
        select.dataset.jsonAddType = ''
        ;[['string', 'Text'], ['number', 'Number'], ['boolean', 'Boolean'], ['object', 'Object'], ['array', 'List'], ['null', 'Null']].forEach(([key, label]) => {
            const option = document.createElement('option')
            option.value = key
            option.textContent = label
            select.append(option)
        })
        const add = document.createElement('button')
        add.type = 'button'
        add.className = 'btn btn-sm btn-outline theme-secondary'
        add.innerHTML = `<i class="bi bi-plus" aria-hidden="true"></i> ${type === 'object' ? 'Add property' : 'Add item'}`
        add.dataset.jsonAdd = type
        addBar.append(select, add)
        if (type === 'object') {
            Object.entries(value || {}).forEach(([key, child]) => {
                children.append(newJsonRow('property', key, child))
            })
        } else {
            (Array.isArray(value) ? value : []).forEach(child => {
                children.append(newJsonRow('item', '', child))
            })
        }
        node.append(children, addBar)
        return node
    }
    if (type === 'null') {
        const span = document.createElement('span')
        span.className = 'fg-3 text-muted'
        span.textContent = 'null'
        node.append(span)
        return node
    }
    if (type === 'boolean') {
        const input = document.createElement('input')
        input.type = 'checkbox'
        input.className = 'form-check-input'
        input.dataset.jsonScalar = ''
        input.checked = Boolean(value)
        input.setAttribute('aria-label', 'Boolean value')
        node.append(input)
        return node
    }
    const input = document.createElement('input')
    input.className = 'form-control form-control-sm'
    input.dataset.jsonScalar = ''
    input.type = type === 'number' ? 'number' : 'text'
    if (type === 'number') input.step = numberType === 'integer' ? '1' : 'any'
    input.value = value ?? ''
    node.append(input)
    return node
}

function newJsonRow(rowType, key, value, numberType = null) {
    const row = document.createElement('div')
    row.className = 'd-flex align-items-start gap-2'
    row.dataset.jsonRow = rowType
    if (rowType === 'property') {
        const keyInput = document.createElement('input')
        keyInput.className = 'form-control form-control-sm flex-shrink-0'
        keyInput.placeholder = 'Property name'
        keyInput.setAttribute('aria-label', 'Property name')
        keyInput.dataset.jsonKey = ''
        keyInput.value = key
        row.append(keyInput)
    }
    const child = document.createElement('div')
    child.className = 'flex-grow-1 min-w-0'
    child.append(newJsonNode(jsonTypeOf(value), value, numberType))
    const remove = document.createElement('button')
    remove.type = 'button'
    remove.className = 'input-group-btn btn-outline theme-danger'
    remove.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
    remove.setAttribute('aria-label', rowType === 'property' ? 'Remove property' : 'Remove item')
    remove.dataset.jsonRemove = ''
    const group = document.createElement('div')
    group.className = 'input-group flex-grow-1'
    group.append(child, remove)
    row.append(group)
    return row
}

function serializeJsonNode(node) {
    const type = node.dataset.jsonType
    if (type === 'object') {
        const value = Object.create(null)
        node.querySelectorAll(':scope > [data-json-children] > [data-json-row="property"]').forEach(row => {
            const key = row.querySelector('[data-json-key]').value
            if (!key.trim()) throw new Error('Every object property needs a name.')
            if (Object.hasOwn(value, key)) throw new Error(`Duplicate property name: ${key}`)
            value[key] = serializeJsonNode(row.querySelector('[data-json-node]'))
        })
        return value
    }
    if (type === 'array') {
        return [...node.querySelectorAll(':scope > [data-json-children] > [data-json-row="item"]')]
            .map(row => serializeJsonNode(row.querySelector('[data-json-node]')))
    }
    if (type === 'null') return null
    const scalar = node.querySelector('[data-json-scalar]')
    if (type === 'boolean') return scalar.checked
    if (type === 'number') {
        if (scalar.value.trim() === '' || !Number.isFinite(scalar.valueAsNumber)) {
            throw new Error('Number values cannot be empty.')
        }
        if (node.dataset.jsonNumberType === 'integer' && !Number.isInteger(scalar.valueAsNumber)) {
            throw new Error('This value must be a whole number.')
        }
        return scalar.valueAsNumber
    }
    return scalar.value
}

function serializeSchemaNode(node, rawSchema, rootSchema) {
    const selected = schemaVariant(rawSchema, rootSchema, null)
    const schema = selected.schema
    const kind = node.dataset.schemaNode
    if (kind === 'phase') return node.readPhase()
    if (kind === 'flex') {
        const toggle = node.querySelector('[data-flex-toggle]')
        const input = node.querySelector(toggle.checked ? '[data-flex-entity]' : '[data-flex-fixed]')
        if (usesSchemaDefault(input)) return undefined
        const value = input.value.trim()
        if (!value) {
            if (node.dataset.flexNullable === 'true') return null
            throw new Error('A value or entity ID is required.')
        }
        if (toggle.checked) return value
        if (node.dataset.flexType === 'FlexBool') return value === 'true'
        if (!Number.isFinite(input.valueAsNumber)) throw new Error('Enter a number.')
        return input.valueAsNumber
    }
    if (kind === 'optional') {
        const select = node.querySelector('[data-optional-value]')
        if (select.value === 'null') return null
        return serializeSchemaNode(node.querySelector(':scope > [data-schema-node]'), schema, rootSchema)
    }
    if (kind === 'object') {
        const value = JSON.parse(node.dataset.extras || '{}')
        node.querySelectorAll(node.dataset.objectTable ? ':scope > .table-responsive > table > tbody > tr > [data-model-key]' : ':scope > [data-model-key]').forEach(row => {
            const key = row.dataset.modelKey
            value[key] = serializeSchemaNode(row.querySelector('[data-schema-node]'), schema.properties[key], rootSchema)
        })
        return value
    }
    if (kind === 'array') {
        const itemSchema = JSON.parse(node.dataset.itemsSchema || '{}')
        const items = node.querySelector(node.dataset.stageTable ? ':scope > .table-responsive > table > [data-schema-array-items]' : ':scope > [data-schema-array-items]')
        return [...items.querySelectorAll(':scope > [data-schema-array-row]')]
            .map(row => {
                const value = serializeSchemaNode(row.dataset.schemaNode ? row : row.querySelector('[data-schema-node]'), itemSchema, rootSchema)
                return value === undefined ? schemaDefault(itemSchema, rootSchema) : value
            })
    }
    if (kind === 'generic') return serializeJsonNode(node)
    if (kind === 'scalar') {
        const input = node.querySelector('[data-schema-scalar]')
        if (usesSchemaDefault(input)) return undefined
        const type = input.dataset.schemaScalar
        if (type === 'boolean') return input.checked
        if (type === 'choice') {
            const value = input.value
            if (input.dataset.nullableChoice === 'true' && value === '') return null
            const raw = schema.enum.find(option => String(option) === value)
            return raw === undefined ? value : raw
        }
        if (type === 'integer' || type === 'number') {
            if (input.value.trim() === '' && input.dataset.nullableNumber === 'true' && !input.validity.badInput) return null
            if (input.value.trim() === '' || !Number.isFinite(input.valueAsNumber)) throw new Error('Number values cannot be empty.')
            if (type === 'integer' && !Number.isInteger(input.valueAsNumber)) throw new Error('This value must be a whole number.')
            return input.valueAsNumber
        }
        if (input.dataset.nullableText === 'true' && input.value.trim() === '') return null
        return input.value
    }
    throw new Error('Unsupported schema field.')
}

function initializeSchemaEditor(editor, value, schema) {
    editor.rootSchema = schema
    editor.querySelector('[data-json-tree]').replaceChildren(newSchemaNode(schema, value, schema))
    editor.dataset.schemaEditor = 'true'
    if (!editor.dataset.editorWired) {
        editor.dataset.editorWired = 'true'
        editor.addEventListener('input', () => syncSchemaEditor(editor))
        editor.addEventListener('change', () => syncSchemaEditor(editor))
        editor.addEventListener('click', event => {
            const remove = event.target.closest('[data-schema-array-remove]')
            if (remove) {
                remove.closest('[data-schema-array-row]').remove()
                syncSchemaEditor(editor)
                return
            }
            const add = event.target.closest('[data-schema-array-add]')
            if (add) {
                const parent = add.closest('[data-schema-node="array"]')
                const itemSchema = JSON.parse(parent.dataset.itemsSchema || '{}')
                const initial = schemaDefault(itemSchema, editor.rootSchema)
                parent.querySelector('[data-schema-array-items]').append(parent.dataset.stageTable ? newStageTableRow(itemSchema, initial, editor.rootSchema) : newSchemaArrayRow(itemSchema, initial, editor.rootSchema))
                syncSchemaEditor(editor)
                return
            }
            const genericRemove = event.target.closest('[data-json-remove]')
            if (genericRemove) {
                genericRemove.closest('[data-json-row]').remove()
                syncSchemaEditor(editor)
                return
            }
            const genericAdd = event.target.closest('[data-json-add]')
            if (!genericAdd) return
            const parent = genericAdd.closest('[data-json-node]')
            const valueType = parent.querySelector('[data-json-add-type]').value
            const rowType = genericAdd.dataset.jsonAdd === 'object' ? 'property' : 'item'
            parent.querySelector('[data-json-children]').append(newJsonRow(rowType, '', emptyJsonValue(valueType), valueType === 'number' ? 'number' : null))
            syncSchemaEditor(editor)
        })
    }
    syncSchemaEditor(editor)
}

function syncSchemaEditor(editor) {
    const output = editor.querySelector('[data-json-output]')
    const error = editor.querySelector('[data-json-error]')
    try {
        const root = editor.querySelector('[data-json-tree] > [data-schema-node]')
        output.value = JSON.stringify(serializeSchemaNode(root, editor.rootSchema, editor.rootSchema))
        error.textContent = ''
        return true
    } catch (exception) {
        output.value = ''
        error.textContent = exception.message
        return false
    }
}

function initializeModelLists(root = document) {
    root.querySelectorAll('[data-model-list]').forEach(list => {
        if (list.dataset.listWired) return
        list.dataset.listWired = 'true'
        const schema = JSON.parse(list.querySelector('[data-model-list-schema]').textContent)
        const output = list.querySelector('[data-json-output]')
        const initialValues = JSON.parse(list.querySelector('[data-model-list-initial]').textContent)
        let values = Array.isArray(initialValues) ? initialValues : []
        const expanded = values.map(() => false)
        const itemsContainer = list.querySelector('[data-model-list-items]')
        const charger = schema.title === 'ChargerConfig' || Boolean(schema.properties?.phase_mapping)
        const itemName = (item, index) => charger
            ? item?.id?.trim() || `Charger ${index + 1}`
            : item?.name || `${list.dataset.label || 'Item'} ${index + 1}`

        function syncList() {
            output.value = JSON.stringify(values)
            output.dispatchEvent(new Event('change', {bubbles: true}))
        }

        function renderItems() {
            itemsContainer.replaceChildren()
            if (!values.length) {
                const empty = document.createElement('div')
                empty.className = 'fg-3 text-muted fst-italic py-1'
                empty.textContent = `No ${list.dataset.label ? list.dataset.label.toLowerCase() : 'items'} configured.`
                itemsContainer.append(empty)
                return
            }
            values.forEach((value, index) => {
                const card = document.createElement('div')
                card.className = 'p-3 mb-2 bg-body'
                card.dataset.modelItemIndex = String(index)

                const header = document.createElement('div')
                header.className = 'd-flex align-items-center justify-content-between gap-2 mb-2 pb-2 border-bottom'

                const toggle = document.createElement('button')
                toggle.type = 'button'
                toggle.className = 'btn btn-link p-0 text-reset d-flex align-items-center gap-2 text-start'
                toggle.dataset.modelItemToggle = ''
                toggle.setAttribute('aria-expanded', String(expanded[index]))
                toggle.setAttribute('aria-controls', `${list.dataset.listId}-item-${index}`)
                const title = document.createElement('span')
                title.className = 'fw-bold'
                title.dataset.modelItemTitle = ''
                title.textContent = itemName(value, index)
                const icon = document.createElement('i')
                icon.className = expanded[index] ? 'bi bi-chevron-up' : 'bi bi-chevron-down'
                icon.setAttribute('aria-hidden', 'true')
                toggle.append(title, icon)

                const remove = document.createElement('button')
                remove.type = 'button'
                remove.className = 'btn btn-sm btn-outline theme-danger'
                remove.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
                remove.dataset.modelItemRemove = ''
                remove.disabled = values.length <= Number(list.dataset.minItems)
                remove.setAttribute('aria-label', `Remove ${title.textContent}`)

                const clone = document.createElement('button')
                clone.type = 'button'
                clone.className = 'btn btn-sm btn-outline theme-secondary'
                clone.textContent = 'Clone'
                clone.dataset.modelItemClone = ''
                clone.setAttribute('aria-label', `Clone ${title.textContent}`)
                const actions = document.createElement('div')
                actions.className = 'd-flex gap-2'
                actions.append(clone, remove)
                header.append(toggle, actions)

                const editorContainer = document.createElement('div')
                editorContainer.id = `${list.dataset.listId}-item-${index}`
                editorContainer.className = 'config-model-editor'
                editorContainer.hidden = !expanded[index]
                editorContainer.dataset.schemaEditor = 'true'
                editorContainer.innerHTML = `<input type="hidden" data-json-output><div class="vstack gap-2" data-json-tree></div><div class="small fg-danger mt-1" data-json-error role="alert"></div>`

                initializeSchemaEditor(editorContainer, values[index], schema)
                toggle.addEventListener('click', () => {
                    expanded[index] = !expanded[index]
                    editorContainer.hidden = !expanded[index]
                    toggle.setAttribute('aria-expanded', String(expanded[index]))
                    icon.className = expanded[index] ? 'bi bi-chevron-up' : 'bi bi-chevron-down'
                })

                const updateEntry = () => {
                    // Label incomplete chargers too, even before Max Current is valid.
                    const valid = syncSchemaEditor(editorContainer)
                    if (valid) {
                        values[index] = JSON.parse(editorContainer.querySelector('[data-json-output]').value)
                        syncList()
                    }
                    const item = charger
                        ? {id: editorContainer.querySelector('[data-model-key="id"] input')?.value}
                        : values[index]
                    title.textContent = itemName(item, index)
                    remove.setAttribute('aria-label', `Remove ${title.textContent}`)
                    clone.setAttribute('aria-label', `Clone ${title.textContent}`)
                }

                editorContainer.addEventListener('input', updateEntry)
                editorContainer.addEventListener('change', updateEntry)

                clone.addEventListener('click', () => {
                    const editors = [...itemsContainer.querySelectorAll('[data-model-item-index] > [data-schema-editor]')]
                    const invalid = editors.find(editor => !syncSchemaEditor(editor))
                    if (invalid) {
                        const toggle = invalid.closest('[data-model-item-index]').querySelector('[data-model-item-toggle]')
                        if (toggle.getAttribute('aria-expanded') === 'false') toggle.click()
                        const error = invalid.querySelector('[data-json-error]')
                        error.setAttribute('tabindex', '-1')
                        error.focus()
                        return
                    }
                    values = editors.map(editor => JSON.parse(editor.querySelector('[data-json-output]').value))
                    values.splice(index + 1, 0, structuredClone(values[index]))
                    expanded.splice(index + 1, 0, true)
                    renderItems()
                    syncList()
                    itemsContainer.children[index + 1]?.scrollIntoView({behavior: 'smooth', block: 'center'})
                })

                remove.addEventListener('click', () => {
                    values.splice(index, 1)
                    expanded.splice(index, 1)
                    renderItems()
                    syncList()
                })

                card.append(header, editorContainer)
                itemsContainer.append(card)
            })
        }

        list.querySelector('[data-model-list-add]').addEventListener('click', () => {
            const initial = schemaDefault(schema, schema)
            values.push(initial)
            expanded.push(true)
            renderItems()
            syncList()
            itemsContainer.lastElementChild?.scrollIntoView({behavior: 'smooth', block: 'center'})
        })

        renderItems()
        syncList()
    })
}

function initializeSchedules(root = document) {
    root.querySelectorAll('[data-schedule-list]').forEach(list => {
        if (list.dataset.scheduleWired) return
        list.dataset.scheduleWired = 'true'
        const schema = JSON.parse(list.querySelector('[data-schedule-schema]').textContent)
        const actions = schema.properties?.action?.enum || []
        const output = list.querySelector('[data-json-output]')
        const rowsContainer = list.querySelector('[data-schedule-rows]')
        let values = JSON.parse(list.querySelector('[data-schedule-initial]').textContent || '[]')

        function renderRows() {
            rowsContainer.replaceChildren()
            if (!values.length) {
                const row = document.createElement('tr')
                row.dataset.scheduleEmpty = ''
                const cell = document.createElement('td')
                cell.colSpan = 2
                cell.className = 'fg-3 text-muted'
                cell.textContent = 'No scheduled tasks configured.'
                row.append(cell)
                rowsContainer.append(row)
                return
            }
            values.forEach((entry, index) => {
                const row = document.createElement('tr')
                const timeCell = document.createElement('td')
                const actionCell = document.createElement('td')
                const time = document.createElement('input')
                time.type = 'text'
                time.className = 'form-control form-control-sm'
                time.value = entry.time ?? ''
                time.placeholder = 'HHMM or xxMM'
                time.setAttribute('aria-label', `Time for task ${index + 1}`)
                time.dataset.scheduleTime = ''
                const action = document.createElement('select')
                action.className = 'form-control form-control-sm'
                action.setAttribute('aria-label', `Action for task ${index + 1}`)
                action.dataset.scheduleAction = ''
                const choices = actions.includes(entry.action) || !entry.action ? actions : [entry.action, ...actions]
                choices.forEach(choice => {
                    const option = document.createElement('option')
                    option.value = choice
                    option.textContent = choice.replaceAll('_', ' ')
                    option.selected = choice === entry.action
                    action.append(option)
                })
                const remove = document.createElement('button')
                remove.type = 'button'
                remove.className = 'input-group-btn btn-outline theme-danger'
                remove.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
                remove.setAttribute('aria-label', `Remove task ${index + 1}`)
                remove.dataset.scheduleRemove = ''
                timeCell.append(time)
                const group = document.createElement('div')
                group.className = 'input-group'
                group.append(action, remove)
                actionCell.append(group)
                row.append(timeCell, actionCell)
                rowsContainer.append(row)
            })
        }

        function readRows() {
            return [...rowsContainer.querySelectorAll('tr:not([data-schedule-empty])')].map(row => ({
                time: row.querySelector('[data-schedule-time]')?.value || '',
                action: row.querySelector('[data-schedule-action]')?.value || '',
            }))
        }

        function syncSchedule() {
            values = readRows()
            output.value = JSON.stringify(values)
            output.dispatchEvent(new Event('change', {bubbles: true}))
        }

        list.addEventListener('input', event => {
            if (event.target.closest('[data-schedule-time]') || event.target.closest('[data-schedule-action]')) {
                syncSchedule()
            }
        })
        list.addEventListener('change', event => {
            if (event.target.closest('[data-schedule-time]') || event.target.closest('[data-schedule-action]')) {
                syncSchedule()
            }
        })
        list.addEventListener('click', event => {
            const remove = event.target.closest('[data-schedule-remove]')
            if (remove) {
                const tr = remove.closest('tr')
                tr.remove()
                syncSchedule()
                if (!rowsContainer.querySelectorAll('tr').length) {
                    renderRows()
                }
                return
            }
            if (event.target.closest('[data-schedule-add]')) {
                values = readRows()
                values.push({time: '', action: actions[0] || ''})
                renderRows()
                syncSchedule()
                rowsContainer.lastElementChild?.querySelector('[data-schedule-time]')?.focus()
            }
        })

        renderRows()
    })
}

// Boiler and heating are individual form fields rather than list items.
const phaseEditors = [...form.querySelectorAll('[data-phase-editor]')]
for (const editor of phaseEditors) {
    const output = editor.querySelector('textarea')
    const field = phaseField(editor.dataset.phaseEditor, JSON.parse(output.value || 'null'), addSchemaHelp, phaseSensor)
    output.hidden = true
    output.before(field)
    editor.phaseControl = field
    editor.syncPhase = () => {
        if (output.disabled) return true
        const error = editor.querySelector('[data-json-error]')
        try {
            const result = field.readPhase()
            output.value = result == null ? '' : JSON.stringify(result)
            error.textContent = ''
            return true
        } catch (exception) {
            error.textContent = exception.message
            return false
        }
    }
    editor.addEventListener('input', editor.syncPhase)
    editor.addEventListener('change', editor.syncPhase)
    if (field.limitsEnabled) editor.syncPhase()
}

const gridLimits = phaseEditors.find(editor => editor.dataset.phaseEditor === 'phase_limits')
const gridHistory = phaseEditors.find(editor => editor.dataset.phaseEditor === 'phase_history')
if (gridLimits) gridLimits.phaseControl.linkPower(configControl(['grid', 'max_power']))
if (gridHistory) gridHistory.phaseControl.linkZone(configControl(['dao', 'time_zone']))
if (gridLimits && gridHistory) {
    gridLimits.closest('[data-config-field]').after(gridHistory.closest('[data-config-field]'))
    gridHistory.phaseControl.linkLimits(gridLimits.phaseControl)
}

for (const editor of phaseEditors) {
    if (editor.dataset.phaseEditor !== 'historical_measurement') continue
    const row = editor.closest('[data-config-field]')
    row.dataset.searchLabel = 'Measurements'
    row.querySelector('.config-col-key label').textContent = 'Measurements'
    const help = row.querySelector('[data-help-content]')
    if (help) help.textContent = measurementHelp + ' ' + help.textContent
    row.querySelector('[data-help-trigger]')?.setAttribute('aria-label', 'Toggle help for Measurements')
    const group = row.closest('.config-grid')
    const source = group.querySelector('[data-phase-editor="phase_connection"]')
    if (!source) continue
    source.closest('[data-config-field]').after(row)
    linkPhaseFields(source.phaseControl, editor.phaseControl, row)
    source.phaseControl.addEventListener('change', editor.syncPhase)
}

initializeModelLists()
initializeSchedules()
document.querySelectorAll('[data-simple-model-table]').forEach(editor => {
    const itemSchema = JSON.parse(editor.querySelector('[data-simple-model-schema]').textContent)
    const schema = {type: 'array', title: editor.dataset.label, items: itemSchema, $defs: itemSchema.$defs || {}}
    const value = JSON.parse(editor.querySelector('[data-simple-model-initial]').textContent)
    initializeSchemaEditor(editor, value || [], schema)
})
document.querySelectorAll('[data-report-entity-list]').forEach(editor => {
    const schema = {type: 'array', title: editor.dataset.label, items: {type: 'string', 'x-ui-widget-filter': editor.dataset.filter, 'x-supported-units': 'Wh / kWh / MWh'}}
    const value = JSON.parse(editor.querySelector('[data-entity-list-initial]').textContent)
    initializeSchemaEditor(editor, value, schema)
})

form.addEventListener('submit', event => {
    // Keep the native spinner increment while accepting manually entered precision.
    const steppedInputs = [...form.querySelectorAll('input[type="number"][data-advisory-step]')]
        .filter(input => input.willValidate && input.validity.stepMismatch)
    steppedInputs.forEach(input => { input.step = 'any' })
    const valid = form.reportValidity()
    steppedInputs.forEach(input => { input.step = input.dataset.advisoryStep })
    if (!valid) {
        event.preventDefault()
        return
    }

    let firstInvalid = null
    for (const editor of phaseEditors) {
        if (!editor.syncPhase()) firstInvalid ||= editor
    }
    document.querySelectorAll('[data-simple-model-table]').forEach(editor => {
        if (!syncSchemaEditor(editor)) firstInvalid ||= editor
    })
    document.querySelectorAll('[data-model-list]').forEach(list => {
        const values = []
        list.querySelectorAll('[data-model-item-index]').forEach(card => {
            const editor = card.querySelector('[data-schema-editor]')
            if (syncSchemaEditor(editor)) {
                values.push(JSON.parse(editor.querySelector('[data-json-output]').value))
            } else {
                firstInvalid ||= card
            }
        })
        list.querySelector('input[name]').value = JSON.stringify(values)
    })
    if (firstInvalid) {
        event.preventDefault()
        const toggle = firstInvalid.querySelector('[data-model-item-toggle]')
        if (toggle?.getAttribute('aria-expanded') === 'false') toggle.click()
        let section = firstInvalid.closest('details')
        while (section) {
            section.open = true
            section = section.parentElement.closest('details')
        }
        firstInvalid.scrollIntoView({block: 'center'})
        firstInvalid.querySelector('[data-json-error]').setAttribute('tabindex', '-1')
        firstInvalid.querySelector('[data-json-error]').focus()
    }
})

function setSectionsOpen(open) {
    const accordion = document.getElementById('config-accordion')
    accordion.querySelectorAll('details').forEach(section => {
        section.open = open
    })
    accordion.querySelectorAll(`[data-model-item-toggle][aria-expanded="${!open}"]`).forEach(toggle => toggle.click())
}
document.getElementById('config-open-all').addEventListener('click', () => setSectionsOpen(true))
document.getElementById('config-close-all').addEventListener('click', () => setSectionsOpen(false))

form.addEventListener('click', event => {
    const remove = event.target.closest('[data-date-map-remove]')
    if (remove) {
        remove.closest('[data-date-map-row]').remove()
        return
    }
    const add = event.target.closest('[data-date-map-add]')
    if (!add) return
    const map = add.closest('[data-date-map]')
    const rows = map.querySelector('[data-date-map-rows]')
    const index = Number(map.dataset.nextIndex)
    map.dataset.nextIndex = String(index + 1)
    const row = document.createElement('div')
    row.className = 'row g-2 align-items-start'
    row.dataset.dateMapRow = ''
    const dateCell = document.createElement('div')
    dateCell.className = 'col-5'
    const dateInput = document.createElement('input')
    dateInput.className = 'form-control'
    dateInput.type = 'text'
    dateInput.placeholder = 'YYYY-MM-DD'
    dateInput.setAttribute('aria-label', 'Effective date')
    dateInput.name = `${map.dataset.path}::date:${index}`
    dateCell.append(dateInput)

    const valueCell = document.createElement('div')
    valueCell.className = 'col-7'
    const valueInput = document.createElement('input')
    valueInput.className = 'form-control'
    valueInput.type = 'number'
    valueInput.step = 'any'
    valueInput.setAttribute('aria-label', 'Amount')
    valueInput.name = `${map.dataset.path}::value:${index}`
    const valueGroup = document.createElement('div')
    valueGroup.className = 'input-group'
    valueGroup.append(valueInput)
    if (map.dataset.unit) {
        const unit = document.createElement('span')
        unit.className = 'input-group-text'
        unit.textContent = map.dataset.unit
        valueGroup.append(unit)
    }
    valueCell.append(valueGroup)

    const removeButton = document.createElement('button')
    removeButton.className = 'input-group-btn btn-outline theme-danger'
    removeButton.type = 'button'
    removeButton.dataset.dateMapRemove = ''
    removeButton.setAttribute('aria-label', 'Remove date')
    removeButton.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>'
    valueGroup.append(removeButton)
    row.append(dateCell, valueCell)
    rows.append(row)
})

function configControl(path) {
    return form.querySelector(`[data-config-path=${CSS.escape(JSON.stringify(path))}]:enabled`)
}

function configControlValue(control) {
    if (control.type === 'checkbox') return String(control.checked)
    return control.selectedOptions?.[0]?.dataset.defaultValue ?? control.value
}

function updateConditionalFields() {
    document.querySelectorAll('[data-ui-rule]').forEach(wrapper => {
        const rawRule = wrapper.dataset.uiRule
        if (!rawRule) return
        let rule
        try {
            rule = JSON.parse(rawRule)
        } catch {
            return
        }
        if (!rule || !rule.scope) return
        const control = configControl(rule.scope)
        if (!control) return

        const value = configControlValue(control)
        const schema = rule.schema || {}
        let matches = true
        if (Object.hasOwn(schema, 'const')) matches = value === asText(schema.const)
        if (Array.isArray(schema.enum)) matches = schema.enum.some(option => value === asText(option))
        const visible = String(rule.effect).toUpperCase() === 'HIDE' ? !matches : matches
        wrapper.hidden = !visible
        wrapper.querySelectorAll('input, select, textarea').forEach(input => {
            input.disabled = !visible
        })
    })

    form.querySelectorAll('[data-placeholder-rule]').forEach(input => {
        const rule = JSON.parse(input.dataset.placeholderRule)
        const engine = configControl(rule.engine_path)
        if (!engine) return
        const other = rule.requires_empty && configControl(rule.requires_empty)
        const selectedEngine = configControlValue(engine)
        const defaultValue = !other?.value && Object.hasOwn(rule.by_engine, selectedEngine)
            ? rule.by_engine[selectedEngine]
            : null
        input.placeholder = defaultValue === null ? '[Not set]' : `[Not set, defaults to:] ${defaultValue}`
    })
}

form.addEventListener('input', updateConditionalFields)
form.addEventListener('change', updateConditionalFields)
updateConditionalFields()

new TomSelect(search, {
    maxItems: 1,
    maxOptions: 20,
    closeAfterSelect: true,
    openOnFocus: false,
    searchField: [
        { field: 'text', weight: 5 },
        { field: 'name', weight: 4 },
        { field: 'context', weight: 2 },
        { field: 'help', weight: 1 },
    ],
    render: {
        option: (option, escape) => `<div>${escape(option.text)}<div class="small fg-3">${escape(option.context)}</div></div>`,
        no_results: () => '<div class="no-results" role="status">No matching settings</div>',
    },
    onFocus() {
        this.clearOptions()
        this.addOptions(searchOptions())
    },
    onItemAdd(value) {
        const field = this.options[value].field
        queueMicrotask(() => {
            this.clear(true)
            focusField(field)
        })
    },
}).enable()
