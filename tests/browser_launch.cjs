/* Browser checks against current server-rendered snapshots. No live writes. */
const fs=require('node:fs'),zlib=require('node:zlib'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const bundle=JSON.parse(zlib.gunzipSync(fs.readFileSync(process.env.QA_BUNDLE||'/tmp/ivory-launch-snapshots.gz')).toString());
 const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),args:['--no-sandbox','--disable-dev-shm-usage']});
 const context=await browser.newContext(),page=await context.newPage();
 const errors=[],results=[];let posts=0,fontsLoaded=false;
 page.on('pageerror',error=>errors.push(error.message));
 try{
  await page.route('https://ivory-qa.test/**',async route=>{
   const request=route.request(),url=new URL(request.url());
   if(request.method()==='POST'){
    posts++;
    await route.fulfill({status:400,contentType:'application/json',body:JSON.stringify({error:'Use between 1 and 20 fitting rooms.',field:'rooms'})});return;
   }
   const data=bundle[url.pathname+url.search]||bundle[url.pathname];
   if(!data){await route.fulfill({status:404,body:'QA route not found'});return;}
   if(data.proxy){
    const response=await context.request.get(data.proxy);fontsLoaded=response.ok();await route.fulfill({response});return;
   }
   await route.fulfill({status:data.status,contentType:data.type,body:data.body,headers:data.headers||{}});
  });
  const root='https://ivory-qa.test/admin/shops/willow';
  for(const size of [{width:390,height:844},{width:412,height:915},{width:1440,height:1000}]){
   await page.setViewportSize(size);
   for(const path of ['/onboarding?step=brand','/onboarding?step=details','/onboarding?step=team','/readiness','/collection-import?setup=1']){
    await page.goto(root+path);
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
    assert.equal(overflow,false,`Page overflow at ${size.width}px: ${path}`);
    results.push({width:size.width,path,overflow});
   }
  }
  await page.goto(root+'/onboarding?step=details');
  await page.locator('[name=name]').first().fill('Retained launch test name');
  await page.locator('[name=rooms]').evaluate(input=>input.removeAttribute('max'));
  await page.locator('[name=rooms]').fill('999');
  await page.getByRole('button',{name:'Save boutique & hours',exact:true}).click();
  await page.locator('.field-error').waitFor();
  assert.equal(await page.locator('[name=name]').first().inputValue(),'Retained launch test name');
  assert.equal(await page.locator('[name=rooms]').inputValue(),'999');
  assert.equal(await page.evaluate(()=>document.activeElement.name),'rooms');
  await page.locator('.setup-next [name=reviewed]').check();
  await page.getByRole('button',{name:'Review & continue',exact:true}).click();
  await page.locator('[data-unsaved-message]').waitFor();
  assert.equal(posts,1,'Failed saves must remain dirty and block reviewing unsaved choices');
  assert.equal(fontsLoaded,true,'Use the app fonts for layout checks');
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({retained:true,dirtyReviewBlocked:true,results,scriptErrors:errors,fontsLoaded}));
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
