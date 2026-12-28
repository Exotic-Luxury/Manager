import { unusedMonth } from './periods'
import { createHmac } from 'node:crypto'
import { createServer, type RequestListener } from 'node:http'
import { createServer as createSecureServer } from 'node:https'
import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'

test('fase 4: informes, reconexión, webhook firmado y credencial',async({page})=>{
  test.setTimeout(120000)
  const password=process.env.EXOTIC_DEMO_PASSWORD
  if(!password)throw new Error('Configure EXOTIC_DEMO_PASSWORD')
  const messages:Array<{headers:Record<string,string|undefined>;body:Buffer}>=[]
  const receiverHandler:RequestListener=(req,res)=>{
    const chunks:Buffer[]=[]
    req.on('data',chunk=>chunks.push(Buffer.from(chunk)))
    req.on('end',()=>{
      const headers:Record<string,string|undefined>={}
      for(const [key,value] of Object.entries(req.headers))headers[key]=Array.isArray(value)?value[0]:value
      messages.push({headers,body:Buffer.concat(chunks)})
      res.writeHead(messages.length===1?503:200);res.end()
    })
  }
  const tlsKey=process.env.E2E_WEBHOOK_TLS_KEY,tlsCert=process.env.E2E_WEBHOOK_TLS_CERT
  const receiver=tlsKey&&tlsCert?createSecureServer({key:await readFile(tlsKey),cert:await readFile(tlsCert)},receiverHandler):createServer(receiverHandler)
  const receiverPort=Number(process.env.E2E_WEBHOOK_PORT??0)
  await new Promise<void>((resolve,reject)=>{receiver.once('error',reject);receiver.listen(receiverPort,process.env.E2E_WEBHOOK_LISTEN??'127.0.0.1',resolve)})
  const address=receiver.address()
  if(!address||typeof address==='string')throw new Error('No se inició el receptor')
  const errors:string[]=[]
  page.on('pageerror',error=>errors.push(error.message))
  try{
    await page.addInitScript(()=>{
      const NativeSocket=window.WebSocket
      const sockets:WebSocket[]=[]
      class ObservedSocket extends NativeSocket{
        constructor(url:string|URL,protocols?:string|string[]){
          super(url,protocols);sockets.push(this)
        }
      }
      window.WebSocket=ObservedSocket
      ;(window as unknown as {exoticSockets:WebSocket[]}).exoticSockets=sockets
    })
    await page.goto('/')
    await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_USERNAME??'exotic_demo')
    await page.getByLabel('Contraseña').fill(password)
    await page.getByRole('button',{name:'Ingresar'}).click()
    await page.getByRole('link',{name:/ExoticManager · Piloto/}).click()
    await expect(page.getByText('En vivo',{exact:true})).toBeVisible()
    const business=page.url().match(/businesses\/([^/]+)/)?.[1]
    const csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
    if(!business||!csrf)throw new Error('Sesión o empresa no disponible')
    const prefix='/api/v1/businesses/'+business+'/'
    const secondary=process.env.E2E_SECOND_BASE_URL??''
    const create=async(resource:string,data:Record<string,unknown>,second=false)=>{
      const r=await page.request.post((second?secondary:'')+prefix+resource+'/',{data,headers:{'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}})
      expect(r.status(),await r.text()).toBe(201)
      return r.json()
    }
    const suffix=crypto.randomUUID().slice(0,6)
    const {year,month}=await unusedMonth(page,2047,9,suffix)
    const date=year+'-'+month+'-10',from=year+'-'+month+'-01',to=year+'-'+month+'-28'
    const asset=await create('ledger/account_groups',{code:'A4'+suffix,name:'Activo '+suffix,kind:'asset'})
    const income=await create('ledger/account_groups',{code:'I4'+suffix,name:'Ingreso '+suffix,kind:'income'})
    const expense=await create('ledger/account_groups',{code:'E4'+suffix,name:'Gasto '+suffix,kind:'expense'})
    const bankAccount=await create('ledger/accounts',{code:'B4'+suffix,name:'Banco '+suffix,group_id:asset.id,role:'bank_cash'})
    const revenue=await create('ledger/accounts',{code:'V4'+suffix,name:'Ventas '+suffix,group_id:income.id})
    const cost=await create('ledger/accounts',{code:'G4'+suffix,name:'Gastos '+suffix,group_id:expense.id})
    const division=await create('divisions',{code:'D4'+suffix,name:'División '+suffix})
    const base=(await(await page.request.get(prefix+'currencies/')).json()).results.find((r:{is_base:boolean})=>r.is_base)
    await create('bank_and_cash_accounts',{code:'BC4'+suffix,name:'Banco '+suffix,account_id:bankAccount.id,currency_id:base.id})
    await create('ledger/periods',{name:'Informes '+suffix,start_date:from,end_date:to})
    const menu=(name:string)=>page.getByRole('navigation',{name:'Menú principal'}).getByRole('link',{name,exact:true}).click()
    const dateField=(name:string)=>page.getByLabel(name,{exact:true})
    const reportTab=(name:string)=>page.getByRole('navigation',{name:'Informes'}).getByRole('link',{name,exact:true}).click()
    async function setReportPeriod(start:boolean){
      if(start)await dateField('Desde').fill(from)
      await dateField('Hasta').fill(to)
      await page.getByRole('combobox',{name:'División',exact:true}).selectOption(division.id)
      await page.getByRole('button',{name:'Consultar',exact:true}).click()
    }
    await menu('Informes financieros')
    await expect(page.getByRole('heading',{name:'Balance general',exact:true})).toBeVisible()
    await setReportPeriod(false)
    const stat=(label:string)=>page.locator('.report-stat').filter({hasText:label})
    await expect(stat('Activo')).toContainText('0 COP')
    await page.evaluate(()=>{
      const sockets=(window as unknown as {exoticSockets:WebSocket[]}).exoticSockets
      sockets.at(-1)?.close(4000,'test reconnect')
    })
    await expect(page.getByText('Sin conexión en vivo',{exact:true})).toBeVisible()
    await expect(page.getByText('En vivo',{exact:true})).toBeVisible({timeout:10000})
    const journal=async(debit:string,credit:string,value:string)=>{
      const entry=await create('journal_entries',{entry_date:date,description:'Informe '+suffix,lines:[
        {account_id:debit,currency_id:base.id,division_id:division.id,debit:value,credit:'0'},
        {account_id:credit,currency_id:base.id,division_id:division.id,debit:'0',credit:value},
      ]},true)
      const posted=await page.request.post(secondary+prefix+'journal_entries/'+entry.id+'/post/',{data:{},headers:{'X-CSRFToken':csrf,Origin:new URL(page.url()).origin,'If-Match':'"'+entry.version+'"'}})
      expect(posted.status(),await posted.text()).toBe(200)
    }
    await journal(bankAccount.id,revenue.id,'200')
    await expect(stat('Activo')).toContainText('200 COP',{timeout:10000})
    await expect(stat('Patrimonio total')).toContainText('200 COP')
    await reportTab('Estado de resultados')
    await setReportPeriod(true)
    await expect(stat('Ingresos')).toContainText('200 COP')
    await journal(cost.id,bankAccount.id,'75')
    await expect(stat('Resultado')).toContainText('125 COP',{timeout:10000})
    await expect(stat('Gastos')).toContainText('75 COP')
    await page.screenshot({path:'../var/phase4-profit.png',fullPage:true})
    await page.getByRole('button',{name:'Guardar filtros'}).click()
    await page.getByLabel('Nombre del informe',{exact:true}).fill('Resultados '+suffix)
    await page.getByRole('button',{name:'Guardar',exact:true}).click()
    await expect(page.getByRole('combobox',{name:'Informes guardados',exact:true})).toContainText('Resultados '+suffix)
    const download=page.waitForEvent('download')
    await page.getByRole('link',{name:'Exportar CSV'}).click()
    const file=await download
    expect(file.suggestedFilename()).toBe('profit_and_loss.csv')
    const filePath=await file.path()
    if(!filePath)throw new Error('Sin archivo CSV')
    expect(await readFile(filePath,'utf8')).toContain('net_income')
    await reportTab('Balance de comprobación')
    await setReportPeriod(true)
    await expect(stat('Débitos del período')).toContainText('275 COP')
    await expect(stat('Créditos del período')).toContainText('275 COP')
    await expect(page.getByText('Balanceado',{exact:true})).toBeVisible()
    await page.getByRole('link',{name:new RegExp(bankAccount.code)}).click()
    await expect(page.getByRole('heading',{name:new RegExp(bankAccount.code)})).toBeVisible()
    await expect(stat('Saldo final')).toContainText('125 COP')
    await reportTab('Bancos y caja')
    await setReportPeriod(true)
    await expect(stat('Saldo final base')).toContainText('125 COP')
    await menu('Integraciones y webhooks')
    await expect(page.getByText('Worker activo',{exact:true})).toBeVisible({timeout:15000})
    await page.getByRole('link',{name:'Nueva suscripción',exact:true}).click()
    await page.getByLabel('Nombre',{exact:true}).fill('Webhook '+suffix)
    await page.getByLabel('URL del receptor',{exact:true}).fill(process.env.E2E_WEBHOOK_URL??('http://127.0.0.1:'+address.port+'/hook'))
    const secret='browser-phase4-secret-'+suffix+'-123456789'
    await page.getByLabel('Secreto de firma',{exact:true}).fill(secret)
    await page.locator('.event-group').filter({hasText:'Clientes'}).getByRole('checkbox',{name:'Creación',exact:true}).check()
    await page.getByRole('button',{name:'Guardar suscripción'}).click()
    await expect(page.getByRole('link',{name:'Webhook '+suffix,exact:true})).toBeVisible()
    await create('customers',{name:'Webhook cliente '+suffix,code:'WH'+suffix},true)
    await expect.poll(()=>messages.length,{timeout:20000}).toBe(2)
    const eventIds=messages.map(entry=>{
      const timestamp=entry.headers['x-exotic-timestamp']
      expect(entry.headers['x-exotic-signature']).toBe('sha256='+createHmac('sha256',secret).update(timestamp+'.').update(entry.body).digest('hex'))
      const payload=JSON.parse(entry.body.toString('utf8'))
      expect(payload.event_type).toBe('customer_created')
      expect(payload.data.name).toBe('Webhook cliente '+suffix)
      return payload.event_id
    })
    expect(new Set(eventIds).size).toBe(1)
    await page.getByRole('navigation',{name:'Integraciones'}).getByRole('link',{name:'Entregas',exact:true}).click()
    const deliveryLink=page.getByRole('row').filter({hasText:'Webhook '+suffix}).getByRole('link',{name:'Clientes · Creación',exact:true})
    await expect(deliveryLink).toBeVisible()
    await deliveryLink.click()
    await expect(page.getByRole('cell',{name:'503',exact:true})).toBeVisible()
    await expect(page.getByRole('cell',{name:'200',exact:true})).toBeVisible({timeout:12000})
    await page.screenshot({path:'../var/phase4-delivery.png',fullPage:true})
    await page.getByRole('navigation',{name:'Integraciones'}).getByRole('link',{name:'Credenciales API',exact:true}).click()
    await page.getByRole('button',{name:'Nueva credencial',exact:true}).click()
    await page.getByLabel('Nombre',{exact:true}).fill('Servicio '+suffix)
    await page.locator('.scope-row').filter({hasText:'Clientes'}).getByRole('checkbox',{name:'Clientes',exact:true}).check()
    await page.getByRole('button',{name:'Crear credencial',exact:true}).click()
    const input=page.getByRole('textbox',{name:'Token de servicio',exact:true})
    await expect(input).toBeVisible()
    const token=await input.inputValue()
    const authorized=await page.request.get(prefix+'customers/',{headers:{Authorization:'Bearer '+token}})
    expect(authorized.status()).toBe(200)
    const denied=await page.request.post(prefix+'customers/',{headers:{Authorization:'Bearer '+token},data:{name:'Sin permiso'}})
    expect(denied.status()).toBe(403)
    await page.getByRole('button',{name:'Cerrar',exact:true}).click()
    page.once('dialog',dialog=>dialog.accept())
    await page.getByRole('row').filter({hasText:'Servicio '+suffix}).getByRole('button',{name:'Revocar',exact:true}).click()
    await expect(page.getByRole('row').filter({hasText:'Servicio '+suffix})).toContainText('Revocada')
    expect((await page.request.get(prefix+'customers/',{headers:{Authorization:'Bearer '+token}})).status()).toBe(401)
    const subscriptions=await(await page.request.get(prefix+'integrations/webhook_subscriptions/')).json()
    const subscription=subscriptions.results.find((row:{name:string})=>row.name==='Webhook '+suffix)
    const disabled=await page.request.patch(prefix+'integrations/webhook_subscriptions/'+subscription.id+'/',{
      data:{is_active:false},headers:{'X-CSRFToken':csrf,Origin:new URL(page.url()).origin,'If-Match':'"'+subscription.version+'"'}})
    expect(disabled.status()).toBe(200)
    expect(errors).toEqual([])
  }finally{
    await new Promise<void>((resolve,reject)=>receiver.close(error=>error?reject(error):resolve()))
  }
})
