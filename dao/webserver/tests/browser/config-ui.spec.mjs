import { test, expect } from '@playwright/test'

const pageErrors = new WeakMap()
const field = (page, path) => page.locator('[data-config-field]').filter({
  has: page.locator(`[data-config-path='${JSON.stringify(path)}']`),
})
const list = (page, path) => field(page, path).locator('[data-model-list]')
const itemField = (item, key) => item.locator(`[data-model-key='${key}']`).first()

async function saveAndReload(page) {
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Config updated successfully' })).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
}

test.beforeEach(async ({ page, request }) => {
  expect((await request.post('/__test__/reset-config')).ok()).toBe(true)
  const errors = []
  pageErrors.set(page, errors)
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/v2/config-ui')
})

test.afterEach(async ({ page }) => {
  expect(pageErrors.get(page)).toEqual([])
})

test('sections start collapsed, expand together, and expose help', async ({ page }) => {
  const openAll = page.getByRole('button', { name: 'Open all', exact: true })
  const closeAll = page.getByRole('button', { name: 'Close all', exact: true })
  await expect(openAll).toBeVisible()
  await expect(closeAll).toBeVisible()
  const dao = page.locator('details').filter({ has: page.locator('summary > span', { hasText: /^DAO$/ }) })
  await expect(dao).not.toHaveAttribute('open', '')
  await dao.locator(':scope > summary').click()
  await expect(dao).toHaveAttribute('open', '')
  const help = dao.locator('[data-help-trigger]').first()
  await help.click()
  await expect(help).toHaveAttribute('aria-expanded', 'true')
  await expect(dao.locator('[data-help-content]').first()).toBeVisible()
  const accordion = page.locator('#config-accordion')
  await closeAll.click()
  await expect(accordion.locator('details[open]')).toHaveCount(0)
  await openAll.click()
  await expect(accordion.locator('details:not([open])')).toHaveCount(0)
  await openAll.click()
  await expect(accordion.locator('details:not([open])')).toHaveCount(0)
  await closeAll.click()
  await expect(accordion.locator('details[open]')).toHaveCount(0)
})

test('subsections start collapsed and can be opened independently', async ({ page }) => {
  const subsection = page.locator('#config-accordion details.config-subsection').first()
  const section = subsection.locator('xpath=ancestor::details[contains(@class, "accordion-item")]')
  await section.locator(':scope > summary').click()
  await expect(subsection).not.toHaveAttribute('open', '')
  await subsection.locator(':scope > summary').click()
  await expect(subsection).toHaveAttribute('open', '')
  await subsection.locator(':scope > summary').click()
  await expect(subsection).not.toHaveAttribute('open', '')
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await expect(page.locator('#config-accordion details:not([open])')).toHaveCount(0)
})

test('database placeholders follow the engine and clearing an override restores the default', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const engine = field(page, ['dao', 'db', 'engine']).locator('select')
  const database = field(page, ['dao', 'db', 'database']).locator('input')
  const directory = field(page, ['dao', 'db', 'db_path']).locator('input')
  const port = field(page, ['dao', 'db', 'port']).locator('input')
  const server = field(page, ['dao', 'db', 'server']).locator('input')
  const haDatabase = field(page, ['homeassistant', 'db', 'database']).locator('input')

  await expect(database).toHaveValue('')
  await expect(database).toHaveAttribute('placeholder', 'day_ahead.db [DEFAULT]')
  await expect(haDatabase).toHaveAttribute('placeholder', 'home-assistant_v2.db [DEFAULT]')
  await directory.fill('')
  await expect(directory).toHaveAttribute('placeholder', '../data [DEFAULT]')
  await database.fill('custom.db')
  await expect(directory).toHaveAttribute('placeholder', '[Not set]')
  await saveAndReload(page)
  await expect(database).toHaveValue('custom.db')

  await database.fill('')
  await saveAndReload(page)
  await expect(database).toHaveValue('')
  await expect(database).toHaveAttribute('placeholder', 'day_ahead.db [DEFAULT]')
  await expect(directory).toHaveAttribute('placeholder', '../data [DEFAULT]')

  await engine.selectOption('mysql')
  await expect(database).toHaveAttribute('placeholder', 'day_ahead [DEFAULT]')
  await expect(port).toHaveAttribute('placeholder', '3306 [DEFAULT]')
  await expect(server).toHaveAttribute('placeholder', 'core-mariadb [DEFAULT]')
  await expect(haDatabase).toHaveAttribute('placeholder', 'home-assistant_v2.db [DEFAULT]')
  await engine.selectOption('postgresql')
  await expect(port).toHaveAttribute('placeholder', '5432 [DEFAULT]')
  await expect(server).toHaveAttribute('placeholder', '[Not set]')
  await engine.selectOption('')
  await expect(directory).toBeVisible()
  await expect(database).toHaveAttribute('placeholder', 'day_ahead.db [DEFAULT]')
})

