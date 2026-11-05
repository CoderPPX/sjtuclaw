import { chromium } from 'playwright';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';

const root=fileURLToPath(new URL('../', import.meta.url)).replace(/\/$/, '');
let browser;
const executablePath=process.env.SJTUCLAW_TEST_BROWSER || await fs.access('/usr/bin/google-chrome').then(()=>'/usr/bin/google-chrome',()=>undefined);
const selection={provider_id:'audit',model_name:'audit-model',effort:'medium'};
const auditModel={max_tokens:50000,context_size:1000000,compaction_threshold:900000,capabilities:{tools:true,vision:true},reasoning:{wire_format:'none',budgets:{}}};
const catalog={version:3,default:selection,providers:{audit:{name:'Audit',protocol:'openai_chat',base_url:'https://example.test',api_key:'synthetic',models:{'audit-model':auditModel}}}};
const locales=Object.fromEntries(await Promise.all(['en','zh_CN','zh_TW'].map(async id=>[id,JSON.parse(await fs.readFile(root+'/app/i18n/locales/'+id+'.json','utf8'))])));
const record=(id,kind='chat')=>({[kind+'_id']:id,title:id,workspace:kind==='session'?'/audit':'',approval_mode:'ask',model_selection:selection,messages:[],message_count:0});

async function fixture(options={}) {
  const context=await browser.newContext({locale:"en-US",viewport:{width:options.width||1440,height:1000}});
  const page=await context.newPage();
  page.setDefaultTimeout(6000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const uploadRoutes=[];
  let validationRoute, createChatRoute;
  const state={uploadDone:false,createdSessions:[],createdTasks:[],rules:[],auth:{configured:false},authCalls:[],authFailure:true,commandCalls:[],attachmentsByOwner:{},runtime:{max_tool_calls_per_run:64,max_model_requests_per_run:64,command_timeout_seconds:60,agent_run_timeout_seconds:3600,shell:null},catalog:options.catalog||(options.emptyCatalog?{version:3,default:null,providers:{}}:catalog)};
  await page.addInitScript(({approval,approvalRisk,approvalOnce})=>{
    const original=window.fetch;
    window.fetch=async function(input,init){
      if(String(input)==='/chat/stream'){
        window.__auditStreamBody=JSON.parse(init.body);
        window.__auditStreamNumber=(window.__auditStreamNumber||0)+1;
        return new Response(new ReadableStream({start(controller){
          window.__auditStreamController=controller;
          const events=[{type:'run_activity',phase:'start',run_id:'audit-run',started_at:new Date().toISOString(),status:'running'}];
          if(approval && (!approvalOnce || window.__auditStreamNumber===1)) events.push({type:'approval_required',approval_id:'audit-approval',tool_name:'run_command',arguments:{command:approvalRisk?'sudo echo "synthetic"':'echo "*"'},risk_hint:approvalRisk?'runs with elevated privileges (sudo)':'',...(approvalRisk?{risk_hint_ui:{code:'approval.risk.sudo',params:{}}}:{})});
          for(const event of events)controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n'));
        }}),{headers:{'content-type':'text/event-stream'}});
      }
      return original.call(this,input,init);
    };
  },{approval:!!options.approval,approvalRisk:!!options.approvalRisk,approvalOnce:!!options.approvalOnce});
  await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(url.hostname!=='sjtuclaw.test'){await route.abort();return;}
    const json=async(value,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
    if(path==='/'){
      const ui={default_theme:options.theme||'dark',default_accent:'petrol',default_locale:options.locale||'en',revision:0};
      const html=(await fs.readFile(root+'/app/webgui/index.html','utf8')).replace('</head>',`<script>window.__UI_CONFIG__=${JSON.stringify(ui)};</script></head>`);
      await route.fulfill({contentType:'text/html',body:html});return;
    }
    if(path.startsWith('/static/')){
      const target=root+'/app/webgui/'+path.slice(8);
      const mime=path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':path.endsWith('.svg')?'image/svg+xml':'application/octet-stream';
      try{await route.fulfill({contentType:mime,body:await fs.readFile(target)});}catch{await route.fulfill({status:404,body:''});}return;
    }
    if(options.auth && path==='/auth/sjtu/status'){
      await json({shuiyuan:state.auth,jcourse:{configured:false},jwxt:{configured:false},icourse:{configured:false},my_sjtu:{enabled:false}});return;
    }
    if(options.auth && path==='/auth/sjtu/shuiyuan/begin'){
      state.authCalls.push({type:'begin'});
      await json({site:'shuiyuan',request_id:'synthetic-request-'+state.authCalls.length,auth_url:'https://forum.example/user-api-key/new?nonce=synthetic',expires_in:600});return;
    }
    if(options.auth && path==='/auth/sjtu/shuiyuan/complete'){
      state.authCalls.push({type:'complete',body:request.postDataJSON()});
      if(state.authFailure){await json({detail:'Synthetic verification failure',code:'errors.auth.verifyFailed',params:{}},503);return;}
      state.auth={configured:true,valid:true};await json({saved:true,valid:true});return;
    }
    if(options.auth && path==='/auth/sjtu/shuiyuan/cancel'){
      state.authCalls.push({type:'cancel',body:request.postDataJSON()});await json({cancelled:true});return;
    }
    if(path==='/config/runtime'){if(request.method()==='PUT')state.runtime=request.postDataJSON();await json(state.runtime);return;}
    if(path==='/config/shells'){await json([{name:'bash',path:'/synthetic/bash'}]);return;}
    if(path==='/commands/dispatch'){
      state.commandCalls.push(request.postDataJSON());await json({kind:'result',result:{title:'synthetic',lines:[]}});return;
    }
    if(path==='/models/catalog'||path==='/config/models'){if(request.method()==='PUT')state.catalog=request.postDataJSON();await json(state.catalog);return;}
    if(path==='/permissions'){await json({timeout_seconds:options.timeout??300});return;}
    if(path==='/chats'&&request.method()==='POST'){
      if(options.deferChatCreate){createChatRoute=route;return;}
      if(options.createChatFailure){await json({detail:'Synthetic create failure',code:'conversation.createFailed',params:{}},500);return;}
      await json(record('created-chat'));return;
    }
    if(path==='/chats'){await json([record('chat-a'),record('chat-b')]);return;}
    if(/^\/chats\//.test(path)){await json({...record(path.split('/').pop()),...(options.emptyCatalog?{model_selection:null}:{}),messages:options.messages||[]});return;}
    if(path==='/sessions'&&request.method()==='POST'){
      state.createdSessions.push(request.postDataJSON());await json(record('created-session','session'));return;
    }
    if(path==='/sessions'){await json([record('session-a','session')]);return;}
    if(/^\/sessions\//.test(path)){await json(record(path.split('/').pop(),'session'));return;}
    if(path==='/attachments'&&request.method()==='POST'){
      uploadRoutes.push(route);return;
    }
    if(path==='/attachments'){
      const owner=url.searchParams.get('chat_id')||url.searchParams.get('session_id')||'';
      await json(state.attachmentsByOwner[owner]||[]);return;
    }
    if(path==='/workspace/list'){await json([]);return;}
    if(path==='/workspace/validate'){
      if(url.searchParams.get('path')==='/old'){validationRoute=route;return;}
      await json({path:url.searchParams.get('path'),resolved:url.searchParams.get('path'),valid:true});return;
    }
    if(path==='/tasks'&&request.method()==='POST'){state.createdTasks.push(request.postDataJSON());await json({task_id:'new-task'});return;}
    if(path==='/tasks'){await json(options.tasks?[{task_id:'task-a',name:'Audit task',prompt:'test',status:'waiting',cron_expression:'0 9 * * 1',one_shot:false,next_run_at:'2027-01-11T09:00:00Z'}]:[]);return;}
    if(path==='/tasks/task-a/trigger'){await json({detail:'Synthetic trigger failure',code:'tasks.triggerFailed',params:{}},500);return;}
    if(path==='/approvals/rules'){state.rules.push(request.postDataJSON());await json({ok:true});return;}
    if(path.startsWith('/approvals/')){await json({ok:true});return;}
    if(path==='/commands/complete'){await json({kind:'none',items:[]});return;}
    await json({});
  });
  await page.goto('http://sjtuclaw.test/'+(options.desktop?'?entry=webgui':''));
  if(!options.startUnselected){
    await page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
  }else await page.waitForFunction(()=>document.querySelector('[aria-controls="composer-model-listbox"]')?.textContent.includes('audit-model'));
  return {page,context,state,errors,
    hasUpload:()=>uploadRoutes.length>0,uploadCount:()=>uploadRoutes.length,hasValidation:()=>!!validationRoute,
    hasCreateChat:()=>!!createChatRoute,
    retryCreate:()=>{options.createChatFailure=false;},
    releaseCreateChat:()=>createChatRoute.fulfill({contentType:'application/json',body:JSON.stringify(record('created-chat'))}),
    releaseUpload:async(index=0)=>{
      state.uploadDone=true;
      const requestUrl=new URL(uploadRoutes[index].request().url());
      const owner=requestUrl.searchParams.get('chat_id')||requestUrl.searchParams.get('session_id')||'';
      const attachment={attachment_id:'late-upload-'+index,filename:'audit.txt',mime_type:'text/plain',size:10};
      state.attachmentsByOwner[owner]=[...(state.attachmentsByOwner[owner]||[]).filter(item=>item.attachment_id!==attachment.attachment_id),attachment];
      await uploadRoutes[index].fulfill({contentType:'application/json',body:JSON.stringify(attachment)});
    },
    failUpload:index=>uploadRoutes[index].fulfill({status:500,body:'synthetic failure'}),
    releaseValidation:()=>validationRoute.fulfill({contentType:'application/json',body:JSON.stringify({path:'/old',resolved:'/old',exists:true,is_dir:true,valid:true})})};
}

test('GUI races, uploads, approvals and failure recovery', {timeout:60000}, async () => {
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try{
  {
    const f=await fixture({tasks:true});
    await f.page.locator('.side-btn.tasks').click();
    await f.page.getByRole('button',{name:'Run now',exact:true}).click();
    await f.page.getByRole('alert').filter({hasText:locales.en['tasks.triggerFailed']}).waitFor();
    assert.equal(await f.page.locator('.toast-ok').count(),0);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture();
    await f.page.getByRole('tab',{name:'Session',exact:true}).click();
    await f.page.locator('.side-btn.new-sess').click();
    const field=f.page.getByPlaceholder('/home/you/project/backend');
    await field.fill('/old');await field.press('Enter');
    await f.page.waitForTimeout(100);
    assert(f.hasValidation());
    await field.fill('/new');await f.releaseValidation();
    await f.page.getByRole('button',{name:'Create Session',exact:true}).waitFor();
    await f.page.waitForTimeout(50);
    assert.equal(await f.page.getByRole('button',{name:'Create Session',exact:true}).isEnabled(),false);
    const visible=await field.inputValue();
    await field.press('Enter');
    await f.page.waitForFunction(()=>!document.querySelector('.ws-dialog .dialog-confirm').disabled);
    await f.page.getByRole('button',{name:'Create Session',exact:true}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='created-session');
    assert.equal(visible,'/new'); assert.equal(f.state.createdSessions[0]?.workspace,'/new');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture();
    await f.page.locator('input[type=file]').setInputFiles({name:'audit.txt',mimeType:'text/plain',buffer:Buffer.from('audit text')});
    await f.page.waitForTimeout(100);assert(f.hasUpload());
    await f.page.locator('textarea').fill('Read the uploaded attachment');
    assert.equal(await f.page.locator('.send-btn').isEnabled(),false);
    await f.page.locator('textarea').press('Enter');
    assert.equal(await f.page.evaluate(()=>window.__auditStreamBody),undefined);
    await f.releaseUpload();
    await f.page.getByRole('button',{name:'Close attachment preview',exact:true}).click();
    await f.page.locator('.send-btn').click();
    await f.page.waitForFunction(()=>!!window.__auditStreamBody);
    assert.equal((await f.page.evaluate(()=>window.__auditStreamBody)).message,'Read the uploaded attachment');
    assert.equal(f.state.uploadDone,true);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({approval:true,timeout:0});
    await f.page.clock.install();
    await f.page.locator('textarea').fill('Run the command');await f.page.locator('.send-btn').click();
    await f.page.locator('.approval-banner').waitFor();
    assert.equal(await f.page.locator('.ab-countdown').count(),0);
    await f.page.clock.runFor(300100);
    assert.equal(await f.page.locator('.approval-banner').count(),1);
    assert.equal(await f.page.locator('.toast-ok').count(),0);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({approval:true});
    await f.page.locator('textarea').fill('Run the command');await f.page.locator('.send-btn').click();
    await f.page.locator('.approval-banner').waitFor();
    const hint=await f.page.locator('.ab-always').getAttribute('title');
    await f.page.locator('.ab-always').click();
    await f.page.waitForTimeout(100);
    assert.equal(hint,'Always allow this exact run_command');
    assert.equal(f.state.rules[0].pattern,'echo \"[*]\"');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture();
    await f.page.evaluate(()=>{
      const main=document.querySelector('main.main'),dataTransfer=new DataTransfer();
      main.dispatchEvent(new DragEvent('dragenter',{bubbles:true,cancelable:true,dataTransfer}));
      for(let i=0;i<3;i++)main.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer}));
      main.dispatchEvent(new DragEvent('dragleave',{bubbles:true,cancelable:true,dataTransfer}));
    });
    await f.page.waitForTimeout(50);
    assert.equal(await f.page.locator('.drop-zone.active').count(),0);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({deferChatCreate:true,startUnselected:true});
    await f.page.locator('textarea').fill('First chat message');await f.page.locator('.send-btn').click();
    await f.page.waitForTimeout(100);assert(f.hasCreateChat());
    await f.page.getByRole('tab',{name:'Session',exact:true}).click();
    await f.page.locator('.session-title').filter({hasText:'session-a'}).click();
    await f.page.locator('textarea').fill('A new draft in session-a');
    await f.releaseCreateChat();
    await f.page.waitForFunction(()=>!!window.__auditStreamBody);
    assert.equal(await f.page.locator('.session.active .session-title').innerText(),'session-a');
    assert.equal(await f.page.locator('textarea').inputValue(),'A new draft in session-a');
    assert.equal((await f.page.evaluate(()=>window.__auditStreamBody)).chat_id,'created-chat');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({createChatFailure:true});
    await f.page.locator('.side-btn.new-sess').click();
    await f.page.getByRole('button',{name:'Create Chat',exact:true}).click();
    await f.page.waitForTimeout(100);
    await f.page.getByRole('alert').filter({hasText:locales.en['conversation.createFailed']}).waitFor();
    assert.equal(await f.page.locator('.chat-dialog input').inputValue(),'New Chat');
    f.retryCreate();
    await f.page.getByRole('button',{name:'Create Chat',exact:true}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='created-chat');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({approval:true,timeout:1});
    await f.page.clock.install();
    await f.page.locator('textarea').fill('Run');await f.page.locator('.send-btn').click();
    await f.page.locator('.approval-banner').waitFor();
    await f.page.clock.runFor(1100);
    assert.equal(await f.page.locator('.approval-banner').count(),1);
    assert.equal(await f.page.locator('.ab-countdown').count(),0);
    await f.page.evaluate(()=>window.__auditStreamController.enqueue(new TextEncoder().encode('data: '+JSON.stringify({type:'approval_expired',approval_id:'audit-approval',timeout_seconds:1})+'\n\n')));
    await f.page.locator('.approval-banner').waitFor({state:'hidden'});
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture();
    const file={name:'audit.txt',mimeType:'text/plain',buffer:Buffer.from('audit')};
    await f.page.locator('input[type=file]').setInputFiles(file);
    await f.page.locator('input[type=file]').setInputFiles(file);
    await f.page.waitForTimeout(100);assert.equal(f.uploadCount(),2);
    await f.page.locator('textarea').fill('Keep this draft');
    await f.releaseUpload(0);
    await f.page.getByRole('button',{name:'Close attachment preview',exact:true}).click();
    assert.equal(await f.page.locator('.send-btn').isEnabled(),false);
    assert.equal(await f.page.locator('.upload-progress').count(),1);
    await f.failUpload(1);
    await f.page.getByRole('alert').filter({hasText:'synthetic failure'}).waitFor();
    assert.equal(await f.page.locator('textarea').inputValue(),'Keep this draft');
    assert.equal(await f.page.locator('.send-btn').isEnabled(),true);
    await f.page.locator('input[type=file]').setInputFiles(file);
    await f.page.waitForTimeout(100);assert.equal(f.uploadCount(),3);
    await f.page.locator('.session-title').filter({hasText:'chat-b'}).click();
    await f.releaseUpload(2);
    await f.page.waitForTimeout(100);
    assert.equal(await f.page.locator('.preview-panel').count(),0);
    assert.equal(await f.page.locator('.composer-attachment').count(),0);
    await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
    assert.equal(await f.page.locator('textarea').inputValue(),'Keep this draft');
    await f.page.waitForFunction(()=>document.querySelectorAll('.composer-attachment').length===2);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture();
    const draft=Array.from({length:20},(_,i)=>`draft line ${i+1}`).join('\n');
    await f.page.locator('textarea').fill(draft);
    await f.page.locator('.session-title').filter({hasText:'chat-b'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-b');
    assert.equal(await f.page.locator('textarea').inputValue(),'');
    await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
    assert.equal(await f.page.locator('textarea').inputValue(),draft);
    await f.page.waitForFunction(()=>{const t=document.querySelector('.composer textarea');return t.scrollTop+t.clientHeight>=t.scrollHeight-2;});
    await f.page.reload();
    await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
    assert.equal(await f.page.locator('textarea').inputValue(),draft);
    await f.page.waitForFunction(()=>{const t=document.querySelector('.composer textarea');return t.scrollTop+t.clientHeight>=t.scrollHeight-2;});
    await f.page.locator('.send-btn').click();
    await f.page.waitForFunction(()=>!!window.__auditStreamBody);
    assert.equal(await f.page.locator('textarea').inputValue(),'');
    await f.page.locator('.session-title').filter({hasText:'chat-b'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-b');
    await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
    assert.equal(await f.page.locator('textarea').inputValue(),'');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({startUnselected:true});
    await f.page.locator('textarea').fill('New chat draft');
    await f.page.locator('input[type=file]').setInputFiles({name:'audit.txt',mimeType:'text/plain',buffer:Buffer.from('audit')});
    await f.page.waitForTimeout(100);
    assert.equal(f.uploadCount(),1);
    await f.releaseUpload(0);
    await f.page.waitForFunction(()=>document.querySelectorAll('.composer-attachment').length===1);
    assert.equal(await f.page.locator('textarea').inputValue(),'New chat draft');
    await f.page.getByRole('button',{name:'Close attachment preview',exact:true}).click();
    await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
    assert.equal(await f.page.locator('textarea').inputValue(),'');
    assert.equal(await f.page.locator('.composer-attachment').count(),0);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  for(const [width,locale] of [[1024,'zh_CN'],[1440,'en'],[1920,'zh_TW']]){
    const f=await fixture({width,locale,createChatFailure:true});
    await f.page.locator('.side-btn.new-sess').click();
    await f.page.getByRole('button',{name:locales[locale]['conversation.createChat'],exact:true}).click();
    await f.page.getByRole('alert').filter({hasText:locales[locale]['conversation.createFailed']}).waitFor();
    assert.equal(await f.page.locator('.chat-dialog input').inputValue(),locales[locale]['conversation.newChat']);
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  {
    const f=await fixture({tasks:true});
    await f.page.locator('.side-btn.tasks').click();
    await f.page.getByRole('tab',{name:'Recurring',exact:true}).click();
    await f.page.locator('.task-recurring .task-kind').selectOption('weekly');
    await f.page.getByRole('button',{name:'Mon',exact:true}).waitFor();
    assert.match(await f.page.locator('.task-preview').innerText(),/Mon/);
    await f.page.getByPlaceholder('Morning Canvas digest').fill('weekly');
    await f.page.getByRole('button',{name:'Add task',exact:true}).click();
    await f.page.waitForFunction(()=>document.querySelector('.task-toggle button[aria-selected=true]')?.textContent==='One-shot');
    assert.equal(f.state.createdTasks[0].cron_expression,'0 9 * * mon');
    await f.page.getByRole('tab',{name:'Recurring',exact:true}).click();
    await f.page.locator('.task-recurring .task-kind').selectOption('weekdays');
    assert.match(await f.page.locator('.task-preview').innerText(),/Weekdays/);
    await f.page.getByPlaceholder('Morning Canvas digest').fill('workdays');
    await f.page.getByRole('button',{name:'Add task',exact:true}).click();
    await f.page.waitForFunction(()=>document.querySelector('.task-toggle button[aria-selected=true]')?.textContent==='One-shot');
    assert.equal(f.state.createdTasks[1].cron_expression,'0 9 * * mon-fri');
    assert.deepEqual(f.errors,[]); await f.context.close();
  }
  for(const [width,locale,desktop] of [[1024,'zh_CN',false],[1440,'en',true],[1920,'zh_TW',false]]){
    const f=await fixture({width,locale,desktop,auth:true});
    await f.page.locator('.side-btn.settings').click();
    await f.page.locator('#settings-tab-auth').click();
    const card=f.page.locator('[data-auth-site="shuiyuan"]');
    await card.locator('.auth-site-actions button').click();
    const link=card.locator('a.auth-action');
    await link.waitFor();
    const header=card.locator('.auth-site-head');
    assert.equal(await header.locator('a.auth-action').count(),1);
    const headerBounds=await header.boundingBox(), linkBounds=await link.boundingBox();
    assert.ok(Math.abs(linkBounds.x+linkBounds.width-headerBounds.x-headerBounds.width)<2);
    assert.ok(Math.abs(linkBounds.y+linkBounds.height/2-headerBounds.y-headerBounds.height/2)<2);
    const placeholder=locale==='en'?'Paste API key':locale==='zh_CN'?'粘贴 API Key':'貼上 API Key';
    assert.equal(await card.locator('textarea').getAttribute('placeholder'),placeholder);
    assert.equal(await card.locator('textarea').getAttribute('aria-label'),placeholder);
    assert.equal(await link.getAttribute('target'),'_blank');
    assert.equal(await link.getAttribute('rel'),'noopener noreferrer');
    assert.equal(await card.locator('.dialog-confirm').isEnabled(),false);
    const popupPromise=f.page.waitForEvent('popup');
    await link.click();
    const popup=await popupPromise;await popup.close();
    assert.equal(new URL(f.page.url()).hostname,'sjtuclaw.test');
    await card.locator('textarea').fill('synthetic encrypted response');
    await card.locator('.dialog-confirm').click();
    await card.getByRole('alert').filter({hasText:locales[locale]['errors.auth.verifyFailed']}).waitFor();
    assert.equal(await card.locator('textarea').inputValue(),'synthetic encrypted response');
    f.state.authFailure=false;
    await card.locator('.dialog-confirm').click();
    await card.locator('textarea').waitFor({state:'detached'});
    assert.equal(await card.locator('.auth-pill.on').count(),1);
    assert.equal(f.state.authCalls.filter(call=>call.type==='complete').length,2);
    assert.equal(f.state.authCalls.find(call=>call.type==='complete').body.encrypted_payload,'synthetic encrypted response');
    assert.equal(await card.locator('.auth-error').count(),0);
    const bounds=await card.boundingBox();
    assert.ok(bounds.width>0 && bounds.x+bounds.width<=width);
    await f.page.screenshot({path:`/tmp/shuiyuan-auth-${width}.png`});
    await card.locator('.auth-site-actions button').click();
    await card.locator('textarea').waitFor();
    await card.locator('.auth-authorization-actions .dialog-cancel').click();
    await card.locator('textarea').waitFor({state:'detached'});
    assert.equal(await card.locator('.auth-pill.on').count(),1);
    await card.locator('.auth-site-actions button').click();
    await card.locator('textarea').waitFor();
    await f.page.screenshot({path:`/tmp/shuiyuan-auth-expanded-${width}.png`});
    await f.page.locator('#settings-tab-ui').click();
    await f.page.waitForTimeout(100);
    assert.equal(f.state.authCalls.filter(call=>call.type==='cancel').length,2);
    assert.deepEqual(f.errors,[]);await f.context.close();
  }
}finally{
  await browser.close();
}

});

test('all UI locales translate controls, defaults, states and persisted display descriptors', {timeout:60000}, async () => {
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try {
  for(const locale of ['en','zh_CN','zh_TW']) {
    const labels=locales[locale];
    const f=await fixture({locale,tasks:true,approval:true,approvalRisk:true,messages:[
      {type:'assistant',content:'Raw model answer: New Chat / Copied / errors.titleUsed'},
      {type:'error',content:'synthetic original diagnostic',ui_message:{code:'errors.titleUsed',params:{}}},
      {type:'cmd',result:{title:'Memories (1)',title_ui:{code:'command.memories',params:{count:1}},lines:['Raw memory content / user-title']}}
    ]});
    await f.page.getByText('Raw model answer: New Chat / Copied / errors.titleUsed',{exact:true}).waitFor();
    await f.page.locator('.error-card').filter({hasText:labels['errors.titleUsed']}).waitFor();
    assert.equal(await f.page.locator('.cmd-result-title').textContent(),labels['command.memories'].replace('{count}','1'));
    assert.match(await f.page.locator('.cmd-result-line').textContent(),/Raw memory content/);
    await f.page.locator('.perm-mode-trigger').click();
    await f.page.getByRole('option',{name:labels['permissions.accept_edits'],exact:true}).click();
    assert.equal(f.state.commandCalls.at(-1).input,'/approval accept_edits');
    assert.equal(await f.page.locator('.perm-mode-trigger').innerText(),labels['permissions.accept_edits']);
    await f.page.locator('[aria-controls="composer-model-listbox"]').click();
    assert.equal(await f.page.locator('.model-effort-head span').innerText(),labels['models.effortLabel']);
    assert.equal(await f.page.locator('.model-effort-head strong').innerText(),labels['models.effort.medium']);
    await f.page.locator('.model-effort-control input').press('Escape');
    await f.page.locator('.side-btn.settings').click();
    await f.page.locator('#settings-tab-providers').click();
    await f.page.getByText(labels['providers.baseUrl'],{exact:true}).waitFor();
    assert.equal(await f.page.getByRole('button',{name:labels['providers.addModel'],exact:true}).count(),1);
    await f.page.locator('.provider-model-grid .mc-field').filter({hasText:labels['settings.maxOutputTokens']}).locator('input').fill('999K');
    await f.page.locator('.mc-flash.error').filter({hasText:labels['validation.inputReserve'].split('{model}')[1]}).waitFor();
    await f.page.locator('#settings-tab-runtime').click();
    await f.page.getByText(labels['runtime.maxToolCalls'],{exact:true}).waitFor();
    await f.page.getByText(labels['runtime.runTimeout'],{exact:true}).waitFor();
    await f.page.screenshot({path:`/tmp/i18n-runtime-${locale}.png`});
    await f.page.locator('.settings-head .close').click();
    await f.page.locator('.side-btn.tasks').click();
    await f.page.getByRole('tab',{name:labels['tasks.recurring'],exact:true}).click();
    await f.page.locator('.task-kind').selectOption('minutes');
    await f.page.locator('.task-recurring input[type=number]').fill('1');
    await f.page.locator('.task-preview').filter({hasText:labels['tasks.schedule.everyMinute']}).waitFor();
    await f.page.locator('.task-kind').selectOption('weekly');
    const monday=await f.page.locator('.task-weekdays button').first().innerText();
    assert.equal(monday,locale==='en'?'Mon':locale==='zh_CN'?'周一':'週一');
    assert.equal(await f.page.locator('.hist-row .hist-status').first().textContent(),labels['tasks.status.waiting']);
    const schedule=await f.page.locator('.hist-row .hist-meta').first().innerText();
    assert.ok(schedule.includes(labels['tasks.next'].split('{time}')[0]));
    if(locale!=='en')assert.doesNotMatch(schedule,/Jan|Mon|next:|Weekly on/);
    await f.page.screenshot({path:`/tmp/i18n-tasks-${locale}.png`});
    await f.page.getByRole('button',{name:labels['tasks.runNow'],exact:true}).click();
    await f.page.getByRole('alert').filter({hasText:labels['tasks.triggerFailed']}).waitFor();
    await f.page.locator('.hist-close').click();
    await f.page.locator('.composer textarea').fill('Raw user text, keep unchanged');
    await f.page.locator('.send-btn').click();
    await f.page.getByRole('dialog',{name:labels['approval.dialog'],exact:true}).waitFor();
    await f.page.getByText(labels['approval.risk.sudo'],{exact:false}).waitFor();
    assert.match(await f.page.locator('.ad-cmd').innerText(),/sudo echo "synthetic"/);
    await f.page.getByRole('button',{name:labels['approval.approve'],exact:true}).click();
    await f.page.evaluate(()=>window.__auditStreamController.enqueue(new TextEncoder().encode('data: '+JSON.stringify({type:'ask_user',ask_id:'synthetic-ask',tool_call_id:'synthetic-call',question:'Raw model question',options:['Raw option'],allow_chat:true})+'\n\n')));
    await f.page.getByRole('dialog',{name:labels['interaction.dialog'],exact:true}).waitFor();
    assert.equal(await f.page.locator('.ask-question').innerText(),'Raw model question');
    assert.equal(await f.page.locator('.ask-option').innerText(),'Raw option');
    assert.equal(await f.page.locator('.ask-input').getAttribute('placeholder'),labels['interaction.placeholder']);
    await f.page.screenshot({path:`/tmp/i18n-interaction-${locale}.png`});
    assert.deepEqual(f.errors,[]);
    await f.context.close();
  }
 } finally {await browser.close();}
});


test('first-run Providers starts empty and the first saved model enables sending', {timeout:30000}, async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try {
  for(const locale of ['en','zh_CN','zh_TW']) {
    const labels=locales[locale];
    const f=await fixture({locale,emptyCatalog:true});
    await f.page.locator('.composer textarea').fill('Synthetic draft before model configuration');
    assert.equal(await f.page.locator('.send-btn').isEnabled(),false);
    await f.page.locator('.side-btn.settings').click();
    await f.page.locator('#settings-tab-providers').click();
    await f.page.getByRole('button',{name:labels['providers.addProvider'],exact:true}).click();
    assert.equal(await f.page.locator('.provider-model-head .mc-pill').innerText(),locale==='en'?'DEFAULT':labels['providers.default']);
    const fields=f.page.locator('.provider-fields .mc-input');
    await fields.nth(0).fill('Synthetic provider');
    await fields.nth(2).fill('https://synthetic.invalid/v1');
    await fields.nth(3).fill('synthetic-key');
    await f.page.locator('.provider-model-grid .mc-field input').first().fill('synthetic-model');
    await f.page.locator('.provider-model-grid .mc-field input').first().press('Tab');
    await f.page.getByRole('button',{name:labels['providers.save'],exact:true}).click();
    await f.page.locator('.toast-ok').filter({hasText:labels['settings.saved']}).waitFor();
    assert.equal(f.state.catalog.default.model_name,'synthetic-model');
    assert.equal(f.state.catalog.default.provider_id,'new-provider');
    await f.page.locator('.settings-head .close').click();
    await f.page.waitForFunction(()=>!document.querySelector('.send-btn').disabled);
    assert.equal(await f.page.locator('.composer textarea').inputValue(),'Synthetic draft before model configuration');
    assert.deepEqual(f.errors,[]);
    await f.context.close();
  }
 }finally{await browser.close();}
});


test('desktop surfaces keep one content column and usable forms in both themes', {timeout:120000}, async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try {
  const dimensions=[[1024,640],[1280,800],[1440,1000],[1920,1080]];
  for(const [index,[width,height]] of dimensions.entries()) for(const theme of ['dark','light']) {
    const locale=['en','zh_CN','zh_TW'][index%3];
    const f=await fixture({width,locale,theme,tasks:true,auth:true,messages:[
      {type:'user',content:'Synthetic layout check'},
      {type:'assistant',content:'A long synthetic answer. '.repeat(100)+'\n\n- first item\n- second item'}
    ]});
    try {
      await f.page.setViewportSize({width,height});
      await f.page.locator('.paper-body').waitFor();
      const geometry=await f.page.evaluate(()=>{
        const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,width:r.width};};
        return {answer:rect('.paper-body'),composer:rect('.composer'),overflow:document.documentElement.scrollWidth>innerWidth};
      });
      assert.equal(geometry.overflow,false);
      assert.ok(Math.abs(geometry.answer.width-geometry.composer.width)<1,JSON.stringify(geometry));
      assert.ok(Math.abs(geometry.answer.x-geometry.composer.x)<1,JSON.stringify(geometry));
      assert.ok(geometry.answer.width<=768);
      await f.page.locator('.side-btn.settings').click();
      for(const tab of ['ui','providers','runtime','auth']) {
        await f.page.locator('#settings-tab-'+tab).click();
        await f.page.locator('.settings-pane-body').waitFor();
        if(tab==='providers')await f.page.locator('.provider-card').waitFor();
        if(tab==='runtime')await f.page.locator('.runtime-fields').waitFor();
        if(tab==='auth')await f.page.locator('[data-auth-site="shuiyuan"]').waitFor();
        const size=await f.page.evaluate(()=>{
          const panel=document.querySelector('.settings-content').getBoundingClientRect();
          const body=document.querySelector('.settings-pane-body');
          const footer=document.querySelector('.settings-footer');
          const r=footer.getBoundingClientRect();
          const save=footer.querySelector('button:last-child')?.getBoundingClientRect();
          return {panelWidth:panel.width,bodyOverflow:body.scrollWidth>body.clientWidth,footerY:r.y,footerBottom:r.bottom,saveBottom:save?.bottom,saveTop:save?.top,panelBottom:panel.bottom};
        });
        assert.ok(size.panelWidth>=650,JSON.stringify({width,tab,size}));
        assert.equal(size.bodyOverflow,false,JSON.stringify({width,tab,size}));
        if(tab!=='auth') {
          assert.ok(size.saveTop>=size.footerY && size.saveBottom<=size.panelBottom,JSON.stringify(size));
        }
        if(tab==='providers') {
          const styles=await f.page.locator('.provider-fields .mc-input').evaluateAll(els=>els.map(e=>{const s=getComputedStyle(e);return {height:e.getBoundingClientRect().height,background:s.backgroundColor,border:s.border,radius:s.borderRadius,font:s.fontSize};}));
          assert.ok(styles.every(s=>JSON.stringify(s)===JSON.stringify(styles[0])),JSON.stringify(styles));
          const modelName=f.page.locator('.provider-model-grid .mc-field').first().locator('input');
          await modelName.fill('synthetic-model-'+('long-name-'.repeat(20)));await modelName.press('Tab');
          assert.equal(await f.page.locator('.settings-pane-body').evaluate(e=>e.scrollWidth>e.clientWidth),false);
          await f.page.locator('.settings-pane-body').evaluate(el=>{el.scrollTop=el.scrollHeight;});
          await f.page.getByRole('button',{name:locales[locale]['providers.addProvider'],exact:true}).click();
          assert.equal(await f.page.locator('.provider-card').count(),2);
        }
      }
      await f.page.locator('.settings-head .close').click();
      await f.page.locator('.side-btn.tasks').click();
      const task=await f.page.locator('.tasks-panel').boundingBox();
      assert.ok(task.width>=700 && task.height<=700 && task.y>=0 && task.y+task.height<=height,JSON.stringify(task));
      const background=await f.page.locator('.task-create-inner').evaluate(e=>getComputedStyle(e).backgroundImage);
      assert.equal(background,'none');
      await f.page.locator('.hist-close').click();
      await f.page.getByRole('tab',{name:locales[locale]['mode.session'],exact:true}).click();
      await f.page.locator('.session-title').filter({hasText:'session-a'}).click();
      const input=f.page.locator('.composer textarea');
      await input.fill('');
      await f.page.waitForFunction(()=>document.querySelector('.composer textarea').getBoundingClientRect().height<=44);
      await input.fill(Array.from({length:7},(_,i)=>`line ${i+1}`).join('\n'));
      await f.page.waitForTimeout(100);
      const seven=await input.evaluate(el=>({rect:el.getBoundingClientRect().height,scrollHeight:el.scrollHeight,scrollable:el.classList.contains('is-scrollable')}));
      assert.equal(seven.scrollable,false,JSON.stringify(seven));
      assert.ok(seven.rect>=seven.scrollHeight-1,JSON.stringify(seven));
      await input.fill('A multiline draft\n'.repeat(20));
      await f.page.waitForFunction(()=>document.querySelector('.composer textarea').classList.contains('is-scrollable'));
      assert.equal(await input.inputValue(),'A multiline draft\n'.repeat(20));
      await input.click();
      await f.page.keyboard.press('Control+A');
      await f.page.keyboard.type('short');
      await f.page.waitForFunction(()=>document.querySelector('.composer textarea').getBoundingClientRect().height<=44);
      assert.deepEqual(f.errors,[]);
    } finally {await f.context.close();}
  }
 } finally {await browser.close();}
});

// These cases intentionally delay responses across owner/run boundaries.
function pendingRoute() {let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};}
async function chooseMode(f,name) {await f.page.getByRole('tab',{name,exact:true}).click();await f.page.waitForFunction(name=>document.querySelector('.topbar-mode-switch [aria-selected=true]')?.textContent===name,name);}
async function chooseOwner(f,id) {await f.page.locator('.session-title').filter({hasText:id}).click();await f.page.waitForFunction(id=>document.querySelector('.session.active .session-title')?.textContent===id,id);}
async function sendSynthetic(f,text,number) {await f.page.locator('.composer textarea').fill(text);await f.page.locator('.send-btn').click();await f.page.waitForFunction(number=>window.__auditStreamNumber===number,number);}
async function endSynthetic(f,text='',status='cancelled') {
 await f.page.evaluate(({text,status})=>{
   const controller=window.__auditStreamController;
   for(const event of [{type:'done',full_text:text},{type:'run_activity',phase:'end',run_id:'audit-run',started_at:'2026-10-19T00:00:00Z',status,duration_ms:196000}])controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n'));
   controller.close();
 },{text,status});
}

