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
  await expect(dao.locator(':scope > summary > [data-help-trigger]')).toHaveCount(0)
  await dao.locator(':scope > summary').click()
  await expect(dao).toHaveAttribute('open', '')
  const timeZone = field(page, ['dao', 'time_zone'])
  const help = timeZone.getByRole('button', { name: 'Toggle help for Time zone' })
  await help.click()
  await expect(help).toHaveAttribute('aria-expanded', 'true')
  const value = timeZone.locator(':scope > .config-col-value')
  const helpContent = value.locator(':scope > [data-help-content]:first-child')
  await expect(helpContent).toBeVisible()
  const helpBox = await helpContent.boundingBox()
  const inputBox = await value.locator('input').boundingBox()
  expect(helpBox.x).toBe(inputBox.x)
  expect(helpBox.y + helpBox.height).toBeLessThan(inputBox.y)
  const accordion = page.locator('#config-accordion')
  await closeAll.click()
  await expect(accordion.locator('details[open]')).toHaveCount(0)
  await openAll.click()
  await expect(accordion.locator('details:not([open])')).toHaveCount(0)
  await expect(accordion.locator('[data-model-item-toggle]').first()).toHaveAttribute('aria-expanded', 'true')
  await openAll.click()
  await expect(accordion.locator('details:not([open])')).toHaveCount(0)
  await expect(accordion.locator('[data-model-item-toggle][aria-expanded="false"]')).toHaveCount(0)
  await closeAll.click()
  await expect(accordion.locator('details[open]')).toHaveCount(0)
  await expect(accordion.locator('[data-model-item-toggle][aria-expanded="true"]')).toHaveCount(0)
})

test('subsections start collapsed and can be opened independently', async ({ page }) => {
  const subsection = page.locator('#config-accordion details.config-subsection').first()
  const section = subsection.locator('xpath=ancestor::details[contains(@class, "accordion-item")]')
  await section.locator(':scope > summary').click()
  await expect(subsection).not.toHaveAttribute('open', '')
  await subsection.locator(':scope > summary > .accordion-icon').click()
  await expect(subsection).toHaveAttribute('open', '')
  await subsection.locator(':scope > summary').click()
  await expect(subsection).not.toHaveAttribute('open', '')
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await expect(page.locator('#config-accordion details:not([open])')).toHaveCount(0)
})

test('opening subsection help expands the subsection and shows help above its fields', async ({ page }) => {
  const dao = page.locator('#config-accordion > details').filter({ has: page.locator('summary > span', { hasText: /^DAO$/ }) })
  await dao.locator(':scope > summary').click()
  const engine = field(page, ['dao', 'db', 'engine'])
  const subsection = engine.locator('xpath=parent::details')
  const toggle = subsection.locator(':scope > summary').getByRole('button', { name: 'Toggle help for Database' })
  const help = subsection.locator(':scope > summary + .config-help-content')
  await expect(subsection).not.toHaveAttribute('open', '')
  await expect(help).toBeHidden()

  await toggle.press('Enter')
  await expect(subsection).toHaveAttribute('open', '')
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(help).toBeVisible()
  await expect(help.getByRole('heading', { name: 'Day Ahead Database Configuration', level: 1 })).toBeVisible()
  await expect(subsection).toHaveCSS('border-inline-start-width', '2px')
  const topField = await field(page, ['dao', 'time_zone']).boundingBox()
  const nestedField = await engine.boundingBox()
  expect(nestedField.x).toBeGreaterThan(topField.x)

  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(help).toBeHidden()
  await expect(subsection).toHaveAttribute('open', '')
})