test('configuration search matches help, descriptions, labels, and field names', async ({ page }) => {
  const search = page.getByRole('combobox', { name: 'Search configuration' })
  const interval = field(page, ['optimize', 'interval']).locator('select')
  const maxGap = field(page, ['optimize', 'max_gap']).locator('[data-max-gap-input]')

  await search.fill('quarter-hourly')
  await page.getByRole('option', { name: /^Interval Optimization/ }).click()
  await expect(interval).toBeFocused()
  await expect(search).toHaveValue('')

  await search.fill('absolute for the optimizer')
  await expect(page.getByRole('option', { name: /^Max gap Optimization/ })).toBeVisible()
  await search.press('Escape')
  await expect(search).toHaveAttribute('aria-expanded', 'false')

  for (const query of ['Max gap', 'max_gap']) {
    await search.fill(query)
    await expect(page.getByRole('option', { name: /^Max gap Optimization/ })).toBeVisible()
    await search.press('Enter')
    await expect(maxGap).toBeFocused()
  }
})

test('configuration search opens collapsed model items and focuses the matching control', async ({ page }) => {
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const toggle = battery.locator('[data-model-item-toggle]')
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await toggle.click()
  await page.getByRole('button', { name: 'Close all', exact: true }).click()

  const search = page.getByRole('combobox', { name: 'Search configuration' })
  await search.fill('battery upper_limit')
  await page.getByRole('option', { name: /Upper limit.*Battery/i }).first().click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(itemField(battery, 'upper_limit').locator(':is([data-flex-fixed], [data-flex-entity]):enabled')).toBeFocused()
})

test('a section containing only a vehicle list opens directly to its controls', async ({ page }) => {
  const ev = page.locator('#config-accordion > details').filter({ has: page.locator('summary > span', { hasText: /^EV$/ }) })
  await ev.locator(':scope > summary').click()
  await expect(list(page, ['electric_vehicle'])).toBeVisible()
  await expect(ev.locator('summary').filter({ hasText: /^Electric vehicle$/ })).toHaveCount(0)
})

test('EV capacity displays its unit', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const vehicles = list(page, ['electric_vehicle'])
  if (await vehicles.locator('[data-model-item-index]').count() === 0) {
    await vehicles.locator('[data-model-list-add]').click()
  }
  const capacity = itemField(vehicles.locator('[data-model-item-index]').first(), 'capacity')
  await expect(capacity.locator('.input-group-text')).toHaveText('kWh')
})

test('battery capacity uses tenths and flex controls explain the toggle', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  await expect(itemField(battery, 'capacity').locator('input[type="number"]')).toHaveAttribute('step', '0.1')
  await expect(itemField(battery, 'upper_limit').locator('[data-flex-toggle]')).toHaveAttribute('title', 'Use an entity instead of a fixed value')
  await expect(battery.getByText('Type an entity ID or focus this field to load Home Assistant suggestions.')).toHaveCount(0)
})

