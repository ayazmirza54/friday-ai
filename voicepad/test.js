// Browser self-check with mocked speech + Claude API. Run: node voicepad/test.js (needs Playwright).
const { chromium } = require('playwright'); const assert = require('assert');
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ permissions: ['clipboard-read','clipboard-write'] });
  const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.addInitScript(() => {
    // fake recognizer: emits a phrase on start, ends on stop
    window.SpeechRecognition = window.webkitSpeechRecognition = class { start(){ setTimeout(()=>this.onresult({resultIndex:0,results:[Object.assign([{transcript:window.SAY}],{isFinal:true})]}),20);} stop(){ setTimeout(()=>this.onend(),10);} };
    window.opened = []; window.open = u => window.opened.push(u);
    const f = window.fetch; window.fetch = async (u, o) => { window.lastBody = JSON.parse(o.body); window.lastHeaders = o.headers; return new Response(JSON.stringify({stop_reason:'end_turn',content:[{type:'text',text:'HOLA'}]})); };
  });
  await p.goto('file://' + require('path').join(__dirname, 'web/index.html'));
  const hold = async (i, say) => { await p.evaluate(s => window.SAY = s, say); const k = p.locator('.key').nth(i); await k.dispatchEvent('pointerdown',{pointerId:1}); await p.waitForTimeout(100); await k.dispatchEvent('pointerup',{pointerId:1}); await p.waitForTimeout(200); };
  assert.equal(await p.locator('.key').count(), 5);
  await hold(0, 'hello world'); assert.equal(await p.textContent('#out'), 'hello world');
  assert.equal(await p.evaluate(() => navigator.clipboard.readText()), 'hello world');
  await hold(2, 'hello'); assert.match(await p.textContent('#status'), /API key/);  // no key yet
  await p.evaluate(() => { const s = JSON.parse(localStorage.voicepad); s.apiKey='k'; localStorage.voicepad = JSON.stringify(s); });
  await p.reload(); await hold(2, 'hello'); assert.equal(await p.textContent('#out'), 'HOLA');
  assert.match(await p.evaluate(() => lastBody.system), /Spanish/); assert.equal(await p.evaluate(() => lastHeaders['x-api-key']), 'k');
  // notes: tap to start, tap to stop
  await p.evaluate(() => window.SAY = 'we ship friday'); const n = p.locator('.key').nth(1);
  await n.dispatchEvent('pointerdown',{pointerId:1}); await n.dispatchEvent('pointerup',{pointerId:1}); await p.waitForTimeout(100);
  assert.match(await p.textContent('#status'), /Recording notes/);
  await n.dispatchEvent('pointerdown',{pointerId:1}); await n.dispatchEvent('pointerup',{pointerId:1}); await p.waitForTimeout(200);
  assert.match(await p.evaluate(() => lastBody.messages[0].content), /we ship friday/);
  // agent key opens claude with query
  await hold(4, 'plan my day'); assert.equal(await p.evaluate(() => opened.at(-1)), 'https://claude.ai/new?q=plan%20my%20day');
  // preset switch + app key tap
  await p.selectOption('#preset', 'Sales'); await hold(0, ''); assert.equal(await p.evaluate(() => opened.at(-1)), 'https://login.salesforce.com');
  assert.equal(await p.locator('#history li').count(), 4);
  // editor rejects javascript: urls via type=url; edit key to custom
  await p.locator('.key .edit').nth(0).click(); await p.fill('#eLabel', 'Docs'); await p.fill('#eTarget', 'https://docs.example.com'); await p.click('#editor button[value=save]'); await p.waitForTimeout(100);
  assert.equal(await p.textContent('.key .label'), 'Docs'); assert.equal(await p.inputValue('#preset'), 'Custom');
  await p.setViewportSize({width:375,height:800}); await p.screenshot({path:require('os').tmpdir()+'/voicepad-mobile.png', fullPage:true});
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= 375), true);
  assert.deepEqual(errs, []); console.log('ALL OK'); await b.close();
})().catch(e => { console.error(e); process.exit(1); });