test('owner generations reject delayed snapshots, old interactions and stale controls',{timeout:90000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const check=async(options,work)=>{const f=await fixture(options);try{await work(f);assert.deepEqual(f.errors,[]);}finally{await f.context.close();}};
 try {
  await check({},async f=>{
   await sendSynthetic(f,'new turn',1);
   await chooseMode(f,'Session');await chooseOwner(f,'session-a');
   let held;const entered=pendingRoute();let requests=0;
   await f.context.route('**/chats/chat-a',async route=>{
     requests++;
     if(requests===1){held=route;entered.resolve();return;}
     await route.fulfill({contentType:'application/json',body:JSON.stringify({...record('chat-a'),messages:[{type:'assistant',content:'canonical answer'}]})});
   });
   await chooseMode(f,'Chat');await entered.promise;
   await endSynthetic(f,'canonical answer','completed');
   await f.page.waitForFunction(()=>!document.querySelector('.send-btn.running') && !document.querySelector('.run-group'));
   await held.fulfill({contentType:'application/json',body:JSON.stringify({...record('chat-a'),messages:[{type:'assistant',content:'stale snapshot'}]})});
   await f.page.waitForTimeout(80);
   assert.equal(await f.page.getByText('canonical answer',{exact:true}).count(),1);
   assert.equal(await f.page.getByText('stale snapshot',{exact:true}).count(),0);
  });
  await check({approval:true,approvalOnce:true},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/approvals/audit-approval/approve',async route=>{held=route;entered.resolve();});
   await sendSynthetic(f,'first',1);await f.page.locator('.approval-banner').waitFor();
   await f.page.getByRole('button',{name:locales.en['approval.approve'],exact:true}).click();await entered.promise;
   await endSynthetic(f);await f.page.waitForFunction(()=>!document.querySelector('.send-btn.running'));
   await sendSynthetic(f,'second',2);
   await held.fulfill({status:500,contentType:'application/json',body:'{"detail":"synthetic failure"}'});
   await f.page.waitForTimeout(80);
   assert.equal(await f.page.locator('.approval-banner').count(),0);
   assert.equal(await f.page.locator('.run-running').count(),1);
  });
  await check({},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/chats/chat-a',async route=>{held=route;entered.resolve();});
   await f.context.route('**/commands/dispatch',route=>route.fulfill({contentType:'application/json',body:'{"kind":"error","message":"synthetic rejection"}'}));
   await f.context.route('**/sessions/session-a',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...record('session-a','session'),approval_mode:'full'})}));
   await f.page.locator('.perm-mode-trigger').click();await f.page.getByRole('option',{name:locales.en['permissions.full'],exact:true}).click();await entered.promise;
   await chooseMode(f,'Session');await chooseOwner(f,'session-a');
   await held.fulfill({contentType:'application/json',body:JSON.stringify({...record('chat-a'),approval_mode:'ask'})});
   await f.page.waitForTimeout(80);
   assert.equal(await f.page.locator('.perm-mode-trigger').innerText(),locales.en['permissions.full']);
  });
  await check({},async f=>{
   await chooseMode(f,'Session');await chooseOwner(f,'session-a');
   let held;const entered=pendingRoute();
   await f.context.route('**/commands/complete?*',async route=>{held=route;entered.resolve();});
   await f.page.locator('.composer textarea').fill('/');await entered.promise;await chooseMode(f,'Chat');
   await held.fulfill({contentType:'application/json',body:JSON.stringify({kind:'commands',items:[{insert:'/approval ',display:'/approval',description:'synthetic'}],replace_from:0})});
   await f.page.waitForTimeout(80);assert.equal(await f.page.locator('.cmd-popup').count(),0);
  });
  await check({},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/chats',async route=>{if(route.request().method()!=='GET'){await route.fallback();return;}held=route;entered.resolve();});
   await sendSynthetic(f,'old run',1);await endSynthetic(f);await entered.promise;
   await f.page.locator('.side-btn.new-sess').click();await f.page.getByRole('button',{name:'Create Chat',exact:true}).click();
   await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='created-chat');
   await held.fulfill({contentType:'application/json',body:JSON.stringify([record('chat-a'),record('chat-b')])});
   await f.page.waitForTimeout(80);
   assert.equal(await f.page.locator('.session-title').filter({hasText:'created-chat'}).count(),1);
   assert.equal(await f.page.locator('.session.active .session-title').innerText(),'created-chat');
  });
  const two=structuredClone(catalog);two.providers.audit.models.alternate=auditModel;
  await check({catalog:two},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/chats/chat-a',async route=>{if(route.request().method()!=='PATCH'){await route.fallback();return;}held=route;entered.resolve();});
   await f.page.locator('[aria-controls="composer-model-listbox"]').click();await f.page.getByRole('option',{name:'alternate',exact:true}).click();await entered.promise;
   await f.page.locator('.composer textarea').fill('wait for model commit');await f.page.locator('.send-btn').click();
   await f.page.waitForTimeout(80);assert.equal(await f.page.evaluate(()=>window.__auditStreamBody),undefined);
   await held.fulfill({contentType:'application/json',body:JSON.stringify({...record('chat-a'),model_selection:{...selection,model_name:'alternate'}})});
   await f.page.waitForFunction(()=>window.__auditStreamNumber===1);
   assert.equal((await f.page.evaluate(()=>window.__auditStreamBody)).message,'wait for model commit');
  });
  await check({catalog:two},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/chats/chat-a',async route=>{if(route.request().method()!=='PATCH'){await route.fallback();return;}held=route;entered.resolve();});
   await f.page.locator('[aria-controls="composer-model-listbox"]').click();await f.page.getByRole('option',{name:'alternate',exact:true}).click();await entered.promise;
   await chooseMode(f,'Session');await chooseOwner(f,'session-a');await chooseMode(f,'Chat');
   await f.page.waitForFunction(()=>document.querySelector('[aria-controls="composer-model-listbox"]')?.textContent.includes('alternate'));
   assert.match(await f.page.locator('[aria-controls="composer-model-listbox"]').innerText(),/alternate/);
   await held.fulfill({contentType:'application/json',body:JSON.stringify({...record('chat-a'),model_selection:{...selection,model_name:'alternate'}})});
   await f.page.waitForTimeout(80);
   assert.match(await f.page.locator('[aria-controls="composer-model-listbox"]').innerText(),/alternate/);
  });
  await check({catalog:two},async f=>{
   let held;const entered=pendingRoute();
   await f.context.route('**/chats/chat-a',async route=>{if(route.request().method()!=='PATCH'){await route.fallback();return;}held=route;entered.resolve();});
   await f.page.locator('[aria-controls="composer-model-listbox"]').click();await f.page.getByRole('option',{name:'alternate',exact:true}).click();await entered.promise;
   await f.page.locator('.composer textarea').fill('keep draft on model failure');await f.page.locator('.send-btn').click();
   await held.fulfill({status:500,contentType:'application/json',body:'{"detail":"synthetic failure"}'});
   await f.page.getByRole('alert').waitFor();
   assert.equal(await f.page.evaluate(()=>window.__auditStreamBody),undefined);
   assert.equal(await f.page.locator('.composer textarea').inputValue(),'keep draft on model failure');
  });
  await check({},async f=>{
   await chooseOwner(f,'chat-b');
   let held;const entered=pendingRoute();
   await f.context.route('**/attachments?*',async route=>{if(route.request().method()!=='GET'){await route.fallback();return;}held=route;entered.resolve();});
   await chooseOwner(f,'chat-a');await entered.promise;
   await f.page.locator('input[type=file]').setInputFiles({name:'synthetic.txt',mimeType:'text/plain',buffer:Buffer.from('synthetic attachment')});
   await f.page.waitForTimeout(80);assert.equal(f.uploadCount(),1);await f.releaseUpload();
   await f.page.getByRole('button',{name:'Close attachment preview',exact:true}).click();
   await held.fulfill({contentType:'application/json',body:'[]'});await f.page.waitForTimeout(80);
   assert.equal(await f.page.locator('.files-btn').count(),1);
  });
  await check({},async f=>{
   await sendSynthetic(f,'unsaved input',1);
   await f.page.evaluate(()=>{
     for(const event of [{type:'text',text:'unsaved answer'},{type:'error',code:'errors.historySave',params:{},persisted:false,detail:'synthetic storage failure'}])window.__auditStreamController.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n'));
   });
   await endSynthetic(f,'','failed');await f.page.waitForFunction(()=>!document.querySelector('.send-btn.running'));
   assert.equal(await f.page.locator('.error-card').count(),1);
   await chooseMode(f,'Session');await chooseOwner(f,'session-a');await chooseMode(f,'Chat');
   assert.equal(await f.page.locator('.error-card').count(),1);
   assert.equal(await f.page.getByText('unsaved answer',{exact:true}).count(),1);
  });
  await check({},async f=>{
   await sendSynthetic(f,'retry state',1);
   await f.page.evaluate(()=>window.__auditStreamController.enqueue(new TextEncoder().encode('data: '+JSON.stringify({type:'run_retry',run_id:'audit-run',request_seq:2,attempt:1,max_retries:3})+'\n\n')));
   await f.page.getByText('Retrying…',{exact:true}).waitFor();
   assert.equal(await f.page.locator('.run-group').count(),1);assert.equal(await f.page.locator('.error-card,.tool-step').count(),0);
   assert.equal(await f.page.getByText('1/3',{exact:true}).count(),0);
  });
  await check({},async f=>{
   await f.page.locator('.side-btn.settings').click();await f.page.locator('#settings-tab-runtime').click();
   const field=f.page.locator('.runtime-fields .settings-field').filter({hasText:'Max retries'}).locator('input');
   assert.equal(await field.inputValue(),'3');assert.equal(await field.getAttribute('min'),'0');
   assert.equal(await f.page.locator('.runtime-fields .settings-note').count(),0);
   await field.fill('0');await f.page.getByRole('button',{name:'Save',exact:true}).click();
   await f.page.locator('.toast-ok').waitFor();assert.equal(f.state.runtime.max_retries,0);
   assert.equal(await field.inputValue(),'0');
  });
 }finally{await browser.close();}
});

