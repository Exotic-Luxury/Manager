import AxeBuilder from '@axe-core/playwright'
import { expect,test } from '@playwright/test'
import { createHash } from 'node:crypto'

test('copia y recuperación aislada de PostgreSQL',async({page})=>{
  test.setTimeout(240000)
  test.skip(!process.env.E2E_BACKUP_USER||!process.env.E2E_BACKUP_PASSWORD,'Requiere administrador de prueba.')
  await page.goto('/')
  await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_BACKUP_USER!)
  await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_BACKUP_PASSWORD!)
  await page.getByRole('button',{name:'Ingresar',exact:true}).click()
  const guide=page.locator('dialog.guide-dialog[open]'),company=page.getByRole('link',{name:process.env.E2E_BACKUP_COMPANY??/ExoticManager · Recuperación fase 7/})
  await expect(guide.or(company).first()).toBeVisible()
  if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
  await company.click()
  await page.getByRole('link',{name:'Copias y recuperación',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Copias y recuperación'})).toBeVisible()
  const business=page.url().match(/businesses\/([^/]+)/)?.[1]
  if(!business)throw new Error('No se identificó la empresa de prueba')
  const prefix='/api/v1/businesses/'+business+'/'
  await page.getByRole('button',{name:'Crear copia'}).click()
  const copyTable=page.getByRole('region',{name:'Copias de seguridad'}),restoreTable=page.getByRole('region',{name:'Restauraciones de seguridad'})
  await expect(copyTable.getByText('Completado',{exact:true}).first()).toBeVisible({timeout:90000})
  const result=await (await page.request.get(prefix+'backups/')).json(),backup=result.results[0]
  expect(backup.status).toBe('succeeded');expect(backup.file_size).toBeGreaterThan(0)
  const downloaded=await page.request.get(prefix+`backups/${backup.id}/download/`)
  expect(downloaded.status()).toBe(200)
  expect(createHash('sha256').update(await downloaded.body()).digest('hex')).toBe(backup.sha256)
  page.once('dialog',dialog=>dialog.accept())
  await copyTable.getByRole('button',{name:'Restaurar en base aislada'}).first().click()
  await expect(restoreTable.getByText('Completado',{exact:true}).first()).toBeVisible({timeout:120000})
  await expect(restoreTable.getByText('Tablas y contabilidad verificadas')).toBeVisible()
  const restored=(await (await page.request.get(prefix+'restore_jobs/')).json()).results[0]
  expect(restored.target_database).toMatch(/^exotic_recovery_[a-f0-9]+_1$/)
  expect(restored.verification.fingerprints_match).toBe(true)
  expect(Object.values(restored.verification.checks).every(Boolean)).toBe(true)
  await page.setViewportSize({width:320,height:800})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])
})
