/* Isolated Library search/deletion check. Uses temporary shows and never port 8000. */
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn,execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../..');
const running=execFileSync('ps',['-axo','comm='],{encoding:'utf8'});
if(running.split('\n').some(line=>/\/Google Chrome\.app\/Contents\/MacOS\/Google Chrome$/.test(line.trim())))
 throw Error('Quit regular Chrome before this test. No browser was launched.');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const port=Number(process.env.GOLDFISHBRAIN_TEST_PORT||8769),origin=`http://127.0.0.1:${port}`;
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'goldfish-library-profile-'));
 const server=spawn(path.join(root,'venv/bin/python'),[path.join(__dirname,'evaluation_server.py'),String(port)],
   {cwd:root,env:{...process.env,NO_ALBUMENTATIONS_UPDATE:'1'},stdio:['ignore','pipe','pipe']});
 let context;
 try{
  let ready=false;
  for(let i=0;i<300;i++){try{if((await fetch(origin+'/api/state')).ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,100));}
  assert.ok(ready,'Temporary fixture did not start');
  context=await chromium.launchPersistentContext(profile,{headless:true,executablePath:process.env.GOLDFISHBRAIN_BROWSER_EXECUTABLE||undefined,viewport:{width:1080,height:1000}});
  const page=await context.newPage(),errors=[];let structureRequests=0;
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().includes('/structure'))structureRequests++;});
  await page.route('**/*',r=>r.request().url().startsWith(origin+'/')?r.continue():r.abort());
  await page.goto(origin+'/ui/#/library');
  const search=page.getByLabel('Search your shows',{exact:true});await search.waitFor();
  await page.waitForLoadState('networkidle');const initialRequests=structureRequests;
  await search.fill('FiXtUrE');
  assert.equal(await page.getByRole('heading',{name:'Fixture',exact:true}).isVisible(),true);
  assert.equal(await page.getByRole('heading',{name:'Other Case',exact:true}).isVisible(),false);
  await page.waitForTimeout(2200);assert.equal(await search.inputValue(),'FiXtUrE');assert.equal(structureRequests,initialRequests);
  await search.fill('does not exist');await page.getByText('No shows match your search.',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Clear search',exact:true}).click();
  assert.equal(await page.getByRole('heading',{name:'Other Case',exact:true}).isVisible(),true);
  await page.screenshot({path:'/private/tmp/goldfish-library-search-preview.png',fullPage:true});
  const fixtureCard=page.locator('.show').filter({has:page.getByRole('heading',{name:'Fixture',exact:true})});
  await fixtureCard.locator('.chars-toggle').click();
  await page.getByRole('button',{name:'Edit notes for Mara Ellis',exact:true}).click();
  const roleEditor=page.getByRole('region',{name:'Role in the story editor',exact:true});
  const roleText=roleEditor.getByRole('textbox',{name:'Role in the story',exact:true});
  await roleText.fill('Station doctor and guide to the newcomers.');
  await roleEditor.getByRole('button',{name:'Save role',exact:true}).click();
  await roleEditor.getByText('✓ Role saved. It will appear on the next confident or confirmed card.',{exact:true}).waitFor();
  assert.equal((await(await page.request.get(origin+'/api/characters/mara/story-role')).json()).role.text,'Station doctor and guide to the newcomers.');
  await roleEditor.getByRole('button',{name:'Suggest from summaries',exact:true}).click();
  await roleEditor.getByText('Add your Claude API key in Settings to suggest a role.',{exact:true}).waitFor();
  assert.equal(await roleText.inputValue(),'Station doctor and guide to the newcomers.');
  await page.route('**/api/characters/mara/story-role/draft',route=>route.fulfill({status:200,contentType:'application/json',
    body:JSON.stringify({draft:{text:'Guide to the newcomers.',season:1,episode:1,quote:'Mara guides newcomers at the station.'},saved:false})}));
  await roleEditor.getByRole('button',{name:'Suggest from summaries',exact:true}).click();
  await roleEditor.getByText('Draft only. Check the role and its episode, then Save role if it is right.',{exact:true}).waitFor();
  assert.equal(await roleText.inputValue(),'Guide to the newcomers.');
  assert.equal(await roleEditor.locator('details').evaluate(el=>el.open),false);
  await roleEditor.locator('summary').click();
  assert.equal(await roleEditor.locator('details').evaluate(el=>el.open),true);
  assert.equal((await(await page.request.get(origin+'/api/characters/mara/story-role')).json()).role.text,'Station doctor and guide to the newcomers.');
  await roleEditor.getByRole('button',{name:'Save role',exact:true}).click();
  await roleEditor.getByText('✓ Role saved. It will appear on the next confident or confirmed card.',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await page.getByRole('button',{name:'Edit notes for Mara Ellis',exact:true}).click();
  await roleText.waitFor();
  assert.equal(await roleText.inputValue(),'Guide to the newcomers.');
  await page.screenshot({path:'/private/tmp/goldfish-library-role-preview.png',fullPage:true});
  await roleText.fill('');await roleEditor.getByRole('button',{name:'Save role',exact:true}).click();
  await roleEditor.getByText('✓ Role saved. It will appear on the next confident or confirmed card.',{exact:true}).waitFor();
  assert.equal((await(await page.request.get(origin+'/api/characters/mara/story-role')).json()).role,null);
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await page.getByRole('button',{name:'Delete Fixture',exact:true}).click();
  let dialog=page.getByRole('dialog',{name:'Delete Fixture?',exact:true});await dialog.waitFor();
  await dialog.getByRole('button',{name:'Cancel',exact:true}).click();assert.equal(await page.locator('dialog').count(),0);
  assert.equal((await(await page.request.get(origin+'/api/state')).json()).current.show_id,'fixture');
  await page.getByRole('button',{name:'Delete Fixture',exact:true}).click();
  dialog=page.getByRole('dialog',{name:'Delete Fixture?',exact:true});await dialog.waitFor();
  await page.screenshot({path:'/private/tmp/goldfish-library-delete-preview.png',fullPage:true});
  await dialog.getByRole('button',{name:'Delete show',exact:true}).click();
  await page.getByText('Fixture deleted',{exact:true}).waitFor();
  const state=await(await page.request.get(origin+'/api/state')).json();
  assert.equal(state.current.show_id,null);assert.deepEqual(state.shows.map(s=>s.show_id),['other']);
  assert.equal((await page.request.get(origin+'/api/characters/mara/notes')).status(),404);
  await page.getByRole('button',{name:'Use this show',exact:true}).click();
  await page.getByText('● Watching',{exact:true}).waitFor();
  assert.equal((await(await page.request.get(origin+'/api/state')).json()).current.show_id,'other');
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({passed:true,checks:['local case-insensitive search','empty search and clear','no structure refetch while filtering/polling','role save/reopen/clear','draft key error preserves manual text','cancel deletion','confirmed active-show deletion','deleted notes unavailable','other show preserved and usable'],browserErrors:errors}));
 }finally{
  if(context)await context.close();
  if(server.exitCode===null && server.signalCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));}
  fs.rmSync(profile,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
