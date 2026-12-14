function tour(state){
'use strict';
const {q,uk,week,visits,names,staff,types,steps,changes:S,route,key,selected}=state;
const $=(s,r=document)=>r.querySelector(s),all=(s,r=document)=>Array.from(r.querySelectorAll(s));
const home='/shop/willow',diary=home+'?tab=diary',book='/book/willow',customer='/bride';
const signal=x=>parent.postMessage(x,'*'),message=msg=>signal({msg});
const go=(route,msg='')=>signal({route,msg,changes:S}),sync=()=>signal({changes:S});
const location={href:'https://demo.invalid'+route,assign:go};
const memory={getItem:k=>k.startsWith('boutique-layout:')&&S.classic?'classic':null,setItem(){},removeItem(){}};
const urls=a=>new URL(a,'https://demo.invalid'),day=d=>new Date(d+'T12:00:00Z');
const add=(d,n)=>new Date(+day(d)+86400000*n).toISOString().slice(0,10);
const pretty=d=>day(d).toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).replace(',','');
const duration=k=>types.find(t=>t[0]===k)?.[2]||90;
const minute=t=>Number(t.slice(0,2))*60+Number(t.slice(3)),pad=n=>String(n).padStart(2,'0'),clock=t=>pad(Math.floor(t/60))+':'+pad(t%60);
const statusText={confirmed:'Confirmed',requested:'Requested',attended:'Visited',cancelled:'Cancelled','no-show':'Did not attend'};
const nowTime=new Date().toLocaleTimeString('en-GB',{timeZone:'Europe/London',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const apply=(node,txt)=>{if(node)node.textContent=txt};
const root=$('[data-studio-root]');
S.status??={};S.prep??={};S.favourites??=['fallon','penny'];S.moves??={};
for(const [id,v] of Object.entries(visits)){
 if(S.status[id])v.status=S.status[id];
 if(S.moves[id])Object.assign(v,S.moves[id]);
}
const availability=(d,t,person='any',room='any',exclude='')=>{
 if(!d||d<uk||day(d).getUTCDay()===0)return [];
 const answer=[],length=duration(t),hours=S.hours?.[(day(d).getUTCDay()+6)%7];
 if(hours&&!hours.open)return [];
 const busy=Object.entries(visits).filter(([id,v])=>id!==exclude&&v.date===d&&['confirmed','requested'].includes(v.status)).map(([,v])=>v);
 if(S.booking?.date===d&&S.booking.status!=='cancelled')busy.push(S.booking);
 for(let i=hours?minute(hours.from):540;i+length<=(hours?minute(hours.to):1020);i+=15){
  if(d===uk&&clock(i)<=nowTime)continue;
  const overlaps=busy.filter(v=>minute(v.time)<i+length+15&&minute(v.time)+v.duration+15>i);
  const ok=staff.some(([s])=>(!person||person==='any'||person===s)&&[1,2].some(r=>(!room||room==='any'||+room===r)&&!overlaps.some(v=>v.staff===s||v.room===r)));
  if(ok)answer.push(clock(i));
 }
 return answer;
};
// The production slot picker calls this local function. The frame cannot connect to a server.
async function fetch(path){
 const u=urls(path),p=Object.fromEntries(u.searchParams);
 if(!u.pathname.endsWith('/availability'))throw Error('Demo only');
 const get=d=>availability(d,p.type_id,p.staff_id,p.room,p.exclude);
 const limit=types.find(t=>t[0]===p.type_id)?.[3]||3;
 let data={times:get(p.date),maxGuests:limit};
 if(p.next==='1'){
  const dates=[];
  for(let i=1;i<=14&&dates.length<3;i++){
   const d=add(p.date,i),times=get(d);
   if(times.length&&d<=add(uk,365))dates.push({date:d,time:times[0],limit});
  }
  data={dates,through:add(p.date,14)};
 }
 return {ok:true,json:async()=>data};
}
for(const img of all('img[data-photo]'))if(state.photos[img.dataset.photo])img.src=state.photos[img.dataset.photo];
for(const form of all('form'))form.setAttribute('autocomplete','off');
for(const el of all('[autocomplete],input,textarea'))el.setAttribute('autocomplete','off');
for(const el of all('input[type=password]')){el.disabled=true;el.placeholder='Unavailable in the demo'}
for(const el of all('input[type=file]')){el.disabled=true;el.closest('label')?.append(' · Preview only')}
for(const el of all('footer'))if(el.textContent.includes('example.invalid'))el.textContent='Thoughtfully made by Ivory Digital · bridebook.ivorydigital.uk';
if(S.colour){
 document.body.style.setProperty('--plum',S.colour);
 const picker=$('[data-brand-colour]');if(picker)picker.value=S.colour;
}
const bookingForm=$('[data-booking-flow]');
if(bookingForm){
 const f=bookingForm.elements;f.date.min=uk;f.date.max=add(uk,365);
 f.date.value=add(uk,1);
 f.namedItem('name').value='Olivia Bennett';f.email.value='olivia@example.com';f.phone.value='07700 900100';
 const p=document.createElement('p');p.className='help';p.textContent='Use the sample details. No appointment or email will be sent.';
 $('input[name=name]',bookingForm).closest('.form-grid').before(p);
}
if(root){
 if(key.startsWith('overview')){
  const upcoming=Object.entries(visits).filter(([,v])=>['requested','confirmed'].includes(v.status)&&v.date+'T'+v.time>=uk+'T'+nowTime).sort((a,b)=>(a[1].date+a[1].time).localeCompare(b[1].date+b[1].time))[0];
  const panel=$('.next-visit');
  if(upcoming&&panel){
   const [id,v]=upcoming,name=names[v.person];
   apply($('.next-name h2',panel),name);
   apply($('.person-avatar',panel),name.split(' ').map(n=>n[0]).join(''));
   apply($('p',panel),pretty(v.date)+' · '+v.time+' with '+(staff.find(s=>s[0]===v.staff)?.[1]||'the team'));
   for(const tag of all('.mini-tags span',panel))if(tag.textContent.startsWith('Size'))tag.textContent='Size '+(10+v.person%5*2);
   const link=$('a[href*="visit="]',panel);if(link)link.href=diary+'&date='+v.date+'&visit='+id;
  }
 }
 root.dataset.today=uk;root.dataset.selectedDate=selected;
 for(const link of all('.week-strip a')){
  const d=urls(link.getAttribute('href')).searchParams.get('date');apply($('strong',link),+d.slice(-2));
 }
 const columns=all('.planner-column');
 if(root.dataset.view==='week')all('.date-heading').forEach((header,i)=>{
  const d=columns[i]?.dataset.date;if(!d)return;
  header.classList.toggle('today',d===uk);apply($('strong',header),+d.slice(-2));
 });
 const toolbar=$('.planner-toolbar');
 if(toolbar){
  for(const k of ['staff','room','type','status','date'])if(toolbar.elements[k]&&q[k])toolbar.elements[k].value=q[k];
  const h=$('strong',toolbar),n=Math.round((day(selected)-day(week))/86400000),first=add(week,7*Math.floor(n/7));
  if(h)h.textContent=key==='all'?'All dates':root.dataset.view==='day'?pretty(selected):pretty(first).slice(4,-5)+' – '+pretty(add(first,6)).slice(4);
 }
 for(const el of all('input[name=q]'))el.value=q.q||'';
 const editor=$('#visit-editor');
 if(editor){
  const f=$('form',editor).elements;
  if(q.for_bride&&f.bride_id)f.bride_id.value=q.for_bride;
  if(!q.edit)f.date.value=selected<uk?uk:selected;
  if(q.new){editor.setAttribute('data-auto-open','');if(q.time)f.time.add(new Option(q.time,q.time,true,true))}
  if(S.moves[q.edit]){const v=S.moves[q.edit];f.date.value=v.date;f.time.add(new Option(v.time,v.time,true,true))}
 }
 if(q.new_bride)$('#bride-editor')?.setAttribute('data-auto-open','');
 if(q.new_wait)$('#waitlist-editor')?.setAttribute('data-auto-open','');
 const count=Object.values(visits).filter(v=>v.status==='requested').length+(S.booking?.status==='requested'?1:0);
 apply($('.studio-stat.gold strong'),count);
 for(const x of all('.overview-grid.bottom .badge.requested'))if(x.textContent.includes('to review'))x.textContent=count+' to review';
 for(const x of all('.overview-grid.bottom a.button'))if(x.textContent.includes('across all dates'))x.textContent='View all '+count+' across all dates';
 for(const row of all('a[href*="visit="]')){
  const id=urls(row.getAttribute('href')).searchParams.get('visit'),v=visits[id];if(!v)continue;
  const badge=$('.badge',row);
  if(S.status[id]){
   if(badge){badge.className='badge '+v.status;badge.textContent=statusText[v.status]}
   if(row.matches('.calendar-event')){row.classList.remove(...Object.keys(statusText));row.classList.add(v.status);apply($('.event-status',row),statusText[v.status])}
   if(row.closest('.overview-grid.bottom,.daily-actions')&&v.status!=='requested')row.remove();
  }
  if(S.moves[id]){
   const time=$('.visit-time,time',row);if(time?.firstChild)time.firstChild.nodeValue=v.time;
   if(row.matches('.calendar-event')){
    const col=columns.find(c=>c.dataset.date===v.date&&(root.dataset.view!=='day'||c.dataset.staff===v.staff));
    if(col){row.style.top=((minute(v.time)-Number(root.dataset.start))*1.4)+'px';col.append(row)}else row.remove();
   }
  }
  if(row.matches('.calendar-event,.visit-row')&&root.dataset.tab==='diary'){
   const fields={status:v.status,staff:v.staff,room:String(v.room),type:v.kind};
   if(Object.entries(fields).some(([k,value])=>q[k]&&q[k]!=='all'&&q[k]!==value))row.remove();
   const hay=[names[v.person],names[v.person].split(' ')[0]+'@example.com','07700 9001'+pad(v.person),row.textContent,v.date,v.time].join(' ').toLowerCase();
   if(q.q&&!hay.includes(q.q.toLowerCase()))row.remove();
  }
 }
 const list=$('.agenda-list');
 if(list){
  for(const h of all('h3',list))if(!h.nextElementSibling?.classList.contains('visit-row'))h.remove();
  if(!$('.visit-row',list))list.textContent='No appointments match these filters.';
  if(q.q){
   const matches=document.createElement('section');matches.className='panel';
   const heading=document.createElement('h3');matches.append(heading);let count=0;
   names.forEach((name,i)=>{
    const email=name.split(' ')[0].toLowerCase()+'@example.com';
    if(!(name+' '+email+' 07700 9001'+pad(i)).toLowerCase().includes(q.q.toLowerCase()))return;
    const row=document.createElement('div');row.className='person-result';count++;
    const a=document.createElement('a');a.href=home+'?tab=brides&bride=u'+i;a.textContent=name+' · '+email;
    const b=document.createElement('a');b.className='button outline compact';b.href=diary+'&new=1&for_bride=u'+i;b.textContent='Book a visit';
    row.append(a,b);matches.append(row);
   });
   heading.textContent='Matching profiles · '+count;list.prepend(matches);
  }
 }
 const visit=$('#visit-details');
 if(visit){
  const id=q.visit,v=visits[id];
  if(v){
   const badge=$('.visit-summary .badge',visit);
   if(badge){badge.textContent=statusText[v.status];badge.className='badge '+v.status}
   if(S.moves[id])apply($('.visit-summary h3',visit),pretty(v.date)+' · '+v.time);
   for(const input of all('.prep-checks input',visit))input.checked=(S.prep[id]||[]).includes(input.name);
   if(v.status!=='requested')$('button[value=confirmed]',visit)?.closest('form')?.remove();
   if(!['requested','confirmed'].includes(v.status))$('.detail-actions',visit)?.replaceChildren();
   if(v.date>uk||(v.date===uk&&v.time>nowTime))for(const b of all('button[value=attended],button[value=no-show]',visit))b.closest('form').remove();
  }
 }
}
const B=S.booking;
if(B){
 const text=pretty(B.date)+' · '+B.time+'–'+clock(minute(B.time)+B.duration)+' UK time · '+B.guests+' guest'+(B.guests===1?'':'s');
 const card=document.createElement('article');card.className='panel';
 const badge=document.createElement('span');badge.className='badge '+B.status;badge.textContent=statusText[B.status];
 const person=names[B.person]||names[0];
 const title=document.createElement('h2');title.textContent=types.find(t=>t[0]===B.kind)?.[1]||'Sample appointment';
 const p=document.createElement('p');p.textContent=text;
 card.append(badge,title,p);
 if(key==='thanks')$('.booking-success')?.before(card);
 else if(key==='customer'&&!B.person)$('.cards')?.prepend(card);
 else if(key.startsWith('week')||key.startsWith('day')){
  const col=all('.planner-column').find(c=>c.dataset.date===B.date&&(!key.startsWith('day')||c.dataset.staff===B.staff));
  if(col&&(!q.status||q.status==='all'||q.status===B.status)&&(!q.staff||q.staff==='all'||q.staff===B.staff)&&(!q.type||q.type==='all'||q.type===B.kind)&&(!q.room||q.room==='all'||Number(q.room)===B.room)){
   const a=document.createElement('a');a.className='calendar-event colour-rose '+B.status;
   a.href=diary+'&view=agenda&scope=all';a.style.cssText='top:'+((minute(B.time)-Number(root.dataset.start))*1.4)+'px;height:'+(B.duration*1.4-3)+'px;left:0;width:calc(100% - 4px)';
   for(const [el,value] of [['time',B.time],['strong',person],['small',title.textContent],['span',badge.textContent]]){
    const item=document.createElement(el);item.textContent=value;a.append(item);
   }
   col.append(a);
  }
 }
 else if((key.startsWith('overview')||key==='all'||key.startsWith('agenda'))&&(!q.status||q.status==='all'||B.status===q.status)){
  title.textContent=person+' · '+title.textContent;
  const button=document.createElement('button');button.textContent=B.status==='requested'?'Confirm visit':'View bride';
  button.onclick=()=>{if(B.status==='requested'){B.status='confirmed';go(route,'Sample visit confirmed. No email was sent.')}else go(B.person?home+'?tab=brides&bride=u'+B.person:customer)};
  card.append(button);($('.agenda-list')||$('.diary-preview'))?.prepend(card);
 }
}
if(key==='customer'){
 const current=$('form[action="/bride/cancel"]')?.closest('article');
 if(current&&visits.v11.status==='cancelled')current.remove();
 if(current&&S.moves.v11)apply($('strong',current),pretty(visits.v11.date)+' · '+visits.v11.time+' UK time');
 for(const f of all('form[action="/bride/favourite"]')){
  const id=f.elements.id.value,btn=$('button',f);
  function paint(){btn.textContent=S.favourites.includes(id)?'♥ Remove favourite':'♡ Save favourite'}
  paint();f.addEventListener('submit',e=>{e.preventDefault();S.favourites=S.favourites.includes(id)?S.favourites.filter(x=>x!==id):[...S.favourites,id];paint();sync()});
 }
}
if(key==='move'){
 const date=q.date||visits.v11.date;
 for(const input of all('input[name=date]'))input.value=date;
 const sel=$('select[name=time]');sel.replaceChildren(new Option('Choose a time',''));
 for(const t of availability(date,'t','any','any','v11'))sel.add(new Option(t,t));
}
if(S.hours)S.hours.forEach((h,i)=>{const check=$('[name=open'+i+']');if(check){check.checked=h.open;check.form.elements['from'+i].value=h.from;check.form.elements['to'+i].value=h.to}});
const nextStep=()=>{const step=steps[steps.indexOf(state.step)+1];go(step?home+'/onboarding?step='+step:home,'Sample setup updated for this tour.')};
const stay='Demo only. Nothing has been sent or saved.';
document.addEventListener('submit',event=>{
 if(event.defaultPrevented)return;
 event.preventDefault();
 const form=event.target,path=form.getAttribute('action')||urls(route).pathname,body=new FormData(form);
 const get=k=>body.get(k)||'',id=get('id'),action=event.submitter?.value;
 if(form.method.toLowerCase()==='get'){
  const u=urls(path);
  for(const [k,v] of body)if(['tab','view','date','status','staff','type','room','q','scope'].includes(k))u.searchParams.set(k,v);
  go(u.pathname+u.search);return;
 }
 if(path.endsWith('/logout')){go(home,'You’re viewing the sample boutique. No account is signed in.');return}
 if(path===book||path===home+'/appointment'||path.endsWith('/appointment-edit')){
  const rec={person:Number(get('bride_id').slice(1))||0,kind:get('type_id'),date:get('date'),time:get('time'),duration:duration(get('type_id')),guests:+get('guests'),status:get('status')||'requested',staff:get('staff_id')==='any'?'a':get('staff_id'),room:+get('room')||1};
  const free=staff.flatMap(([s])=>[1,2].map(room=>({staff:s,room}))).find(c=>
   (!get('staff_id')||get('staff_id')==='any'||c.staff===get('staff_id'))&&
   (!get('room')||get('room')==='any'||c.room===+get('room'))&&availability(rec.date,rec.kind,c.staff,c.room,id).includes(rec.time));
  if(!free){message('Please choose another available time.');return}
  Object.assign(rec,free);
  if(path.endsWith('/appointment-edit')){rec.person=visits[id].person;S.moves[id]=rec;S.status[id]=rec.status;go(diary+'&view=agenda&scope=all','Sample visit moved. No email was sent.');return}
  S.booking=rec;go(path===book?book+'/thanks':diary+'&view=agenda&scope=all','Sample appointment only. No email was sent.');return;
 }
 if(path.endsWith('/appointment-action')){
  if(visits[id]&&Object.hasOwn(statusText,action)){S.status[id]=action;go(diary+'&view=agenda&scope=all','Sample appointment updated. No email was sent.')}return;
 }
 if(path.endsWith('/preparation')){
  S.prep[id]=all('.prep-checks input:checked',form).map(i=>i.name);sync();message('Checklist updated for this tour. Private notes are not saved.');return;
 }
 if(path.includes('/bride/move/')){S.moves.v11={date:get('date'),time:get('time'),guests:+get('guests')};go(customer,'Sample appointment moved.');return}
 if(path==='/bride/cancel'){S.status.v11='cancelled';go(customer,'Sample visit cancelled. No message was sent.');return}
 if(path.endsWith('/onboarding')){if(action==='later')go(home);else nextStep();return}
 if(path.endsWith('/settings')){
  S.hours=Array.from({length:7},(_,i)=>({open:body.has('open'+i),from:get('from'+i),to:get('to'+i)}));sync();
  if(action==='details'){nextStep();return}message('Opening hours changed for this tour.');return;
 }
 if(path.endsWith('/brand')){
  const colour=get('colour');if(/^#[0-9a-f]{6}$/i.test(colour))S.colour=colour;
  nextStep();return;
 }
 if(path.endsWith('/profile')||path.endsWith('/waitlist-add'))form.closest('dialog')?.close();
 message(stay);
});
document.addEventListener('click',e=>{
 const copy=e.target.closest('[data-copy],[data-print],[data-back]');
 if(copy){e.preventDefault();e.stopImmediatePropagation();if(copy.hasAttribute('data-back'))signal({back:true});else message('Preview only. Printing and copying are disabled.')}
},true);
/*PRODUCTION*/
document.addEventListener('click',e=>{
 if(e.defaultPrevented)return;
 const a=e.target.closest('a');if(!a)return;
 e.preventDefault();const href=a.getAttribute('href')||'';
 if(href.startsWith('#')){document.getElementById(href.slice(1))?.scrollIntoView();return}
 const u=urls(href),path=u.pathname;
 if(u.hostname==='youtu.be'){signal({video:path.slice(1)});return}
 if(u.searchParams.has('studio_preview')){S.classic=u.searchParams.get('studio_preview')==='0';go(route);return}
 if(/\/export\b|\/calendar$/.test(path)){message('File exports are disabled in the demo.');return}
 if(path.endsWith('/collection-import')){message('The live app reads your website. Explore the sample collection here.');go(home+'?tab=dresses','The sample collection shows six imported gowns.');return}
 if(u.protocol==='mailto:'||u.protocol==='tel:'){message('No call or email is sent from this demo.');return}
 if(path.startsWith(home)||path.startsWith(customer)||path.startsWith(book)||path==='/login'||path==='/account'){
  if(path.endsWith('/account')){message('Password changes are disabled in this demo.');return}
  go(path+u.search+u.hash);
 }else message(stay);
});
if(state.hash)document.getElementById(state.hash.slice(1))?.scrollIntoView();
if(key.startsWith('brief')){
 const back=document.createElement('button');back.textContent='Back to visit';back.onclick=()=>signal({back:true});$('.print-toolbar')?.prepend(back);
}
}