test('duplicate legacy run sections cannot leave DOM on another owner or welcome page',{timeout:30000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const f=await fixture({startUnselected:true});
 try {
  const old={run_id:'old',status:'cancelled',started_at:'2026-10-19T00:00:00Z',duration_ms:1};
  const run={run_id:'duplicated',status:'completed',started_at:'2026-10-19T00:00:00Z',duration_ms:196000};
  const rows=[{type:'user',content:'old input'},
    {type:'tool_call',tool_call_id:'old-call',tool_name:'probe',arguments:{},run_id:old.run_id,run:old},
    {type:'tool_result',tool_call_id:'old-call',tool_name:'probe',result:'synthetic interrupted tool',is_error:true,run_id:run.run_id,run},
    {type:'user',content:'continue'},
    {type:'assistant',content:'continued answer',phase:'final',run_id:run.run_id,run}];
  await f.context.route('**/sessions',route=>route.fulfill({contentType:'application/json',body:JSON.stringify([record('session-a','session'),record('session-b','session')])}));
  await f.context.route('**/sessions/session-a',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...record('session-a','session'),messages:rows})}));
  await f.context.route('**/sessions/session-b',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...record('session-b','session'),messages:[{type:'assistant',content:'other answer',phase:'final',run_id:'other',run:{...run,run_id:'other'}}]})}));
  await f.page.reload();await chooseMode(f,'Session');await chooseOwner(f,'session-a');
  assert.equal(await f.page.locator('.run-group').count(),3);
  await f.page.locator('.run-group').filter({hasText:'synthetic interrupted tool'}).locator('summary').click();
  await chooseOwner(f,'session-b');assert.equal(await f.page.locator('.run-group').count(),1);
  assert.equal(await f.page.getByText('synthetic interrupted tool',{exact:true}).count(),0);
  await chooseMode(f,'Chat');await f.page.locator('.chat-empty').waitFor();
  assert.equal(await f.page.locator('.run-group,.error-card').count(),0);
  assert.deepEqual(f.errors,[]);
 }finally{await f.context.close();await browser.close();}
});