test('optional text settings can be edited and cleared directly', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const on = itemField(battery, 'entity_set_operating_mode_on')
  const off = itemField(battery, 'entity_set_operating_mode_off')
  const onInput = on.locator('input[type="text"]')
  const offInput = off.locator('input[type="text"]')
  const solar = list(page, ['solar']).locator('[data-model-item-index]').first()
  const trainingStart = itemField(solar, 'ml_training_start_date')
  const trainingStartInput = trainingStart.locator('input[type="text"]')
  const service = field(page, ['boiler', 'activate_service']).locator('input[type="text"]')

  for (const row of [on, off, trainingStart]) await expect(row.locator('select')).toHaveCount(0)
  for (const input of [onInput, offInput, trainingStartInput, service]) {
    await expect(input).toHaveAttribute('placeholder', '[Not set]')
  }
  await expect(onInput).toHaveValue('Aan')
  await expect(offInput).toHaveValue('Uit')
  await onInput.fill('auto')
  await offInput.fill('')
  await trainingStartInput.fill('')
  await saveAndReload(page)
  await expect(onInput).toHaveValue('auto')
  await expect(offInput).toHaveValue('')
  await expect(trainingStartInput).toHaveValue('')
})

test('model list items fold independently without losing edits', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const tariffs = list(page, ['prices', 'tariffs'])
  const items = tariffs.locator('[data-model-item-index]')
  const first = items.first()
  const second = items.nth(1)
  const date = first.locator('[data-model-key="from"] input')
  await date.fill('2025-02-03')
  await first.locator('[data-model-item-toggle]').click()
  await expect(first.locator('[data-schema-editor]')).toBeHidden()
  await expect(second.locator('[data-schema-editor]')).toBeVisible()
  await first.locator('[data-model-item-toggle]').click()
  await expect(date).toHaveValue('2025-02-03')
})

test('optional EV costs use a single numeric field with units', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const vehicles = list(page, ['electric_vehicle'])
  if (await vehicles.locator('[data-model-item-index]').count() === 0) await vehicles.locator('[data-model-list-add]').click()
  const vehicle = vehicles.locator('[data-model-item-index]').first()
  for (const [key, unit, step] of [['switch_cost', "euro/switch to 'on'", '0.01'], ['low_soc_cost', 'euro/kWh.hour', '0.001']]) {
    const row = itemField(vehicle, key)
    const input = row.locator('input[type="number"]')
    await expect(input).toHaveAttribute('placeholder', '[Not set]')
    await expect(input).toHaveAttribute('step', step)
    await expect(row.locator('[data-optional-value]')).toHaveCount(0)
    await expect(row.locator('.input-group-text')).toHaveText(unit)
    await input.fill('')
    expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0][key]).toBeNull()
    await input.fill('0.05')
    expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0][key]).toBe(0.05)
  }
})

test('optional EV entity fields use one input and preserve empty values', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'input_boolean.charge_now', friendly_name: 'Charge now' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const vehicles = list(page, ['electric_vehicle'])
  if (await vehicles.locator('[data-model-item-index]').count() === 0) await vehicles.locator('[data-model-list-add]').click()
  const vehicle = vehicles.locator('[data-model-item-index]').first()
  for (const [key, entity] of [
    ['entity_instant_start', 'input_boolean.charge_now'],
    ['entity_instant_level', 'input_number.charge_level'],
  ]) {
    const row = itemField(vehicle, key)
    const input = row.locator('input[type="text"]')
    await expect(row.locator('[data-optional-value]')).toHaveCount(0)
    await expect(input).toHaveAttribute('placeholder', '[Not set]')
    await expect(row.locator('[data-ha-refresh]')).toHaveCount(1)
    await input.fill(entity)
    expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0][key]).toBe(entity)
    await input.fill('')
    expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0][key]).toBeNull()
  }
  const start = itemField(vehicle, 'entity_instant_start')
  await start.locator('input[type="text"]').fill('charge_now')
  await start.getByRole('button', { name: 'Charge now (input_boolean.charge_now)' }).click()
  expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0].entity_instant_start).toBe('input_boolean.charge_now')
})

