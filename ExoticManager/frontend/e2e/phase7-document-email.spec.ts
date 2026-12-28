import AxeBuilder from '@axe-core/playwright'
import { expect,test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { writeFile } from 'node:fs/promises'

test('presentación de factura, PDF y correo operativo',async({page})=>{
  test.setTimeout(120000)
  test.skip(!process.env.E2E_EMAIL_USER||!process.env.E2E_EMAIL_PASSWORD,'Requiere empresa de correo sintética.')
  await page.goto('/')
  await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_EMAIL_USER!)
  await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_EMAIL_PASSWORD!)
  await page.getByRole('button',{name:'Ingresar',exact:true}).click()
  const guide=page.locator('dialog.guide-dialog[open]'),company=page.getByRole('link',{name:/ExoticManager · Correo fase 7/})
  await expect(guide.or(company).first()).toBeVisible()
  if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
  await company.click()
  const business=page.url().match(/businesses\/([^/]+)/)?.[1],csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
  if(!business||!csrf)throw new Error('Empresa de ensayo no disponible')
  const prefix='/api/v1/businesses/'+business+'/',ui='/businesses/'+business+'/'
  const headers={'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}
  const create=async(resource:string,data:Record<string,unknown>)=>{const r=await page.request.post(prefix+resource+'/',{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json()}
  const get=async(path:string)=>{const r=await page.request.get(prefix+path);expect(r.status(),await r.text()).toBe(200);return r.json()}
  const suffix=crypto.randomUUID().slice(0,8)
  const asset=await create('ledger/account_groups',{code:'A'+suffix,name:'Activo',kind:'asset'})
  const income=await create('ledger/account_groups',{code:'I'+suffix,name:'Ingresos',kind:'income'})
  const ar=await create('ledger/accounts',{code:'AR'+suffix,name:'Clientes',group_id:asset.id,role:'receivable'})
  const revenue=await create('ledger/accounts',{code:'IN'+suffix,name:'Servicios',group_id:income.id})
  const customer=await create('customers',{code:'C'+suffix,name:'Cliente correo',email:'recipient@example.test',control_account_id:ar.id})
  const currency=(await get('currencies/')).results.find((row:{is_base:boolean})=>row.is_base)
  const periods=(await get('ledger/periods/?page_size=100')).results
  if(!periods.some((row:{start_date:string;end_date:string})=>row.start_date<='2026-12-19'&&row.end_date>='2026-12-19'))await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})
  const template=await create('document_templates',{name:'Corporativa '+suffix,resource:'sales_invoices',title:'Factura comercial',header:'Encabezado de prueba',accent_color:'#E3C922'})
  const footer=await create('document_footers',{name:'Condiciones '+suffix,resource:'sales_invoices',content:'Pago a treinta días.'})
  const mail=await create('email_templates',{name:'Correo '+suffix,resource:'sales_invoices',subject:'Factura {{reference}}',body:'Hola {{party_name}}, total {{total}} {{currency_code}}.'})
  const invoice=await create('sales_invoices',{reference:'MAIL-'+suffix,document_date:'2026-12-19',party_id:customer.id,currency_id:currency.id,lines:[{account_id:revenue.id,description:'Servicio de prueba',quantity:'1',unit_price:'100'}]})
  const posted=await page.request.post(prefix+`sales_invoices/${invoice.id}/post/`,{headers:{...headers,'If-Match':`"${invoice.version}"`},data:{}});expect(posted.status(),await posted.text()).toBe(200)
  await page.goto(ui+'sales_invoices/'+invoice.id)
  await page.getByRole('button',{name:'Personalizar presentación'}).click()
  await page.getByLabel('Plantilla documental').selectOption(template.id)
  await page.getByRole('checkbox',{name:'Condiciones '+suffix}).check()
  await page.getByRole('button',{name:'Guardar presentación'}).click()
  await expect(page.getByText('Encabezado de prueba',{exact:true})).toBeVisible()
  await expect(page.getByText('Pago a treinta días.',{exact:true})).toBeVisible()
  const file=await page.request.get(prefix+`document_pdf/sales_invoices/${invoice.id}/`);expect(file.status()).toBe(200);await writeFile('../var/phase7-document-email.pdf',await file.body())
  await page.getByRole('button',{name:'Enviar correo',exact:true}).click()
  await page.getByLabel('Plantilla de correo').selectOption(mail.id)
  await expect(page.getByLabel('Asunto',{exact:true})).toHaveValue('Factura MAIL-'+suffix)
  await expect(page.getByLabel('Destinatario',{exact:true})).toHaveValue('recipient@example.test')
  await expect(page.getByRole('textbox',{name:'Mensaje',exact:true})).toHaveValue('Hola Cliente correo, total 100 COP.')
  page.once('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'Enviar correo con PDF'}).click()
  await expect(page.getByRole('region',{name:'Correspondencia'}).getByText('Enviado',{exact:true})).toBeVisible({timeout:30000})
  const emails=await get(`emails/?document_resource=sales_invoices&document_id=${invoice.id}`),result=emails.results[0]
  expect(result.status).toBe('sent')
  const archived=await page.request.get(prefix+`emails/${result.id}/download/`)
  expect(createHash('sha256').update(await archived.body()).digest('hex')).toBe(result.pdf_sha256)
  const message=page.getByRole('button',{name:'Ver mensaje',exact:true})
  await message.click()
  const detail=page.getByRole('dialog',{name:'Factura MAIL-'+suffix})
  await expect(detail).toBeVisible()
  await expect(detail.getByText('Hola Cliente correo, total 100 COP.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(detail).toHaveCount(0)
  await expect(message).toBeFocused()
  await page.setViewportSize({width:320,height:800});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])
})
