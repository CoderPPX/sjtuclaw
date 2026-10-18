// Browser behavior uses fully intercepted synthetic pages; no external requests.
import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {build} from 'esbuild';
import {chromium} from 'playwright';

const root=fileURLToPath(new URL('../',import.meta.url));
const source=await fs.readFile(root+'app/webgui/BrowserPage.py','utf8');
const guard=source.match(/MAIN_PAGE_GUARD_SCRIPT = r"""([\s\S]*?)"""/)[1];
const executablePath=process.env.SJTUCLAW_TEST_BROWSER || '/opt/google/chrome/chrome';
const bundle=await build({stdin:{contents:`import {renderAssistantMarkdown} from './lib/markdown.js';window.renderMarkdown=renderAssistantMarkdown;document.getElementById('content').innerHTML=renderAssistantMarkdown('[external](https://external.example/link) [relative](/other) [anchor](#part) [download](/downloads/synthetic) [mail](mailto:synthetic@example.invalid)');`,resolveDir:root+'app/webgui',loader:'js'},bundle:true,write:false,format:'iife'});
let browser;
test.before(async()=>{browser=await chromium.launch({headless:true,executablePath});});
test.after(async()=>{await browser?.close();});

async function fixture(lock) {
  const context=await browser.newContext();
  if(lock)await context.addInitScript(`if(window.top===window){${guard}}`);
  await context.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname==='/bundle.js')return route.fulfill({contentType:'text/javascript',body:bundle.outputFiles[0].text});
    if(url.pathname==='/downloads/synthetic')return route.fulfill({headers:{'content-type':'application/octet-stream','content-disposition':'attachment; filename="synthetic.txt"'},body:'synthetic download'});
    if(url.pathname==='/frame')return route.fulfill({contentType:'text/html',body:'<p>synthetic preview</p>'});
    if(url.origin!=='http://app.invalid'||url.pathname==='/other')return route.fulfill({contentType:'text/html',body:'<p>synthetic external destination</p>'});
    return route.fulfill({contentType:'text/html',body:'<!doctype html><div id="content"></div><iframe src="/frame"></iframe><div id="part">section</div><script src="/bundle.js"></script>'});
  });
  const page=await context.newPage();
  page.setDefaultTimeout(6000);
  await page.goto('http://app.invalid/?entry=webgui');
  await page.getByRole('link',{name:'external',exact:true}).waitFor();
  return {context,page};
}

test('normal browser opens Markdown links separately and keeps anchors/downloads',async()=>{
  const {context,page}=await fixture(false);
  try {
    for(const [name,url] of [['external','https://external.example/link'],['relative','http://app.invalid/other']]){
      const pending=context.waitForEvent('page');
      await page.getByRole('link',{name,exact:true}).click();
      const popup=await pending;await popup.waitForLoadState();
      assert.equal(popup.url(),url);
      assert.equal(await popup.evaluate(()=>window.opener),null);
      assert.equal(page.url(),'http://app.invalid/?entry=webgui');
      await popup.close();
    }
    await page.getByRole('link',{name:'anchor',exact:true}).click();
    assert.equal(new URL(page.url()).hash,'#part');
    const pending=page.waitForEvent('download');
    await page.getByRole('link',{name:'download',exact:true}).click();
    const download=await pending;assert.equal(download.suggestedFilename(),'synthetic.txt');
    assert.equal(new URL(page.url()).hash,'#part');
    assert.equal(await page.locator('a[href^="mailto:"]').count(),0);
  }finally{await context.close();}
});