test('EV charge stages can be edited as table rows', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const vehicles = list(page, ['electric_vehicle'])
  if (await vehicles.locator('[data-model-item-index]').count() === 0) await vehicles.locator('[data-model-list-add]').click()
  const stages = itemField(vehicles.locator('[data-model-item-index]').first(), 'charge_stages')
  await expect(stages.locator('table th')).toHaveText(['Ampere', 'Efficiency'])
  const rows = stages.locator('tbody tr')
  const originalCount = await rows.count()
  await stages.locator('[data-schema-array-add]').click()
  const row = rows.nth(originalCount)
  await row.getByRole('spinbutton', { name: 'Ampere' }).fill('16')
  await row.getByRole('spinbutton', { name: 'Efficiency' }).fill('0.9')
  const saved = JSON.parse(await vehicles.locator('input[name]').inputValue())[0].charge_stages
  expect(saved.at(-1)).toMatchObject({ ampere: 16, efficiency: 0.9 })
  await row.getByRole('button', { name: 'Remove item' }).click()
  await expect(rows).toHaveCount(originalCount)
})

test('battery charge and discharge stages use tables', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  for (const [key, label] of [['charge_stages', 'Add charge stage'], ['discharge_stages', 'Add discharge stage']]) {
    const stages = itemField(battery, key)
    await expect(stages.locator('table th')).toHaveText(['Power', 'Efficiency'])
    await expect(stages.getByRole('button', { name: label })).toBeVisible()
  }
})

test('battery reduced hours can be edited as time windows', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const batteries = list(page, ['battery'])
  const battery = batteries.locator('[data-model-item-index]').first()
  const windows = itemField(battery, 'reduced_hours')
  await expect(windows.getByRole('columnheader')).toHaveText(['From', 'Till', 'Power'])
  const rows = windows.locator('[data-schema-array-row]')
  const originalCount = await rows.count()
  await windows.locator('[data-schema-array-add]').click()
  const added = rows.nth(originalCount)
  await itemField(added, 'from').getByRole('spinbutton').fill('1200')
  await itemField(added, 'till').getByRole('spinbutton').fill('1300')
  await itemField(added, 'power').getByRole('spinbutton').fill('1000')
  await saveAndReload(page)
  expect(JSON.parse(await batteries.locator('input[name]').inputValue())[0].reduced_hours.at(-1))
    .toEqual({ from: 1200, till: 1300, power: 1000 })
  await added.getByRole('button', { name: 'Remove item' }).click()
  await saveAndReload(page)
  await expect(rows).toHaveCount(originalCount)
})

test('heating stages and COP curve use tables without clone buttons', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  for (const name of ['stages', 'cop_temperature_curve']) {
    const table = field(page, ['heating', name]).locator('[data-simple-model-table]')
    await expect(table.locator('table')).toBeVisible()
    await expect(table.locator('[data-model-item-clone]')).toHaveCount(0)
    await expect(table.locator('[data-schema-array-add]')).toBeVisible()
  }
})

test('machine program power values have a delete button in their input group', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const machines = list(page, ['machines'])
  const power = machines.locator('[data-model-key="programs"] [data-model-key="power"]').first()
  await power.locator('[data-schema-array-add]').click()
  const row = power.locator('[data-schema-array-row]').last()
  await expect(row.locator('.input-group > input[type="number"]')).toHaveCount(1)
  await expect(row.locator('.input-group > button.input-group-btn.btn-outline.theme-danger[data-schema-array-remove]')).toHaveCount(1)
})

test('weather history source can be unset', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const history = field(page, ['meteo', 'history_source']).locator('select')
  await expect(history.locator('option').first()).toHaveText('[Not set]')
  await history.selectOption('')
  await saveAndReload(page)
  await expect(history).toHaveValue('')
})

test('EV charge scheduler is editable in a table', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const vehicles = list(page, ['electric_vehicle'])
  if (await vehicles.locator('[data-model-item-index]').count() === 0) await vehicles.locator('[data-model-list-add]').click()
  const scheduler = itemField(vehicles.locator('[data-model-item-index]').first(), 'charge_scheduler')
  const optional = scheduler.locator('[data-optional-value]')
  if (await optional.count()) await optional.selectOption('set')
  await expect(scheduler.locator('table th')).toHaveCount(3)
  const margin = scheduler.locator('[data-model-key="level_margin"] input[type="number"]')
  await margin.fill('4')
  const value = JSON.parse(await vehicles.locator('input[name]').inputValue())[0].charge_scheduler
  expect(value.level_margin).toBe(4)
})