test('pending settings saves and task creation preserve one user operation',{timeout:30000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 try {
  for(const tab of ['runtime','providers']) {
   const f=await fixture();
   try {
    let held;
    const endpoint=tab==='runtime'?'/config/runtime':'/config/models';
    await f.context.route('**'+endpoint,async route=>{
      if(route.request().method()!=='PUT')return route.fallback();
      held=route;
    });
    await f.page.locator('.side-btn.settings').click();await f.page.locator('#settings-tab-'+tab).click();
    const field=tab==='runtime'
      ?f.page.locator('.runtime-fields .settings-field').filter({hasText:'Max retries'}).locator('input')
      :f.page.locator('.provider-fields .mc-field').filter({hasText:'Base URL'}).locator('input');
    const value=tab==='runtime'?'4':'https://changed.invalid';
    await field.fill(value);
    await f.page.locator('.settings-footer .dialog-confirm').click();
    await f.page.waitForTimeout(50);assert(held);
    assert.equal(await field.isDisabled(),true);
    assert.equal(await f.page.locator('.settings-footer .dialog-confirm').isDisabled(),true);
    await held.fulfill({contentType:'application/json',body:JSON.stringify(held.request().postDataJSON())});
    await f.page.locator('.toast-ok').waitFor();assert.equal(await field.isEnabled(),true);
    assert.equal(await field.inputValue(),value);
    await field.fill(tab==='runtime'?'7':'https://new-draft.invalid');
    assert.equal(await f.page.locator('.settings-footer .dialog-confirm').isEnabled(),true);
    assert.deepEqual(f.errors,[]);
   }finally{await f.context.close();}
  }
  {
   const f=await fixture();
   try {
    const held=[];
    await f.context.route('**/tasks',async route=>{
      if(route.request().method()!=='POST')return route.fallback();
      held.push(route);
    });
    await f.page.locator('.side-btn.tasks').click();
    const name=f.page.locator('.task-create .task-fields input').first();
    await name.fill('One repeated task');
    await f.page.getByRole('tab',{name:'Recurring',exact:true}).click();
    await f.page.locator('.task-kind').selectOption('daily');
    const button=f.page.locator('.task-create-btn');
    await button.dblclick();await f.page.waitForTimeout(50);
    assert.equal(held.length,1);assert.equal(await name.isDisabled(),true);
    await held[0].fulfill({status:500,contentType:'application/json',body:JSON.stringify({detail:'Synthetic create failure'})});
    await f.page.getByRole('alert').waitFor();assert.equal(await name.isEnabled(),true);
    assert.equal(await name.inputValue(),'One repeated task');
    await button.click();await f.page.waitForTimeout(50);assert.equal(held.length,2);
    await held[1].fulfill({contentType:'application/json',body:JSON.stringify({task_id:'only-task'})});
    await f.page.waitForFunction(()=>document.querySelector('.task-create .task-fields input').value==='');
    assert.equal(await name.isEnabled(),true);assert.deepEqual(f.errors,[]);
   }finally{await f.context.close();}
  }
 }finally{await browser.close();}
});

