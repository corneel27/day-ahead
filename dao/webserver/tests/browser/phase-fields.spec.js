import { test, expect } from '@playwright/test'

test.beforeEach(async ({ request, page }) => {
    await request.post('/__test__/reset-config')
    await page.goto('/v2/config-ui')
    await page.locator('[data-phase-editor] [data-phase-field]').first().waitFor({state: 'attached'})
    await page.locator('details').evaluateAll(nodes => nodes.forEach(node => { node.open = true }))
})

test.afterEach(async ({request}) => {
    await request.post('/__test__/reset-config')
})

test('optional controls save and reload without editing YAML', async ({page}) => {
    const field = page.locator('[data-phase-editor="phase_connection"]').first()
    await field.getByRole('button', {name: 'Single phase', exact: true}).click()
    await field.getByRole('button', {name: 'L2', exact: true}).click()
    await field.getByLabel('Power factor', {exact: true}).fill('0.9')
    await field.getByRole('button', {name: 'Toggle help for Power factor'}).click()
    await expect(field.getByText(/11.1 A/)).toBeVisible()
    await page.getByRole('button', {name: 'Save configuration'}).click()
    await expect(page.getByText('Config updated successfully')).toBeVisible()
    await page.goto('/v2/config-ui')
    await expect(field.locator('[aria-label="Grid phase"] [aria-pressed=true]')).toHaveText('L2')
    await expect(field.locator('[aria-label="Power factor"]')).toHaveValue('0.9')
})

test('two phases stay visible with advanced settings collapsed', async ({page}) => {
    const field = page.locator('[data-phase-editor="phase_connection"]').first()
    await field.getByLabel('Use two grid phases', {exact: true}).check()
    await field.getByLabel('Grid phase pair', {exact: true}).selectOption('L2,L3')
    await field.getByLabel('Connection type', {exact: true}).selectOption('line_to_line')
    await field.locator('summary').click()
    await expect(field.getByText('L2 + L3 · 400 V')).toBeVisible()
    await expect(field.locator('textarea')).toHaveValue(/"phases":\["L2","L3"\]/)
})

test('measurements follow the selected connection and preserve a draft', async ({page}) => {
    const source = page.locator('[data-phase-editor="phase_connection"]').first()
    const meter = page.locator('[data-phase-editor="historical_measurement"]').first()
    const option = (parent, name) => parent.getByRole('button', {name, exact: true})
    await expect(meter).toBeHidden()
    await option(source, 'Single phase').click()
    await expect(option(meter, 'Per phase')).toHaveCount(0)
    await option(meter, 'Total').click()
    const sensor = meter.getByLabel('Total AC measurement Sensor', {exact: true})
    await sensor.fill('sensor.boiler')
    await option(source, 'Three phases').click()
    await expect(option(meter, 'Total')).toHaveCount(0)
    await expect(meter.getByText(/previous measurement/).first()).toBeVisible()
    await source.getByLabel('Fixed power distribution', {exact: true}).check()
    await expect(option(meter, 'Total')).toBeVisible()
    await option(source, 'Single phase').click()
    await expect(sensor).toHaveValue('sensor.boiler')
    await option(meter, 'Not set').click()
    await option(source, 'Not set').click()
    await expect(meter).toBeHidden()
})

test('device fields use adjacent two-column rows and only connected phases', async ({page}) => {
    const row = page.locator('[data-model-key="phase_connection"]').first()
    await row.locator('xpath=ancestor::*[@data-model-item-index][1]').locator('[data-model-item-toggle]').first().click()
    await expect(row).not.toHaveClass(/config-horizontal-section/)
    const meter = row.locator('xpath=following-sibling::*[1][@data-model-key="historical_measurement"]')
    await row.locator('details').first().evaluate(details => { details.open = true })
    await row.getByLabel('Use two grid phases', {exact: true}).check()
    await row.getByLabel('Grid phase pair', {exact: true}).selectOption('L2,L3')
    await expect(meter.locator('label').first()).toHaveText('Measurements')
    await meter.getByRole('button', {name: 'Per phase', exact: true}).click()
    await expect(meter.getByLabel('Grid L1 Sensor', {exact: true})).toHaveCount(0)
    await expect(meter.getByLabel('Grid L2 Sensor', {exact: true})).toBeVisible()
    await expect(meter.getByLabel('Grid L3 Sensor', {exact: true})).toBeVisible()
})

test('grid limits and historical readings survive a save and reload', async ({page}) => {
    const limits = page.locator('[data-phase-editor="phase_limits"]')
    const history = page.locator('[data-phase-editor="phase_history"]')
    await limits.getByLabel('Use phase limits').check()
    for (const phase of ['L1', 'L2', 'L3']) {
        await limits.getByLabel('Maximum ' + phase + ' (A)').fill('25')
    }
    await limits.getByLabel('Reserve L1 (A)').fill('26')
    await expect(limits.getByText('Reserve exceeds the limit on L1.')).toBeVisible()
    await limits.getByLabel('Reserve L1 (A)').fill('2')
    await expect(limits.getByText(/Available after reserve/)).toContainText('L1 23 A')
    await history.getByRole('button', {name: 'Use grid history'}).click()
    for (const phase of ['L1', 'L2', 'L3']) {
        await history.getByLabel('Grid ' + phase + ' Sensor', {exact: true}).fill('sensor.grid_' + phase.toLowerCase())
    }
    await history.getByLabel('History start', {exact: true}).fill('2026-12-18T00:00')
    await history.getByLabel('UTC offset', {exact: true}).fill('+01:00')
    await page.getByRole('button', {name: 'Save configuration'}).click()
    await expect(page.getByText('Config updated successfully')).toBeVisible()
    await page.goto('/v2/config-ui')
    await expect(limits.getByLabel('Reserve L1 (A)')).toHaveValue('2')
    await expect(history.getByLabel('Grid L2 Sensor', {exact: true})).toHaveValue('sensor.grid_l2')
    await expect(history.getByLabel('UTC offset', {exact: true})).toHaveValue('+01:00')
})

test('charger terminal follows the selected physical phase order', async ({page}) => {
    await page.getByRole('button', {name: 'Add charger', exact: true}).click()
    const order = page.locator('[data-phase-field="phase_mapping"] select').last()
    const terminal = page.locator('[data-phase-field="single_phase_terminal"]').last()
    await expect(order.locator('option')).toHaveCount(6)
    await order.selectOption('L2,L3,L1')
    await expect(terminal).toContainText('Single-phase charging uses grid L2.')
    await terminal.getByRole('button', {name: 'L3', exact: true}).click()
    await expect(terminal).toContainText('Single-phase charging uses grid L1.')
})
