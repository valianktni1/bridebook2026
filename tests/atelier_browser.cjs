const assert = require('node:assert/strict');
const path = require('node:path');

async function fits(p) {
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1),
    'Page wider than viewport at '+p.url());
}

exports.workspace = async function(p,base,root,shot) {
  for (const id of ['team-day','insights']) {
    await p.locator('[data-open-dialog="'+id+'"]').click({timeout:5000});
    await p.locator('#'+id+'[open]').waitFor({timeout:5000});
    await p.keyboard.press('Escape');
  }
  await p.locator('.mode-switch').click();
  await p.locator('body.evening').waitFor();
  await shot('evening');
  await p.reload();
  await p.locator('body.evening .mode-switch').click();
  await p.goto(base+root+'?tab=dresses');
  await p.locator('[data-budget]').fill('1500',{timeout:5000});
  assert.equal(await p.locator('.dress-card[data-gown]:visible').count(),1);
  await p.locator('.quick-look:visible').click();
  await p.locator('.zoom-view[open]').waitFor();
  assert.ok((await p.locator('.zoom-view').textContent()).includes('Florence'));
  await p.keyboard.press('Escape');
  await p.goto(base+root+'?tab=brides');
  await p.locator('.bride-card-link').first().click();
  await p.locator('#bride-editor[open] .iv-history summary').first().click();
  await p.locator('#bride-editor input[name=Waist]').fill('78');
  await p.getByRole('button',{name:'Record measurements'}).click();
  await p.locator('#bride-editor[open] .iv-history summary').first().click();
  await p.getByText('Waist 78 cm',{exact:false}).first().waitFor({timeout:5000});
  await p.keyboard.press('Escape');
  await p.locator('#bride-editor').waitFor({state:'hidden',timeout:4000});
  await p.getByRole('link',{name:'Add a bride',exact:true}).click();
  await p.locator('#bride-editor[open]').waitFor({timeout:5000});
  assert.equal(await p.locator('#bride-editor input[name=id]').count(),0);
};

exports.customer = async function(browser,base,artifacts,errors,password) {
  const p=await browser.newPage({viewport:{width:360,height:800},locale:'en-GB'});
  p.on('pageerror',e=>errors.push(e.stack));
  p.setDefaultTimeout(6000);
  async function shot(name){
    await p.evaluate(()=>document.fonts.ready);
    await p.screenshot({path:path.join(artifacts,name+'.png'),fullPage:true,animations:'disabled'});
    await fits(p);
  }
  await p.goto(base+'/book/willow');
  await p.locator('.availability-days button').nth(1).click();
  await p.locator('.day-options button:enabled').first().click();
  await p.getByRole('button',{name:'Afternoon',exact:true}).click();
  const times=await p.locator('.time-buttons button:visible').evaluateAll(rows=>rows.map(b=>b.value));
  assert.ok(times.length && times.every(time=>time>='12:00'));
  await p.locator('.time-buttons button:visible').first().click();
  await shot('booking-phone');
  await p.setViewportSize({width:1440,height:1000});
  await shot('booking-wide');
  await p.setViewportSize({width:360,height:800});
  await p.locator('[data-wait-open]').click();
  const wait=p.locator('#join-queue');
  for(const [name,value] of Object.entries({name:'Jade Sample',email:'jade@example.invalid',phone:'07700900000'})){
    await wait.locator('input[name='+name+']').fill(value);
  }
  await wait.locator('input[name=privacy]').check();
  await wait.getByRole('button',{name:'Send waiting list request'}).click();
  await p.waitForURL(/waiting=received/);
  await p.goto(base+'/signup');
  await shot('signup-phone');
  const form=p.locator('[data-trial-signup]');
  for (const [name,value] of Object.entries({name:'Sophie',boutique:'Willow & Rose',email:'sophie@example.invalid'})){
    await form.locator('input[name='+name+']').fill(value);
  }
  await form.locator('[data-trial-next]').click();
  for(const name of ['password','confirm'])await form.locator('input[name='+name+']').fill(password);
  await form.locator('[name=privacy]').check();
  await form.locator('[data-trial-submit]').click();
  await p.waitForURL(/onboarding/);
  await p.getByRole('dialog',{name:'Thank you for joining Ivory Bridal!'}).waitFor();
  await shot('welcome-phone');
  await p.getByRole('button',{name:'Continue setup',exact:true}).click();
  await shot('setup-phone');
  await p.getByRole('button',{name:/Save & check hours/}).click();
  await p.waitForURL(/stage=hours/);
  await fits(p);
  await p.getByRole('link',{name:'Explore the diary'}).click();
  await p.waitForURL(/tab=diary/);
  await p.locator('.quick-nav button').click();
  await shot('menu-phone');
  await p.goto(base+'/shop/'+new URL(p.url()).pathname.split('/')[2]+'?tab=overview');
  await shot('first-day-phone');
  await p.locator('.trial-access a[href$="/trial"]').click();
  await p.getByRole('button',{name:'Request continuation at £20/month'}).waitFor();
  // No request is sent. Verify that Mark can find the newly created trial.
  await p.close();
};

exports.register = async function(p,base,shot) {
  await p.setViewportSize({width:360,height:800});
  await p.goto(base+'/admin?tab=shops');
  await p.locator('[data-shop-search]').fill('willow & rose');
  assert.equal(await p.locator('.iv-row:visible').count(),1);
  await p.locator('.iv-row:visible > summary').click();
  await p.locator('.iv-row:visible .adoption').getByText(/Trial started/).waitFor();
  await fits(p);
  await shot('register-phone');
  await p.goto(base+'/admin?tab=trials');
  await p.locator('[data-shop-search]').fill('willow & rose');
  await p.locator('.iv-row:visible > summary').click();
  await p.getByRole('button',{name:'Copy setup link'}).waitFor({timeout:4000});
  await fits(p);
  await shot('trials-phone');
};