test('scheduled terminal outcomes retain their status and localized notice',{timeout:60000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const cases=[['limited','tasks.limited','alert'],['canceled','tasks.cancelled','status']];
 try {
  for(const locale of ['en','zh_CN','zh_TW']) {
   for(const [status,noticeKey,role] of cases) {
    const f=await fixture({locale});
    try {
     let current='waiting';
     await f.context.route('**/tasks*',route=>route.fulfill({contentType:'application/json',body:JSON.stringify([
       {task_id:status+'-task',name:'Synthetic',prompt:'synthetic',status:current,cron_expression:'0 9 * * mon',one_shot:false}
     ])}));
     await f.page.clock.install();
     await f.page.locator('.side-btn.tasks').click();
     await f.page.locator('.hist-status').filter({hasText:locales[locale]['tasks.status.waiting']}).waitFor();
     await f.page.waitForTimeout(50);current=status;
     await f.page.clock.runFor(4100);
     await f.page.locator('.hist-status').filter({hasText:locales[locale]['tasks.status.'+status]}).waitFor();
     await f.page.locator('.toast-ok, .toast').filter({hasText:locales[locale][noticeKey].replace('{name}','Synthetic')}).waitFor();
     assert.deepEqual(f.errors,[]);
    }finally{await f.context.close();}
   }
  }
 }finally{await browser.close();}
});