test('section and list headers show their own help above the settings', async ({ page }) => {
  const tariffs = field(page, ['prices', 'tariffs']).locator('xpath=parent::details')
  const pricing = tariffs.locator('xpath=ancestor::details[contains(@class, "accordion-item")]')
  const pricingHeader = pricing.locator(':scope > summary')
  const pricingToggle = pricingHeader.getByRole('button', { name: 'Toggle help for Pricing' })
  const pricingHelp = pricing.locator(':scope > .accordion-body > .config-help-content:first-child')
  await pricingToggle.click()
  await expect(pricing).toHaveAttribute('open', '')
  await expect(pricingHelp).toBeVisible()
  const title = pricingHelp.getByRole('heading', { name: 'Pricing & Tariff Configuration', level: 1 })
  const subheading = pricingHelp.getByRole('heading', { name: 'Price Components', level: 2 })
  await expect(title).toHaveCSS('font-size', '16px')
  await expect(subheading).toHaveCSS('font-size', '15px')
  await expect(pricingHelp.locator('ol strong').first()).toHaveText('Market price')
  await expect(pricingHelp.locator('pre > code')).toContainText('tariffs:')
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await pricingToggle.click()
  await expect(pricingHelp).toBeHidden()
  await expect(pricing).toHaveAttribute('open', '')

  const tariffsHeader = tariffs.locator(':scope > summary')
  for (const header of [pricingHeader, tariffsHeader]) {
    const [fold, help, label] = await Promise.all([
      header.locator(':scope > .accordion-icon').boundingBox(),
      header.locator(':scope > [data-help-trigger]').boundingBox(),
      header.locator(':scope > span').boundingBox(),
    ])
    expect(fold.x + fold.width).toBeLessThan(help.x)
    expect(help.x + help.width).toBeLessThan(label.x)
  }
  await expect(tariffs).not.toHaveAttribute('open', '')
  await tariffsHeader.getByRole('button', { name: 'Toggle help for Tariffs', exact: true }).click()
  const help = tariffs.locator(':scope > summary + .config-help-content')
  await expect(help).toBeVisible()
  await expect(help).toContainText('List of tariffs effective from specified dates')
  await expect(tariffs).toHaveAttribute('open', '')
})

test('model list and nested field help appear above their editors', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const batteryField = field(page, ['battery'])
  const batteriesSection = batteryField.locator('xpath=ancestor::details[contains(@class, "accordion-item")]')
  const batteriesToggle = batteriesSection.locator(':scope > summary').getByRole('button', { name: 'Toggle help for Batteries' })
  const batteriesHelp = batteriesSection.locator(':scope > .accordion-body > .config-help-content:first-child')
  await batteriesToggle.click()
  await expect(batteriesHelp).toBeVisible()
  await expect(batteriesHelp).toContainText('Battery Configuration')
  await batteriesToggle.click()
  await expect(batteriesHelp).toBeHidden()

  const batteries = list(page, ['battery'])
  const listHelp = batteries.locator('xpath=preceding-sibling::*[@data-help-content]')
  await expect(listHelp).toBeHidden()
  await batteryField.getByRole('button', { name: 'Toggle help for Battery', exact: true }).click()
  await expect(listHelp).toHaveText('Battery configurations')
  await expect(listHelp).toBeVisible()

  const battery = batteries.locator('[data-model-item-index]').first()
  const stages = itemField(battery, 'charge_stages')
  const stagesHelp = stages.locator(':scope > div > [data-help-content]:first-child')
  const stagesToggle = stages.getByRole('button', { name: 'Toggle help for Charge Stages', exact: true })
  await expect(stagesHelp).toBeHidden()
  await stagesToggle.click()
  await expect(stagesHelp.locator('p')).toHaveText(/^Power stages for charging/)
  await expect(stagesHelp).toBeVisible()

  const power = stages.getByRole('columnheader').first()
  const powerHelp = power.locator('[data-help-content]')
  await expect(powerHelp).toBeHidden()
  await power.getByRole('button', { name: 'Toggle help for Power' }).click()
  await expect(powerHelp).toHaveText(/^Power level for this charge/)
  await expect(powerHelp).toBeVisible()
  await stagesToggle.click()
  await expect(stagesHelp).toBeHidden()
  await expect(powerHelp).toBeVisible()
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
  await expect(database).toHaveAttribute('placeholder', '[Not set, defaults to:] day_ahead.db')
  await expect(haDatabase).toHaveAttribute('placeholder', '[Not set, defaults to:] home-assistant_v2.db')
  await directory.fill('')
  await expect(directory).toHaveAttribute('placeholder', '[Not set, defaults to:] ../data')
  await database.fill('custom.db')
  await expect(directory).toHaveAttribute('placeholder', '[Not set]')
  await saveAndReload(page)
  await expect(database).toHaveValue('custom.db')

  await database.fill('')
  await saveAndReload(page)
  await expect(database).toHaveValue('')
  await expect(database).toHaveAttribute('placeholder', '[Not set, defaults to:] day_ahead.db')
  await expect(directory).toHaveAttribute('placeholder', '[Not set, defaults to:] ../data')

  await engine.selectOption('mysql')
  await expect(database).toHaveAttribute('placeholder', '[Not set, defaults to:] day_ahead')
  await expect(port).toHaveAttribute('placeholder', '[Not set, defaults to:] 3306')
  await expect(server).toHaveAttribute('placeholder', '[Not set, defaults to:] core-mariadb')
  await expect(haDatabase).toHaveAttribute('placeholder', '[Not set, defaults to:] home-assistant_v2.db')
  await engine.selectOption('postgresql')
  await expect(port).toHaveAttribute('placeholder', '[Not set, defaults to:] 5432')
  await expect(server).toHaveAttribute('placeholder', '[Not set]')
  await engine.selectOption('')
  await expect(directory).toBeVisible()
  await expect(database).toHaveAttribute('placeholder', '[Not set, defaults to:] day_ahead.db')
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
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')

  const search = page.getByRole('combobox', { name: 'Search configuration' })
  await search.fill('battery upper_limit')
  await page.getByRole('option', { name: /Upper limit.*Battery/i }).first().click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(itemField(battery, 'upper_limit').locator(':is([data-flex-fixed], [data-flex-entity]):enabled')).toBeFocused()
})

