// Run with live.py. Exercise real mouse gestures against an isolated clipboard.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1280,height:950}});
  page.setDefaultTimeout(10000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  // Avoid touching the Mac pasteboard and allow deterministic race/failure tests.
  await page.addInitScript(()=>{
    window.clip={text:'',async readText(){return this.text;},async writeText(text){
      if (this.fail) throw Error('denied');
      if (this.pause) await new Promise(done=>this.release=done);
      this.text=text;
    }};
    Object.defineProperty(navigator,'clipboard',{value:window.clip});
  });
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  const s=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  const input=page.locator('#source');
  const hit=i=>page.locator('.hit[data-offset="'+i+'"]');
  const ready=async expected=>{
    await page.waitForFunction(text=>document.querySelector('#source').value===text &&
      document.body.dataset.state==='ready',expected);
  };
  async function drag(a,b,reverse=false) {
    const start=await hit(a).boundingBox(),end=await hit(b-1).boundingBox();
    const points=[[start.x+0.5,start.y+start.height/2],[end.x+end.width-.5,end.y+end.height/2]];
    if (reverse) points.reverse();
    await page.mouse.move(...points[0]);
    await page.mouse.down();
    await page.mouse.move(...points[1],{steps:26});
    await page.mouse.up();
  }
  const clipboard=()=>page.evaluate(()=>window.clip.text);
  await ready(s);
  // Heading text is editable, but delimiters and generated numbers are not.
  for (const text of ['Machine Learned Hamiltonians','A demonstration manuscript','Introduction','Results']) {
    const start=s.indexOf(text), end=start+text.length;
    assert.equal(await hit(start-1).count(),0);
    assert.equal(await hit(end).count(),0);
    await hit(start).click({position:{x:1,y:5}});
    await page.keyboard.press('Backspace');
    assert.equal(await input.inputValue(),s);
    await drag(start,end);
    assert.equal(await page.locator('.selection.blocked').count(),0);
    await page.keyboard.press('Meta+c');
    assert.equal(await clipboard(),text);
    await page.keyboard.type('New');
    await ready(s.slice(0,start)+'New'+s.slice(end));
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.press('Backspace');
    await ready(s.slice(0,start)+'Nw'+s.slice(end));
    await page.keyboard.press('Meta+z');
    await page.keyboard.press('Meta+z');
    await page.keyboard.press('Meta+z');
    await page.keyboard.press('Meta+z');
    await ready(s);
  }
  await hit(s.indexOf('demonstration')).dblclick();
  await page.keyboard.press('Meta+x');
  await ready(s.replace('demonstration',''));
  assert.equal(await clipboard(),'demonstration');
  await page.keyboard.press('Meta+z');
  await ready(s);
  await hit(s.indexOf('Learned')).dblclick();
  await page.keyboard.press('Meta+x');
  await ready(s.replace('Learned',''));
  assert.equal(await clipboard(),'Learned');
  await page.keyboard.press('Meta+z');
  await ready(s);
  const a=s.indexOf('We develop'),b=s.indexOf('motion.')+7;
  const block=s.slice(a,b);
  const key=k=>page.keyboard.press(k);
  const caret=async()=>Number(await page.getAttribute('.caret','data-offset'));
  const copied=async expected=>{
    await key('Meta+c');
    assert.equal(await clipboard(),expected);
  };
  await hit(a+1).click({position:{x:1,y:5}});
  await key('Shift+ArrowRight');
  await copied('e');
  await key('Shift+ArrowLeft');
  assert.equal(await page.locator('.selection').count(),0);
  await key('Shift+ArrowLeft');
  await copied('W');
  await key('ArrowRight');
  assert.equal(await caret(),a+1);
  await hit(s.indexOf('Introduction')).click({position:{x:1,y:5}});
  await key('Shift+ArrowLeft');
  assert.equal(await page.locator('.selection.blocked').count(),1);
  await key('Backspace');
  assert.equal(await input.inputValue(),s);
  await drag(a,a+2,true);
  await key('Shift+ArrowLeft');
  await copied('\n\nWe');
  await key('Shift+ArrowRight');
  await copied('We');
  await key('Shift+ArrowRight');
  await copied('e');
  await key('ArrowLeft');
  await key('Shift+ArrowDown');
  const low=await caret();
  assert(low>a+2 && low<b);
  await copied(s.slice(a+1,low));
  await key('Shift+ArrowUp');
  assert.equal(await caret(),a+1);
  assert.equal(await page.locator('.selection').count(),0);
  await key('Shift+ArrowRight');
  await key('X');
  await ready(s.slice(0,a+1)+'X'+s.slice(a+2));
  await key('Meta+z');
  await ready(s);
  await drag(a,b);
  assert.equal(await page.locator('.selection').count(),2);
  await hit(a+1).click({button:'right'});
  await page.screenshot({path:'.local/selection.png'});
  await page.click('#copy');
  assert.equal(await clipboard(),block);
  assert.equal(await input.inputValue(),s);
  await page.click('#editToggle');
  await page.click('#cut');
  await ready(s.slice(0,a)+s.slice(b));
  assert.equal(await clipboard(),block);
  await page.keyboard.press('Meta+z');
  await ready(s);
  const i=s.indexOf('molecule'),j=i+8;
  await drag(i,j,true);
  await page.keyboard.press('Meta+c');
  assert.equal(await clipboard(),'molecule');
  await page.keyboard.press('Meta+x');
  await ready(s.slice(0,i)+s.slice(j));
  await page.click('#editToggle');
  await page.click('#paste');
  await ready(s);
  await hit(i+1).dblclick();
  await page.keyboard.press('Control+c');
  assert.equal(await clipboard(),'molecule');
  await page.keyboard.type('Z');
  await ready(s.replace('molecule','Z'));
  await page.click('#undo');
  await ready(s);
  const start=s.indexOf('molecular simulations');
  await drag(start,b);
  await page.keyboard.press('Control+c');
  assert.equal(await clipboard(),s.slice(start,b));
  await page.keyboard.press('Control+x');
  await ready(s.slice(0,start)+s.slice(b));
  await page.click('#undo');
  await ready(s);
  await drag(i,j);
  await page.evaluate(()=>window.clip.fail=true);
  await page.keyboard.press('Control+x');
  await page.getByText(/Clipboard access failed/).waitFor();
  assert.equal(await input.inputValue(),s);
  await page.evaluate(()=>{window.clip.fail=false;window.clip.pause=true;});
  await page.keyboard.press('Meta+x');
  await hit(a).click();
  await page.evaluate(()=>window.clip.release());
  assert.equal(await input.inputValue(),s);
  await drag(a,s.indexOf('The equation')+3);
  await page.waitForSelector('.selection.blocked');
  await page.click('#editToggle');
  assert(await page.isDisabled('#cut') && await page.isDisabled('#copy'));
  await page.click('#inspect');
  assert.equal(await input.evaluate(el=>el.value.slice(el.selectionStart,el.selectionEnd)),
               s.slice(a,s.indexOf('The equation')+3));
  assert.equal(await input.inputValue(),s);
  // Two authors sit side by side on the same typeset baseline.
  const authors=fs.readFileSync('experiments/incremental/authors.tex','utf8').replaceAll('  ','\u00a0 ');
  await input.fill(authors);
  await page.click('#applySource');
  await ready(authors);
  await page.click('#cancel');
  for (const email of ['first@university.edu','second@university.edu']) {
    const start=authors.indexOf(email);
    assert.equal(await hit(start-1).count(),0);
    assert.equal(await hit(start+email.length).count(),0);
    await hit(start).click({position:{x:1,y:5}});
    await key('Backspace');
    assert.equal(await input.inputValue(),authors);
    await key('_');
    await ready(authors.slice(0,start)+'\\_'+authors.slice(start));
    assert.equal(await caret(),start+2);
    await key('Backspace');
    await ready(authors);
  }
  await page.evaluate(()=>{window.clip.pause=false;});
  await drag(authors.indexOf('First Author'),authors.indexOf('Second Author')+6);
  await page.waitForSelector('.selection.blocked');
  await key('Backspace');
  assert.equal(await input.inputValue(),authors);
  let edited=authors;
  for (const [label,name] of [['First Author','Alex Doe'],['Second Author','Bea Doe'],['Physics','Biology'],
                              ['first@university.edu','alex+lab@uni-a.edu'],
                              ['second@university.edu','bea.doe@uni-b.edu']]) {
    const at=edited.indexOf(label);
    await drag(at,at+label.length);
    assert.equal(await page.locator('.selection.blocked').count(),0);
    await page.keyboard.type(name);
    edited=edited.replace(label,name);
    await ready(edited);
    assert(await hit(at).isVisible());
  }
  const email=edited.indexOf('alex+lab');
  await drag(email,email+4);
  await key('Meta+x');
  await ready(edited.replace('alex+lab','+lab'));
  assert.equal(await clipboard(),'alex');
  await key('Meta+z');
  await ready(edited);
  await page.screenshot({path:'.local/two-authors.png'});
  const pdf=page.waitForEvent('download');
  await page.click('#savePdf');
  await (await pdf).saveAs('.local/two-authors.pdf');
  assert.deepEqual(errors,[]);
  console.log('PASS mouse ranges, context and Edit menus, shortcuts, undo, paste, clipboard failure, stale cut and protected TeX');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