test('connection edits survive save and reload', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const address = field(page, ['homeassistant', 'address']).locator('input')
  await address.fill('http://saved.local:8123')
  await saveAndReload(page)
  await expect(address).toHaveValue('http://saved.local:8123')
})

test('HA-fetched settings show a placeholder', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  for (const name of ['time_zone', 'country']) {
    await expect(field(page, ['dao', name]).locator('input')).toHaveAttribute('placeholder', 'Fetched from HA')
  }
})

test('Home Assistant suggestions use the returned entities and filter by domain', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'sensor.boiler_temp', friendly_name: 'Boiler temperature' },
    { entity_id: 'switch.boiler', friendly_name: 'Boiler switch' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const input = page.locator('[data-ha-entity-picker] input[type="text"]:visible').first()
  const picker = input.locator('xpath=ancestor::*[@data-ha-entity-picker]')
  await picker.evaluate(el => { el.dataset.domainFilter = 'sensor' })
  await input.fill('')
  await expect(page.locator('#config-message')).toBeHidden()
  const choice = picker.getByRole('button', { name: 'Boiler temperature (sensor.boiler_temp)' })
  await expect(choice).toBeVisible()
  await choice.click()
  await expect(input).toHaveValue('sensor.boiler_temp')
  await expect(choice).toBeHidden()
})

test('grid balance switch suggests input booleans', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'input_boolean.balanceer_grid', friendly_name: 'Balanceer grid' },
    { entity_id: 'sensor.grid_power', friendly_name: 'Grid power' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const picker = field(page, ['grid', 'entity_balance_switch']).locator('[data-ha-entity-picker]')
  const input = picker.locator('input[type="text"]')
  await input.fill('')
  await expect(picker.getByRole('button', { name: 'Balanceer grid (input_boolean.balanceer_grid)' })).toBeVisible()
  await expect(picker.getByRole('button', { name: 'Grid power (sensor.grid_power)' })).toHaveCount(0)
})

test('suggestions filter using the existing field value on focus', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'input_boolean.balanceer_grid', friendly_name: 'Balanceer grid' },
    { entity_id: 'input_boolean.other', friendly_name: 'Other' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const picker = field(page, ['grid', 'entity_balance_switch']).locator('[data-ha-entity-picker]')
  const input = picker.locator('input[type="text"]')
  await input.fill('balanceer')
  await input.blur()
  await input.focus()
  await expect(picker.getByRole('button', { name: 'Balanceer grid (input_boolean.balanceer_grid)' })).toBeVisible()
  await expect(picker.getByRole('button', { name: 'Other (input_boolean.other)' })).toHaveCount(0)
})

test('report sensors use editable entity lists and a single CO2 sensor', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'sensor.grid_meter', friendly_name: 'Grid meter', unit: 'Wh' },
    { entity_id: 'sensor.co2', friendly_name: 'CO2' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const grid = field(page, ['report', 'entities_grid_consumption'])
  await expect(grid.locator('[data-schema-array-add] .bi-plus')).toHaveCount(1)
  await grid.locator('[data-schema-array-add]').click()
  const row = grid.locator('[data-schema-array-row]').last()
  await expect(row.locator('.input-group > button.input-group-btn.btn-outline.theme-danger[data-schema-array-remove] .bi-trash')).toHaveCount(1)
  await expect(row.locator('[data-ha-refresh] i.bi-magic')).toHaveCount(1)
  await row.locator('input[type="text"]').focus()
  await row.getByRole('button', { name: 'Grid meter (sensor.grid_meter)' }).click()
  await expect(grid.locator('[data-json-output]')).toHaveValue(/sensor\.grid_meter/)
  await expect(row.locator('.input-group-text[data-supported-units]')).toHaveText('Wh / kWh / MWh')
  await row.locator('[data-schema-array-remove]').click()
  await expect(grid.locator('[data-json-output]')).not.toHaveValue(/sensor\.grid_meter/)
  const co2 = field(page, ['report', 'co2_intensity_sensor'])
  await expect(co2.locator('input[type="text"]')).toHaveCount(1)
  await expect(co2.locator('[data-schema-array-add]')).toHaveCount(0)
})