test('a task that finishes while another chat is open still reports when that chat returns',{timeout:45000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const f=await fixture();
 try {
  const statuses={'chat-a':'waiting','chat-b':'waiting'};
  await f.context.route('**/tasks*',route=>{
    const chat=new URL(route.request().url()).searchParams.get('chat_id');
    const body=chat?[{task_id:'task-'+chat,name:'Off screen '+chat,prompt:'p',status:statuses[chat],cron_expression:'0 9 * * mon',one_shot:false}]:[];
    return route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
  });
  await f.page.clock.install();
  await f.page.locator('.side-btn.tasks').click();
  await f.page.locator('.hist-status').filter({hasText:locales.en['tasks.status.waiting']}).first().waitFor();
  await f.page.locator('.hist-close').click();
  await f.page.locator('.session-title').filter({hasText:'chat-b'}).click();
  await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-b');
  statuses['chat-a']='completed';
  await f.page.clock.runFor(4200);
  assert.equal(await f.page.locator('.toast-ok').count(),0);
  await f.page.locator('.session-title').filter({hasText:'chat-a'}).click();
  await f.page.waitForFunction(()=>document.querySelector('.session.active .session-title')?.textContent==='chat-a');
  await f.page.locator('.toast-ok').filter({hasText:locales.en['tasks.completed'].replace('{name}','Off screen chat-a')}).waitFor({timeout:8000});
  assert.deepEqual(f.errors,[]);
 }finally{await f.context.close();await browser.close();}
});

