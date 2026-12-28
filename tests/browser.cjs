const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs'),assert=require('assert'),path=require('path'),os=require('os');
const artifacts=process.env.SCREENSHOT_DIR||path.join(os.tmpdir(),'bridebook-browser-checks');fs.mkdirSync(artifacts,{recursive:true});
const base=process.env.BROWSER_BASE||'http://127.0.0.1:18768',password='Browser QA phrase only 2026!';
(async()=>{const browser=await chromium.launch(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox','--disable-dev-shm-usage'],headless:true}:{headless:true});try{
 const p=await browser.newPage({viewport:{width:1600,height:1100},locale:'en-GB'}),errors=[];p.on('pageerror',e=>errors.push(e.stack));
 async function shot(name){await p.screenshot({path:path.join(artifacts,name+'.png'),fullPage:true});}
 async function post(url,data){const csrf=await p.locator('input[name=csrf]').first().inputValue();const r=await p.request.post(base+url,{form:{csrf,...data},maxRedirects:0});assert.equal(r.status(),303,await r.text());}
 await p.goto(base);await p.getByLabel('One-time setup key').fill(process.env.BROWSER_SETUP_KEY);await p.getByLabel('Create password · at least 12 characters').fill(password);await p.getByLabel('Repeat password',{exact:true}).fill(password);await p.getByRole('button',{name:'Create my administrator account'}).click();await p.getByLabel('Email address',{exact:true}).fill('admin@ivorydigital.uk');await p.getByLabel('Password',{exact:true}).fill(password);await p.getByRole('button',{name:'Sign in',exact:true}).click();await p.getByRole('heading',{name:'Boutique overview'}).waitFor();await shot('admin-desktop');
 await p.getByRole('link',{name:'Shops & websites'}).click();await p.getByLabel('Shop name',{exact:true}).first().fill('Willow Bridal Studio');await p.getByLabel('Shop code · e.g. willow-bridal').fill('willow');await p.getByLabel('Shop contact email').fill('willow@example.com');await p.getByLabel('Owner’s name').fill('Emma');await p.getByLabel('Owner’s sign-in email').fill('emma@example.com');await p.getByRole('button',{name:'Create shop & queue owner invitation'}).click();await p.locator('#boutique-willow > summary').click();await p.getByRole('link',{name:'Manage shop'}).click();await p.getByRole('heading',{name:'Your day',exact:true}).waitFor();
 const root='/admin/shops/willow';await post(root+'/team',{name:'Sophie',email:'sophie@example.com',job_title:'Senior stylist'});
 await post(root+'/dress',{name:'Arabella',designer:'Ivory Collection',price:'1450',size:'14',description:'Soft lace and a flowing skirt'});
 await post(root+'/dress',{name:'Florence',designer:'Ivory Collection',price:'1800',size:'12',description:'A timeless satin gown'});
 await p.goto(base+root+'?tab=diary');const types=await p.locator('#visit-editor select[name=type_id] option').evaluateAll(o=>o.map(x=>({id:x.value,label:x.textContent})));const type=types.find(x=>x.label.includes('120 minutes'))||types[0];
 const date=new Date();date.setUTCDate(date.getUTCDate()+2);while(date.getUTCDay()===1)date.setUTCDate(date.getUTCDate()+1);const day=date.toISOString().slice(0,10);
 for(const [name,time,staff] of [['Olivia Bennett','09:00','any'],['Amelia Carter','09:00','any'],['Charlotte Wilson','12:00','any'],['Isla Thompson','14:30','any']])await post(root+'/appointment',{type_id:type.id,date:day,time,staff_id:staff,name,email:name.split(' ')[0].toLowerCase()+'@example.com',phone:'07700900111',budget:'£1,500–£2,000',size:'14',comfort:'A calm, unhurried visit',guests:'2',status:name.startsWith('Isla')?'requested':'confirmed'});
 const preview=process.env.STUDIO_PREVIEW!=='0';
 await p.goto(base+root+'?tab=overview&date='+day+(preview?'':'&studio_preview=0'));
 assert.equal(await p.locator('.quick-nav').count(),preview?1:0);await shot('shop-overview-desktop');
 if(preview)await require('./atelier_browser.cjs').workspace(p,base,root,shot);
 await p.goto(base+root+'?tab=diary&view=week&date='+day);assert.equal(await p.locator('.calendar-event').count(),4);await shot('planner-week-desktop');
 if(preview){await p.getByRole("button",{name:"Month",exact:true}).click();assert.ok(await p.locator(".month-grid a").count()>=28);await shot("monthly");await p.locator(".month-picker").getByText("Close",{exact:true}).click();}
 if(preview){
   const initial=p.url();
   await p.getByRole('link',{name:'New appointment',exact:true}).click();
   await p.getByPlaceholder('Find an existing bride by name or email').fill('Olivia');
   await p.locator('.bride-results button').first().click();
   assert.ok(await p.locator('#visit-editor [data-bride-picker]').inputValue());
   await p.keyboard.press('Escape');
   const target=p.locator('.planner-column:not([data-date="'+day+'"]) .add-time[data-time="10:00"]').first();
   const targetDate=await target.getAttribute('data-date');
   await p.locator('.calendar-event.confirmed').first().dragTo(target);
   await p.waitForURL(/proposed=/,{timeout:5000});
   await p.locator('#visit-editor .visit-review').filter({hasText:/Review the new date|could not be confirmed/}).waitFor({timeout:5000});
   assert.equal(await p.locator('#visit-editor input[name=date]').inputValue(),targetDate);
   await p.goto(initial);
   assert.equal(await p.locator('.calendar-event').count(),4);
 }
 await p.getByRole('link',{name:'Day',exact:true}).click();assert.equal(await p.locator('.calendar-event').count(),4);await shot('planner-day-desktop');
 await p.getByRole('link',{name:'Agenda',exact:true}).click();assert.equal(await p.locator('.agenda-list .visit-row').count(),4);await shot('planner-agenda-desktop');
 await p.locator('.agenda-list .visit-row').first().click();await p.locator('#visit-details').waitFor({state:'visible'});if(preview){
   await p.locator('.prep-fold summary').click();await p.getByText('Start consultation').click();
   await p.getByLabel('Designer and gown').fill('Example gown');
   await p.getByRole('button',{name:'Loved it'}).click();
   assert.equal(await p.getByLabel('Private visit notes').inputValue(),'Example gown — Loved it');
   await shot('consultation');
 }
 if(!preview)await p.locator('.prep-fold summary').click();
 await p.getByLabel('Bride’s notes reviewed').check();await p.getByLabel('Favourite gowns prepared').check();await p.getByLabel('Private visit notes').fill('Lace dresses ready, fitting room one.');await p.getByRole('button',{name:'Save visit preparation'}).click();await p.waitForURL(/notice=/);await p.locator('#visit-details').waitFor({state:'visible'});assert.equal(
 await p.getByLabel('Bride’s notes reviewed').isChecked(),true);await shot('visit-preparation-desktop');
 await p.locator('.visit-more > summary').click();
 const brief=await p.getByRole('link',{name:'Print visit brief'}).getAttribute('href');assert.ok((await (await p.request.get(base+brief)).text()).includes('Lace dresses ready'));
 const cal=await p.getByRole('link',{name:'Calendar file'}).getAttribute('href');assert.ok((await (await p.request.get(base+cal)).text()).includes('BEGIN:VEVENT'));
 await p.getByRole('link',{name:'Change visit',exact:true}).click();await p.locator('#visit-editor').waitFor({state:'visible'});await p.locator('#visit-editor select[name=time]').selectOption('09:15');await p.getByRole('button',{name:'Save appointment changes'}).click();await p.waitForURL(/notice=/);await p.getByRole('heading',{name:preview?'Appointment diary':'Your appointment diary.'}).waitFor();
 await p.goto(base+root+'?tab=brides');await p.locator('.bride-card-link').first().click();await p.getByLabel('Styles she loves').fill('Soft lace, A line');await p.getByLabel('Her journey').selectOption('Shortlisting');await p.getByRole('button',{name:'Save bride profile'}).click();await p.waitForURL(/notice=/);await shot('brides-desktop');
 await p.goto(base+root+'?tab=waitlist');await p.getByRole('link',{name:'Add to waitlist',exact:true}).click();const w=p.locator('#waitlist-editor');await w.getByLabel('Existing bride').selectOption({label:'Isla Thompson'});await w.getByLabel('Preferred days or times').fill('Saturday morning');await w.getByRole('button',{name:'Add to cancellation list'}).click();await p.waitForURL(/notice=/);assert.ok((await p.locator('main').innerText()).includes('Saturday morning'));
 await p.goto(base+root+'?tab=settings');await p.getByRole('heading',{name:preview?'Boutique settings':'Make the boutique yours.'}).waitFor();await shot('settings-desktop');
 await p.getByText('Working hours, breaks & time off',{exact:true}).click();let card=p.locator('.staff-card').nth(1);await card.locator(':scope > summary').click();let schedule=card.locator('form[action$="/staff-schedule"]');await schedule.locator('[name=inherit]').uncheck();await schedule.locator(`[name=break_from${(date.getUTCDay()+6)%7}]`).fill('12:00');await schedule.locator(`[name=break_to${(date.getUTCDay()+6)%7}]`).fill('13:00');await schedule.getByRole('button',{name:/working hours/}).click();await p.waitForURL(/notice=/);
 await p.goto(base+root+'?tab=diary&view=day&date='+day);assert.ok(await p.locator('.staff-block').count()>0);await shot('staff-availability-day');
 await p.goto(base+root+'?tab=settings');await p.getByText('Working hours, breaks & time off',{exact:true}).click();card=p.locator('.staff-card').nth(1);await card.locator(':scope > summary').click();const off=card.locator('form[action$="/staff-off"]').first();const holiday=new Date(date);holiday.setUTCDate(holiday.getUTCDate()+10);const holidayDay=holiday.toISOString().slice(0,10);await off.locator('[name=from_date]').fill(holidayDay);await off.locator('[name=to_date]').fill(holidayDay);await off.locator('[name=reason]').fill('Holiday');await off.getByRole('button',{name:/Save time off/}).click();await p.waitForURL(/notice=/);await shot('staff-settings-saved');
 await p.goto(base+'/admin?tab=system');await p.getByRole('button',{name:'Verify backup recovery now'}).click();await p.waitForURL(/notice=/);await p.getByRole('heading',{name:'Your recovery check passed.'}).waitFor();await shot('backup-recovery-desktop');const downloaded=await p.request.get(base+root+'/export/brides');assert.ok((await downloaded.text()).includes('postcode'));

 // The public booking is a complete three-step journey with a real save.
 const customer=await browser.newPage({viewport:{width:412,height:915},locale:'en-GB'});customer.on('pageerror',e=>errors.push(e.stack));await customer.goto(base+'/book/willow?date='+day);await customer.getByRole('heading',{name:'Choose your visit'}).waitFor();await customer.locator('.chosen-type').click();await customer.locator('[name=type_id]').first().check();await customer.locator('.chosen-type[aria-expanded=true]').click();const tomorrow=new Date(date);tomorrow.setUTCDate(tomorrow.getUTCDate()+1);while(tomorrow.getUTCDay()===1)tomorrow.setUTCDate(tomorrow.getUTCDate()+1);await customer.getByLabel('Visit date',{exact:true}).fill(tomorrow.toISOString().slice(0,10));await customer.waitForFunction(()=>document.querySelector('[data-slots]').options.length>1&&document.querySelector('[data-slots]').getAttribute('aria-busy')===null);await customer.locator('.time-buttons button').first().click();await customer.screenshot({path:path.join(artifacts,'customer-visit-mobile.png'),fullPage:true});await customer.getByRole('button',{name:'Continue',exact:true}).click();await customer.getByLabel('Your full name').fill('Emily Newbride');await customer.getByLabel('Email address',{exact:true}).fill('emily@example.com');await customer.getByLabel('Contact phone').fill('07700900222');await customer.getByText(/Add wedding plans and style preferences/).click();await customer.getByLabel('Dress budget · optional').fill('1800');await customer.getByText(/Choose favourite gowns/).click();await customer.locator('[name=dress_ids]').first().check();await customer.getByRole('button',{name:'Continue',exact:true}).click();await customer.getByLabel('I agree that').check();await customer.screenshot({path:path.join(artifacts,'customer-review-mobile.png'),fullPage:true});await customer.getByRole('button',{name:'Request my bridal appointment',exact:true}).click();await customer.getByRole('heading',{name:'Your request is with us.'}).waitFor();assert.ok(new URL(customer.url()).pathname.endsWith('/thanks'));assert.equal(await customer.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await customer.close();
 // A rejected save keeps entered details in the open form.
 await p.goto(base+root+'?tab=diary&date='+day+'&new=1');const f=p.locator('#visit-editor');if(preview)await f.getByRole('button',{name:'Add new bride'}).click();await f.getByLabel('Bride’s full name').fill('Retained Name');await f.getByLabel('Email address',{exact:true}).fill('retained@example.com');await f.getByLabel('Phone number').fill('1');await f.getByLabel('Visit date',{exact:true}).fill(tomorrow.toISOString().slice(0,10));await p.waitForFunction(()=>document.querySelector('#visit-editor [data-slots]').options.length>1&&!document.querySelector('#visit-editor [data-slots]').hasAttribute('aria-busy'));await f.locator('[name=time]').selectOption({index:1});await f.getByRole('button',{name:'Save appointment',exact:true}).click();await f.locator('.form-alert').waitFor({state:'visible'});assert.equal(await f.getByLabel('Bride’s full name').inputValue(),'Retained Name');await f.getByRole('link',{name:'Cancel',exact:true}).click();
 await p.setViewportSize({width:412,height:915});for(const [tab,name]of[['overview','overview-mobile'],['diary','planner-mobile'],['brides','brides-mobile'],['settings','settings-mobile'],['website','website-code-mobile'],['messages','messages-mobile']]){await p.goto(base+root+'?tab='+tab+'&date='+day);assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'Page overflow: '+tab);await shot(name);}
 await p.goto(base+'/admin?tab=email');assert.ok(!(await p.content()).includes('/activate?token='));
 // Use the local fixture's mailbox. A platform administrator cannot read the link.
 const activation=require('child_process').execFileSync(process.env.BROWSER_PYTHON,['-c',`
import os,sqlite3,re
from pathlib import Path
db=sqlite3.connect(Path(os.environ["DATA_DIR"])/"bridebook.sqlite3")
body=db.execute("SELECT body FROM outbox WHERE recipient='emma@example.com' AND category='account' AND status='queued' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
print(re.search(r'/activate[?]token=[A-Za-z0-9_-]+',body)[0])
`],{encoding:'utf8'}).trim();
 await p.goto(base+activation);await p.getByLabel('New password · at least 12 characters').fill(password);await p.getByLabel('Repeat password',{exact:true}).fill(password);await p.getByRole('button',{name:'Save my password',exact:true}).click();await p.getByRole('heading',{name:'Password saved'}).waitFor();await shot('shop-login-mobile');await p.getByLabel('Email address',{exact:true}).fill('emma@example.com');await p.getByLabel('Password',{exact:true}).fill(password);await p.getByRole('button',{name:'Sign in',exact:true}).click();await p.getByRole('heading',{name:'Boutique setup',exact:true}).waitFor();
 assert.equal(new URL(p.url()).pathname,'/shop/willow/onboarding');
 await p.goto(base+'/shop/willow?tab=overview'+(preview?'':'&studio_preview=0'));
 if(preview){
   await p.getByRole('heading',{name:'Your day',exact:true}).waitFor();
   await p.locator('.quick-nav button').click();await p.getByText('Classic layout',{exact:true}).click();
 }
 await p.getByRole('heading',{name:'A lovely day starts here.'}).waitFor();assert.equal(await p.getByText('PLATFORM ADMIN',{exact:true}).count(),0);await p.getByText('Menu & account',{exact:true}).click();await p.getByRole('button',{name:'Sign out',exact:true}).first().click();await p.getByRole('heading',{name:'Welcome to Willow Bridal Studio.'}).waitFor();await p.goto(base+'/admin');await p.getByRole('heading',{name:'Boutique overview'}).waitFor();
 if(preview){
   await require('./atelier_browser.cjs').customer(browser,base,artifacts,errors,password);
   await require('./atelier_browser.cjs').register(p,base,shot);
 }
 assert.deepEqual(errors,[]);console.log('PASS: staff shifts/lunch, time off, day unavailable shading, isolated backup recovery in admin, complete export headers, setup, real three-step customer booking, week/day/agenda, overlapping bookings, visit editing, preparation persistence, print/ICS, rich profiles, waitlist, errors retain entered fields, mobile overflow checks, independent shop/admin sessions. Screenshots: '+artifacts);
 }finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