test('desktop document script blocks zoom and synthetic links without affecting preview frames',async()=>{
  const {context,page}=await fixture(true);
  try {
    assert.equal(await page.evaluate(()=>{const event=new WheelEvent('wheel',{ctrlKey:true,cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),true);
    assert.equal(await page.evaluate(()=>{const event=new WheelEvent('wheel',{metaKey:true,cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),true);
    assert.equal(await page.evaluate(()=>{const event=new WheelEvent('wheel',{cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),false);
    for(const modifier of ['ctrlKey','metaKey'])for(const key of ['+','=','-','_','0']){
      assert.equal(await page.evaluate(({modifier,key})=>{const event=new KeyboardEvent('keydown',{[modifier]:true,key,cancelable:true,bubbles:true});window.dispatchEvent(event);return event.defaultPrevented;},{modifier,key}),true);
    }
    assert.equal(await page.evaluate(()=>{const event=new KeyboardEvent('keydown',{ctrlKey:true,key:'c',cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),false);
    await page.evaluate(()=>document.querySelector('a[href^="https:"]').click());
    assert.equal(context.pages().length,1);
    assert.equal(page.url(),'http://app.invalid/?entry=webgui');
    await page.evaluate(()=>document.querySelector('a[href="#part"]').click());
    assert.equal(new URL(page.url()).hash,'#part');
    const iframe=page.frames().find(frame=>frame.url().endsWith('/frame'));
    assert.ok(iframe);
    assert.equal(await iframe.evaluate(()=>{const event=new WheelEvent('wheel',{ctrlKey:true,cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),false);
    // A real click remains eligible for the native OS-browser navigation path.
    const pending=context.waitForEvent('page');
    await page.getByRole('link',{name:'external',exact:true}).click();
    const popup=await pending;await popup.waitForLoadState();
    assert.equal(popup.url(),'https://external.example/link');await popup.close();
  }finally{await context.close();}
});


test('Markdown list markers stay within the answer column and wrapped lines align',async()=>{
  const {context,page}=await fixture(false);
  try {
    const index=await fs.readFile(root+'app/webgui/index.html','utf8');
    const inline=index.match(/<style>([\s\S]*?)<\/style>/)[1];
    await page.addStyleTag({content:inline});
    for(const path of ['app.css','chatgpt.css'])await page.addStyleTag({content:await fs.readFile(root+'app/webgui/'+path,'utf8')});
    await page.addStyleTag({content:'body{display:block;overflow:auto}#content{width:420px;margin:32px}.paper-body{font-family:Arial,sans-serif}'});
    const source='可能的原因：\n\n- 用户名拼写不完全准确，这段示例内容足够长，需要换行来检查列表正文的对齐方式。\n- 账号状态发生变化\n  - 嵌套原因\n\n后续说明。\n\n98. 第一项\n99. 第二项\n100. 第三项\n\n- 松散列表第一段\n\n  同一项的第二段\n\n- 松散列表第二项';
    await page.evaluate(source=>{document.getElementById('content').className='paper-body';document.getElementById('content').innerHTML=window.renderMarkdown(source);},source);
    for(const theme of ['dark','light']) {
      await page.evaluate(theme=>document.documentElement.dataset.theme=theme,theme);
      const geometry=await page.evaluate(()=>{
        const body=document.querySelector('.paper-body'),list=body.querySelector('ul'),item=list.firstElementChild;
        const range=document.createRange();range.selectNodeContents(item.firstChild);
        const lines=[...range.getClientRects()].filter(rect=>rect.width>0);
        const nested=list.querySelector('ul'),ordered=body.querySelector('ol');
        return {left:body.getBoundingClientRect().left,itemLeft:item.getBoundingClientRect().left,
          lineLefts:lines.map(rect=>rect.left),marker:getComputedStyle(item).listStylePosition,
          indent:parseFloat(getComputedStyle(list).paddingInlineStart),
          nestedLeft:nested.firstElementChild.getBoundingClientRect().left,
          nestedMargin:parseFloat(getComputedStyle(nested).marginTop),
          orderedLeft:ordered.firstElementChild.getBoundingClientRect().left};
      });
      assert.equal(geometry.marker,'outside');
      assert.ok(geometry.indent>=20 && geometry.indent<=28);
      assert.ok(geometry.itemLeft>geometry.left);
      assert.ok(geometry.lineLefts.length>=2);
      assert.ok(geometry.lineLefts.every(left=>Math.abs(left-geometry.itemLeft)<1));
      assert.ok(geometry.nestedLeft>geometry.itemLeft);
      assert.ok(geometry.nestedMargin<=4);
      assert.ok(geometry.orderedLeft>geometry.itemLeft);
      await page.screenshot({path:`/tmp/markdown-lists-${theme}.png`});
    }
  }finally{await context.close();}
});