test('unknown errors show the same plain text live and after reload',{timeout:30000},async()=>{
 browser=await chromium.launch({executablePath,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const f=await fixture();
 try {
  await sendSynthetic(f,'synthetic error probe',1);
  const reason='HTTP 502 · upstream failure\n<script>window.__errorExecuted=true</script> '+ 'long-reason-'.repeat(40);
  const descriptor={code:'errors.agentFailed',params:{},message:reason,detail:'full synthetic SDK reason'};
  // Keep the stream open until we have checked the live card.
  await f.page.evaluate(event=>window.__auditStreamController.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n')),
    {type:'error',persisted:true,...descriptor});
  await f.page.locator('.error-card').waitFor();
  assert.equal(await f.page.locator('.error-card').innerText(),reason);
  const key=await f.page.evaluate(()=>window.__auditStreamBody.chat_id);
  const rows=[{type:'user',content:'synthetic error probe'},{type:'error',content:reason,ui_message:descriptor}];
  await f.context.route('**/chats/'+key,route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...record(key),messages:rows})}));
  await endSynthetic(f,'','failed');
  await f.page.waitForFunction(()=>!document.querySelector('.send-btn.running'));
  await f.page.reload();await chooseOwner(f,key);
  await f.page.locator('.error-card').waitFor();
  assert.equal(await f.page.locator('.error-card').innerText(),reason);
  assert.equal(await f.page.evaluate(()=>window.__errorExecuted),undefined);
  const box=await f.page.locator('.error-card').evaluate(element=>({width:element.clientWidth,scrollWidth:element.scrollWidth,whiteSpace:getComputedStyle(element).whiteSpace}));
  assert.equal(box.whiteSpace,'pre-wrap');assert.ok(box.scrollWidth<=box.width+1);
  assert.deepEqual(f.errors,[]);
 }finally{await f.context.close();await browser.close();}
});