test('strategy supports fixed choices and Home Assistant entities', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const strategy = field(page, ['optimize', 'strategy'])
  const select = strategy.locator('[data-flex-enum-fixed]')
  const entity = strategy.locator('[data-flex-enum-entity]')
  const toggle = strategy.locator('[data-flex-enum-toggle]')
  await select.selectOption('minimize consumption')
  await saveAndReload(page)
  await expect(select).toHaveValue('minimize consumption')
  await toggle.check()
  await entity.fill('input_select.optimization_strategy')
  await saveAndReload(page)
  await expect(toggle).toBeChecked()
  await expect(entity).toHaveValue('input_select.optimization_strategy')
  await toggle.uncheck()
  await expect(select).toBeEnabled()
})

test('numeric limits validate fixed values without restricting entity IDs', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const gap = field(page, ['optimize', 'max_gap'])
  const input = gap.locator('[data-max-gap-input]')
  await expect(input).toHaveAttribute('min', '0')
  await input.fill('0')
  expect(await input.evaluate(el => el.checkValidity())).toBe(false)
  await input.fill('0.00001')
  expect(await input.evaluate(el => el.checkValidity())).toBe(true)
  await gap.locator('[data-max-gap-toggle]').check()
  await input.fill('sensor.optimizer_gap')
  expect(await input.evaluate(el => el.checkValidity())).toBe(true)
  const port = field(page, ['dao', 'dashboard_port']).locator('input')
  await expect(port).toHaveAttribute('min', '1024')
  await expect(port).toHaveAttribute('max', '65535')
})

test('boiler and nested flex settings switch between fixed and entity values', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const cop = field(page, ['boiler', 'cop'])
  const toggle = cop.locator('[data-max-gap-toggle]')
  const input = cop.locator('[data-max-gap-input]')
  await expect(toggle).not.toBeChecked()
  await expect(input).toHaveAttribute('type', 'number')
  await toggle.check()
  await input.fill('sensor.boiler_cop')
  await expect(input).toHaveAttribute('type', 'text')
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const limit = itemField(battery, 'upper_limit')
  await limit.locator('[data-flex-toggle]').check()
  await limit.locator('[data-flex-entity]').fill('sensor.battery_limit')
  expect(JSON.parse(await list(page, ['battery']).locator('input[name]').inputValue())[0].upper_limit).toBe('sensor.battery_limit')
  await limit.locator('[data-flex-toggle]').uncheck()
  await expect(limit.locator('[data-flex-fixed]')).toBeVisible()
})

test('configuration search focuses the XGBoost YAML editor and edits survive save', async ({ page }) => {
  const parameters = field(page, ['dao', 'xgboost', 'parameters'])
  await expect(parameters.locator('.monaco-editor')).toBeAttached()
  await page.getByRole('combobox', { name: 'Search configuration' }).fill('xgboost parameters')
  await page.getByRole('option', { name: /^Parameters.*Xgboost/i }).click()
  await expect(parameters.locator('.monaco-editor :focus')).toHaveCount(1)
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.insertText('max_depth: 6\nn_estimators: 20')
  await saveAndReload(page)
  expect(JSON.parse(await parameters.locator('textarea[data-config-path]').inputValue())).toEqual({ max_depth: 6, n_estimators: 20 })
})

test('existing battery edits apply missing defaults and survive save', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const name = itemField(battery, 'name').locator('input')
  await name.fill('Renamed battery')
  await expect(battery.locator('[data-json-error]')).toBeEmpty()
  await saveAndReload(page)
  await expect(name).toHaveValue('Renamed battery')
  await expect(battery.locator('[data-json-error]')).toBeEmpty()
})