test('a section containing only a machine list opens directly to its controls', async ({ page }) => {
  const machines = list(page, ['machines'])
  const section = page.locator('#config-accordion > details').filter({ has: machines })
  await section.locator(':scope > summary').click()
  await expect(machines).toBeVisible()
  await expect(section.locator('details.config-subsection')).toHaveCount(0)
})

test('EV groups vehicles, chargers and charger groups in separate subsections', async ({ page }) => {
  const ev = page.locator('#config-accordion > details').filter({ has: page.locator('summary > span', { hasText: /^EV$/ }) })
  await ev.locator(':scope > summary').click()
  for (const [key, label] of [['electric_vehicle', 'Electric vehicle'], ['chargers', 'Chargers'], ['charger_groups', 'Charger groups']]) {
    const controls = list(page, [key])
    const section = ev.locator('details.config-subsection').filter({ has: controls })
    const heading = section.locator(':scope > summary')
    await expect(heading).toContainText(label)
    await heading.click()
    await expect(controls).toBeVisible()
  }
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

test('numeric increments guide the controls and preserve typed precision on save', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const capacity = itemField(battery, 'capacity').locator('input[type="number"]')
  const dcPower = itemField(battery, 'dc_to_bat_max_power').locator('[data-flex-fixed]')
  const gridPower = field(page, ['grid', 'max_power']).locator('input[type="number"]')
  await expect(capacity).toHaveAttribute('step', '0.1')
  await expect(dcPower).toHaveAttribute('step', '100')
  await expect(gridPower).toHaveAttribute('step', '0.1')
  await capacity.fill('12.3')
  await capacity.press('ArrowUp')
  await expect(capacity).toHaveValue('12.4')

  await capacity.fill('12.345')
  await dcPower.fill('7500.125')
  await gridPower.fill('-0.025')
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await expect(gridPower).toBeFocused()
  await gridPower.fill('17.025')
  await saveAndReload(page)
  await expect(capacity).toHaveValue('12.345')
  await expect(dcPower).toHaveValue('7500.125')
  await expect(gridPower).toHaveValue('17.025')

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
  for (const input of [onInput, offInput, service]) {
    await expect(input).toHaveAttribute('placeholder', '[Not set]')
  }
  await expect(trainingStartInput).toHaveAttribute('placeholder', '[Not set, defaults to:] 2000-01-01')
  await expect(onInput).toHaveValue('Aan')
  await expect(offInput).toHaveValue('Uit')
  await onInput.fill('auto')
  await offInput.fill('')
  await trainingStartInput.fill('')
  await saveAndReload(page)
  await expect(onInput).toHaveValue('auto')
  await expect(offInput).toHaveValue('')
  await expect(offInput).toHaveAttribute('placeholder', '[Not set]')
  await expect(trainingStartInput).toHaveValue('')
  await expect(trainingStartInput).toHaveAttribute('placeholder', '[Not set, defaults to:] 2000-01-01')
})

test('model list items start collapsed and fold independently without losing edits', async ({ page }) => {
  const tariffs = list(page, ['prices', 'tariffs'])
  const subsection = field(page, ['prices', 'tariffs']).locator('xpath=parent::details')
  const section = subsection.locator('xpath=ancestor::details[contains(@class, "accordion-item")]')
  await section.locator(':scope > summary').click()
  await subsection.locator(':scope > summary').click()
  const items = tariffs.locator('[data-model-item-index]')
  const first = items.first()
  const second = items.nth(1)
  for (const item of [first, second]) {
    const toggle = item.locator('[data-model-item-toggle]')
    await expect(toggle).toBeVisible()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(item.locator('[data-schema-editor]')).toBeHidden()
    await toggle.click()
  }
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
    await expect(input).toHaveAttribute('placeholder', '[Not set, defaults to:] 0')
    await expect(input).toHaveAttribute('step', step)
    await expect(row.locator('[data-optional-value]')).toHaveCount(0)
    await expect(row.locator('.input-group-text')).toHaveText(unit)
    await input.fill('')
    expect(JSON.parse(await vehicles.locator('input[name]').inputValue())[0]).not.toHaveProperty(key)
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
  await expect(stages.locator('table th')).toHaveText(['Ampere', 'Efficiency'], { useInnerText: true })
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
    await expect(stages.locator('table th')).toHaveText(['Power', 'Efficiency'], { useInnerText: true })
    await expect(stages.getByRole('button', { name: label })).toBeVisible()
  }
})

test('battery reduced hours can be edited as time windows', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const batteries = list(page, ['battery'])
  const battery = batteries.locator('[data-model-item-index]').first()
  const windows = itemField(battery, 'reduced_hours')
  await expect(windows.getByRole('columnheader')).toHaveText(['From', 'Till', 'Power'], { useInnerText: true })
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
  await expect(row.locator('input[type="number"]')).toHaveAttribute('step', '100')
  await expect(row.locator('.input-group > button.input-group-btn.btn-outline.theme-danger[data-schema-array-remove]')).toHaveCount(1)
})

test('weather dropdowns offer a single way to clear an override', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const history = field(page, ['meteo', 'history_source']).locator('select')
  const model = field(page, ['meteo', 'model']).locator('select')
  const choices = [
    { select: history, defaultValue: 'knmi', override: 'openmeteo' },
    { select: model, defaultValue: 'harmonie', override: 'gfs' },
  ]
  for (const { select, override } of choices) {
    await expect(select.getByRole('option', { name: '[Not set]', exact: true })).toHaveCount(0)
    await select.selectOption(override)
  }
  await saveAndReload(page)
  for (const { select, defaultValue, override } of choices) {
    await expect(select).toHaveValue(override)
    await select.selectOption({ label: `[Not set, defaults to:] ${defaultValue}` })
  }
  await saveAndReload(page)
  for (const { select, defaultValue } of choices) {
    await expect(select.locator('option:checked')).toHaveText(`[Not set, defaults to:] ${defaultValue}`)
  }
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
  await input.click()
  await input.fill('')
  await expect(picker.getByRole('button', { name: 'Balanceer grid (input_boolean.balanceer_grid)' })).toBeVisible()
  await expect(picker.getByRole('button', { name: 'Grid power (sensor.grid_power)' })).toHaveCount(0)
})

test('entity suggestions are clickable beyond the configuration grid', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'sensor.grid_setpoint', friendly_name: 'Grid setpoint' },
  ] } }))
  const setting = field(page, ['grid', 'entity_grid_setpoint'])
  const picker = setting.locator('[data-ha-entity-picker]')
  const grid = setting.locator('xpath=ancestor::div[contains(@class, "config-grid")]')
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await setting.evaluate(el => el.scrollIntoView({ block: 'center' }))
  const input = picker.locator('input[type="text"]')
  await input.fill('')

  const choice = picker.getByRole('button', { name: 'Grid setpoint (sensor.grid_setpoint)' })
  await expect(choice).toBeVisible()
  const gridBox = await grid.boundingBox()
  const choiceBox = await choice.boundingBox()
  expect(choiceBox.y + choiceBox.height / 2).toBeGreaterThan(gridBox.y + gridBox.height)
  expect(await choice.evaluate(el => {
    const { x, y, width, height } = el.getBoundingClientRect()
    return document.elementFromPoint(x + width / 2, y + height / 2) === el
  })).toBe(true)
  await choice.click()
  await expect(input).toHaveValue('sensor.grid_setpoint')
  await expect(choice).toBeHidden()
})

test('suggestions filter using the existing field value on focus', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'input_boolean.balanceer_grid', friendly_name: 'Balanceer grid' },
    { entity_id: 'input_boolean.other', friendly_name: 'Other' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const picker = field(page, ['grid', 'entity_balance_switch']).locator('[data-ha-entity-picker]')
  const input = picker.locator('input[type="text"]')
  await input.click()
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
  await select.selectOption({ label: '[Not set, defaults to:] minimize cost' })
  await saveAndReload(page)
  await expect(select.locator('option:checked')).toHaveText('[Not set, defaults to:] minimize cost')
})