test('invalid device values block submission instead of saving stale data', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  await itemField(battery, 'capacity').locator('input').fill('')
  let submissions = 0
  page.on('request', request => { if (request.method() === 'POST') submissions += 1 })
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await expect(battery.locator('[data-json-error]')).toContainText('Number values cannot be empty')
  expect(submissions).toBe(0)
  await page.reload()
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await expect(itemField(battery, 'capacity').locator('input')).toHaveValue('28')
})

test('tariff effective dates use the saved key and persist edits', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const tariffs = list(page, ['prices', 'tariffs'])
  const date = tariffs.locator('[data-model-item-index]').first().locator('[data-model-key="from"] input')
  await expect(date).toHaveValue('2025-01-01')
  await date.fill('2025-02-01')
  await saveAndReload(page)
  await expect(date).toHaveValue('2025-02-01')
  const submitted = JSON.parse(await tariffs.locator('input[name]').inputValue())
  expect(submitted[0].from).toBe('2025-02-01')
  expect(submitted[0]).not.toHaveProperty('from_date')
})

test('new tariff periods can be added and removed', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const tariffs = list(page, ['prices', 'tariffs'])
  await tariffs.locator('[data-model-list-add]').click()
  const added = tariffs.locator('[data-model-item-index]').last()
  await added.locator('[data-model-key="from"] input').fill('2027-01-01')
  await saveAndReload(page)
  await expect(tariffs.locator('[data-model-item-index]')).toHaveCount(3)
  await tariffs.locator('[data-model-item-index]').last().locator('[data-model-item-remove]').click()
  await saveAndReload(page)
  await expect(tariffs.locator('[data-model-item-index]')).toHaveCount(2)
  await tariffs.locator('[data-model-item-remove]').last().click()
  await expect(tariffs.locator('[data-model-item-remove]')).toBeDisabled()
  await saveAndReload(page)
  await expect(tariffs.locator('[data-model-item-index]')).toHaveCount(1)
})

test('cloning a tariff copies unsaved edits and saves independently', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const tariffs = list(page, ['prices', 'tariffs'])
  const items = tariffs.locator('[data-model-item-index]')
  const before = await items.count()
  await items.first().locator('[data-model-key="from"] input').fill('2025-02-01')
  await items.first().locator('[data-model-item-clone]').click()
  await expect(items).toHaveCount(before + 1)
  await expect(items.nth(1).locator('[data-model-key="from"] input')).toHaveValue('2025-02-01')
  await items.nth(1).locator('[data-model-key="from"] input').fill('2026-02-01')
  await saveAndReload(page)
  await expect(items).toHaveCount(before + 1)
  await expect(items.first().locator('[data-model-key="from"] input')).toHaveValue('2025-02-01')
  await expect(items.nth(1).locator('[data-model-key="from"] input')).toHaveValue('2026-02-01')
})

test('cloning preserves invalid edits in other blocks', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const batteries = list(page, ['battery'])
  const item = batteries.locator('[data-model-item-index]').first()
  await itemField(item, 'capacity').locator('input').fill('')
  const before = await batteries.locator('[data-model-item-index]').count()
  await item.locator('[data-model-item-clone]').click()
  await expect(batteries.locator('[data-model-item-index]')).toHaveCount(before)
  await expect(item.locator('[data-json-error]')).toContainText('Number values cannot be empty')
})

test('schedule rows can be added, saved, and removed inline', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const schedule = page.locator('[data-schedule-list]')
  const before = await schedule.locator('[data-schedule-time]').count()
  await schedule.locator('[data-schedule-add]').click()
  await schedule.locator('[data-schedule-time]').last().fill('2359')
  await schedule.locator('[data-schedule-action]').last().selectOption('get_day_ahead_prices')
  await saveAndReload(page)
  await expect(schedule.locator('[data-schedule-time]')).toHaveCount(before + 1)
  await expect(schedule.locator('[data-schedule-time]').last()).toHaveValue('2359')
  await schedule.locator('[data-schedule-remove]').last().click()
  await saveAndReload(page)
  await expect(schedule.locator('[data-schedule-time]')).toHaveCount(before)
})