test('numeric limits validate fixed values without restricting entity IDs', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'sensor.optimizer_gap', friendly_name: 'Optimizer gap', unit: 'EUR' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const gap = field(page, ['optimize', 'max_gap'])
  const input = gap.locator('[data-max-gap-input]')
  const suffix = gap.locator('[data-ha-entity-picker] > .input-group > [data-max-gap-input] + .input-group-text')
  const toggle = gap.locator('[data-max-gap-toggle]')
  await expect(suffix).toHaveText('euro')
  await expect(input).toHaveAttribute('min', '0')
  await input.fill('0')
  expect(await input.evaluate(el => el.checkValidity())).toBe(false)
  await input.fill('0.005')
  expect(await input.evaluate(el => el.checkValidity())).toBe(true)
  await toggle.check()
  await input.fill('sensor.optimizer_gap')
  expect(await input.evaluate(el => el.checkValidity())).toBe(true)
  await expect(suffix).toHaveText('EUR')
  await toggle.uncheck()
  await expect(suffix).toHaveText('euro')

  const historyDays = field(page, ['dao', 'keep_history_days'])
  await expect(historyDays.locator('.input-group > input + .input-group-text')).toHaveText('days')
  const port = field(page, ['dao', 'dashboard_port']).locator('input')
  await expect(port).toHaveAttribute('min', '1024')
  await expect(port).toHaveAttribute('max', '65535')
})

test('optimization inputs show their model defaults after clearing an override', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  await expect(page.locator('#config-form').getByText(/^Default value is /)).toHaveCount(0)
  const gap = field(page, ['optimize', 'max_gap']).locator('[data-max-gap-input]')
  const weight = field(page, ['optimize', 'consumption_weight']).locator('[data-max-gap-input]')
  await expect(weight).toHaveValue('')
  await expect(weight).toHaveAttribute('placeholder', '[Not set, defaults to:] 10.0')

  await gap.fill('0.001')
  await saveAndReload(page)
  await expect(gap).toHaveValue('0.001')

  await gap.fill('')
  await saveAndReload(page)
  await expect(gap).toHaveValue('')
  await expect(gap).toHaveAttribute('placeholder', '[Not set, defaults to:] 0.005')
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

test('switching to a fixed value closes open entity suggestions', async ({ page }) => {
  await page.route('**/v2/config-ui/entities', route => route.fulfill({ json: { entities: [
    { entity_id: 'sensor.test_entity', friendly_name: 'Test entity' },
  ] } }))
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  const settings = [field(page, ['optimize', 'strategy']), field(page, ['boiler', 'cop']), itemField(battery, 'upper_limit')]
  for (const setting of settings) {
    const picker = setting.locator('[data-ha-entity-picker]')
    const toggle = picker.getByRole('checkbox', { name: 'Use a Home Assistant entity ID' })
    const entity = picker.locator('input[type="text"]')
    const dropdown = picker.locator('[data-ha-choices]')
    await toggle.check()
    await entity.click()
    await entity.fill('test_entity')
    await expect(dropdown.getByRole('button', { name: 'Test entity (sensor.test_entity)' })).toBeVisible()
    await toggle.uncheck()
    await expect(dropdown).toHaveAttribute('hidden', '')
  }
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
  const penalty = itemField(battery, 'penalty_low_soc').locator('input')
  await expect(penalty).toHaveValue('')
  await expect(penalty).toHaveAttribute('placeholder', '[Not set, defaults to:] 0.0025')
  await name.fill('Renamed battery')
  await penalty.fill('0.01')
  await expect(battery.locator('[data-json-error]')).toBeEmpty()
  await saveAndReload(page)
  await expect(name).toHaveValue('Renamed battery')
  await expect(penalty).toHaveValue('0.01')
  await penalty.fill('')
  await saveAndReload(page)
  await expect(penalty).toHaveValue('')
  await expect(penalty).toHaveAttribute('placeholder', '[Not set, defaults to:] 0.0025')
  await expect(battery.locator('[data-json-error]')).toBeEmpty()
})

test('invalid device values block submission instead of saving stale data', async ({ page }) => {
  await page.getByRole('button', { name: 'Open all', exact: true }).click()
  const battery = list(page, ['battery']).locator('[data-model-item-index]').first()
  await itemField(battery, 'capacity').locator('input').fill('')
  await battery.locator('[data-model-item-toggle]').click()
  let submissions = 0
  page.on('request', request => { if (request.method() === 'POST') submissions += 1 })
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await expect(battery.locator('[data-json-error]')).toContainText('Number values cannot be empty')
  await expect(battery.locator('[data-model-item-toggle]')).toHaveAttribute('aria-expanded', 'true')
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
