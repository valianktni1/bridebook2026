export const TODAY=()=>{const d=new Date();return localDate(d)};
export const localDate=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
export const dateObj=s=>new Date(s+'T12:00:00');
export const addDays=(s,n)=>{const d=dateObj(s);d.setDate(d.getDate()+n);return localDate(d)};
export const weekday=s=>dateObj(s).getDay();
export const minutes=s=>{const [h,m]=s.split(':').map(Number);return h*60+m};
export const clock=n=>`${String(Math.floor(n/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`;
export const money=n=>new Intl.NumberFormat('en-GB',{style:'currency',currency:'GBP',maximumFractionDigits:0}).format(n);
export const pretty=(s,opts={day:'numeric',month:'short'})=>s?new Intl.DateTimeFormat('en-GB',opts).format(dateObj(s)):'To follow';
export const weekStart=s=>addDays(s,-((weekday(s)+6)%7));
export const uid=()=>globalThis.crypto?.randomUUID?.()||`${Date.now()}-${Math.random().toString(36).slice(2)}`;
export const guestLimit=(settings,typeId,date)=>{const t=typeFor(settings,typeId);return Number(t?.maxGuests||0)+(date&&weekday(date)===0&&['bridal','second'].includes(typeId)?1:0)};
export const active=a=>!['cancelled','no-show'].includes(a.status);
export const typeFor=(s,id)=>s.types.find(t=>t.id===id);
export function assignments({date,time,typeId,settings,appointments,excludeId='',staffId='any'}){
 const t=typeFor(settings,typeId);if(!t?.active||!date||!/^\d{2}:\d{2}$/.test(time))return [];
 const day=settings.hours[weekday(date)];const start=minutes(time),end=start+Number(t.duration),buffer=Number(settings.buffer);
 if(settings.closedDates?.some(x=>x.date===date))return [];
 if(!day?.open||start<minutes(day.from)||end>minutes(day.to)||!t.days.includes(weekday(date)))return [];
 const conflicts=appointments.filter(a=>a.id!==excludeId&&a.date===date&&active(a)&&start<minutes(a.time)+Number(a.duration)+buffer&&end+buffer>minutes(a.time));
 const rooms=Array.from({length:Number(settings.rooms)},(_,i)=>`Room ${i+1}`),staff=settings.staff.filter(x=>x.active&&(staffId==='any'||staffId===x.id));
 const exclusive=t.exclusive||(settings.exclusiveDays||[]).includes(weekday(date));
 const exclusiveBusy=conflicts.some(a=>a.exclusive);if(exclusiveBusy||exclusive&&conflicts.length)return [];
 const result=[];for(const stylist of staff){if(conflicts.some(a=>a.staffId===stylist.id))continue;for(const room of rooms){if(conflicts.some(a=>a.room===room))continue;result.push({staffId:stylist.id,room:exclusive?'Entire boutique':room})}}
 return exclusive?result.filter((x,i,a)=>a.findIndex(y=>y.staffId===x.staffId)===i):result;
}
export function slots({date,typeId,settings,appointments,staffId='any',excludeId=''}){
 const day=settings.hours[weekday(date)];if(!day?.open)return [];
 const out=[];for(let n=minutes(day.from);n<=minutes(day.to)-30;n+=30){const time=clock(n);if(date===TODAY()&&n<=new Date().getHours()*60+new Date().getMinutes())continue;if(assignments({date,time,typeId,settings,appointments,staffId,excludeId}).length)out.push(time)}return out;
}
export function validateBooking(d,s,apps,excludeId=''){
 const errors={};const t=typeFor(s,d.typeId);
 if(!t?.active)errors.typeId='Choose an appointment type.';
 if(!d.date||d.date<TODAY())errors.date='Choose today or a future date.';
 if(!d.time)errors.time='Choose a time.';
 if(d.date===TODAY()&&d.time&&minutes(d.time)<=new Date().getHours()*60+new Date().getMinutes())errors.time='Choose a time later today or another date.';
 if(!String(d.name||'').trim())errors.name='Please add the bride’s name.';
 if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(d.email||''))errors.email='Enter a valid email address.';
 if(!String(d.phone||'').trim())errors.phone='Add a contact telephone number.';
 const g=Number(d.guests);if(!Number.isInteger(g)||g<0||g>guestLimit(s,d.typeId,d.date))errors.guests=`Choose between 0 and ${guestLimit(s,d.typeId,d.date)} guests.`;
 if(d.weddingDate&&d.weddingDate<d.date)errors.weddingDate='The wedding date must be on or after the appointment.';
 if(d.date&&d.time&&t&&!assignments({date:d.date,time:d.time,typeId:d.typeId,settings:s,appointments:apps,excludeId,staffId:d.staffId||'any'}).length)errors.time='This slot is no longer available. Please choose another.';
 return errors;
}
export function createSeed(){
 const today=TODAY();const hours=[{open:true,from:'10:00',to:'17:00'},{open:false,from:'10:00',to:'17:00'},{open:true,from:'10:00',to:'18:00'},{open:true,from:'10:00',to:'17:00'},{open:true,from:'10:00',to:'18:00'},{open:true,from:'10:00',to:'16:00'},{open:true,from:'10:00',to:'18:00'}];
 const settings={name:'Ivory Bridal',tagline:'A beautiful beginning.',email:'hello@example.com',phone:'0161 496 0123',address:'12 Example Lane, Manchester · demonstration address',buffer:15,rooms:2,exclusiveDays:[0,5],closedDates:[],reminderHours:24,autoConfirm:false,hours,staff:[{id:'michelle',name:'Emma',role:'Boutique owner',active:true},{id:'lyn',name:'Sophie',role:'Senior stylist',active:true},{id:'danielle',name:'Hannah',role:'Senior stylist',active:true},{id:'amy',name:'Lucy',role:'Stylist & fitter',active:true}],types:[{id:'second',name:'Second appointment',short:'Second appointment',duration:90,maxGuests:3,exclusive:false,active:true,public:true,days:[0,2,3,4,5,6],description:'Another look at the dresses you loved, with time for those final questions.',color:'gold'},{id:'bridal',name:'Bridal appointment',short:'Bridal appointment',duration:120,maxGuests:3,exclusive:false,active:true,days:[0,2,3,4,5,6],description:'Two lovely hours to explore, try on and find your favourites.',color:'rose'},{id:'exclusive',name:'Exclusive boutique experience',short:'Exclusive experience',duration:120,maxGuests:4,exclusive:true,active:true,days:[0,5],description:'The boutique to yourselves, with a senior stylist. Fridays and Sundays.',color:'plum'},{id:'fitting',name:'A fitting & finishing touches',short:'Dress fitting',duration:60,maxGuests:2,exclusive:false,active:true,days:[0,2,3,4,5,6],description:'A visit to make sure every little detail feels just right.',color:'sage'},{id:'accessories',name:'Accessories & second look',short:'Accessories',duration:60,maxGuests:2,exclusive:false,active:true,days:[0,2,3,4,5,6],description:'Revisit a favourite gown, or discover those final beautiful details.',color:'gold'}]};
 const brides=[{id:'b1',name:'Olivia Bennett',email:'olivia@example.com',phone:'07700 900101',weddingDate:addDays(today,190),budget:'£1,000–£1,500',size:'12',style:'Soft lace, relaxed and romantic',notes:'Prefers a calm appointment. Bringing mum and her sister.',dressIds:['fallon','faye'],created:today},{id:'b2',name:'Sophie Adams',email:'sophie@example.com',phone:'07700 900102',weddingDate:addDays(today,220),budget:'£1,500–£2,000',size:'16',style:'A-line or a soft ballgown',notes:'Would love to try a veil with her favourite.',dressIds:['penny'],created:today},{id:'b3',name:'Amelia Clarke',email:'amelia@example.com',phone:'07700 900103',weddingDate:addDays(today,150),budget:'Up to £1,000',size:'10',style:'Simple, modern and clean',notes:'Interested in an off-the-peg dress.',dressIds:['piper','patsy'],created:today},{id:'b4',name:'Isla Thompson',email:'isla@example.com',phone:'07700 900104',weddingDate:addDays(today,90),budget:'£1,000–£1,500',size:'14',style:'Already chosen her dress',notes:'Second fitting. Check the length with her shoes.',dressIds:['florrie'],created:today},{id:'b5',name:'Grace Wilson',email:'grace@example.com',phone:'07700 900105',weddingDate:addDays(today,270),budget:'£1,500–£2,000',size:'18',style:'Open to ideas',notes:'Her first time trying on wedding dresses.',dressIds:['faye'],created:today},{id:'b6',name:'Ella Morgan',email:'ella@example.com',phone:'07700 900106',weddingDate:addDays(today,180),budget:'£1,000–£1,500',size:'12',style:'Something with sleeves',notes:'',dressIds:[],created:today}];
 const dresses=[{id:'fallon',name:'Fallon',designer:'Stella York',price:1500,image:'@@fallon@@',available:true},{id:'faye',name:'Faye',designer:'Stella York',price:1599,image:'@@faye@@',available:true},{id:'florrie',name:'Florrie',designer:'Stella York',price:1399,image:'@@florrie@@',available:true},{id:'penny',name:'Penny',designer:'Demo collection',price:1199,image:'@@penny@@',available:true},{id:'piper',name:'Piper',designer:'Demo collection',price:999,image:'@@piper@@',available:true},{id:'patsy',name:'Patsy',designer:'Demo collection',price:999,image:'@@patsy@@',available:true}];
 const appointments=[];let d=today;while(!hours[weekday(d)].open)d=addDays(d,1);
 const defs=[['b1',d,'10:00','bridal','lyn','confirmed'],['b2',d,'10:30','fitting','amy','confirmed'],['b3',d,'13:00','bridal','danielle','pending'],['b4',d,'14:00','fitting','amy','confirmed'],['b5',addDays(d,1),'10:00','bridal','michelle','pending'],['b6',addDays(d,2),'12:30','accessories','lyn','confirmed']];
 for(const [brideId,want,time,typeId,staffId,status] of defs){let date=want;for(let i=0;i<7&&!settings.hours[weekday(date)].open;i++)date=addDays(date,1);const ass=assignments({date,time,typeId,settings,appointments,staffId});if(!ass.length)continue;const bride=brides.find(b=>b.id===brideId),t=typeFor(settings,typeId);appointments.push({id:uid(),brideId,date,time,typeId,duration:t.duration,exclusive:t.exclusive||(settings.exclusiveDays||[]).includes(weekday(date)),staffId:ass[0].staffId,room:ass[0].room,status,guests:2,notes:'',dressIds:[...bride.dressIds],created:new Date().toISOString()})}
 brides.forEach((b,i)=>{const parts=b.name.split(' ');Object.assign(b,{firstName:parts[0],lastName:parts.slice(1).join(' '),heard:['Google','Instagram','Word of Mouth','Referral','Facebook','Vow & Gather'][i],contactMethod:'Email',phoneType:'Mobile',address1:'',address2:'',city:'',county:'Greater Manchester',postcode:'',smsOptIn:false,comfort:'',journey:i===3?'Dress chosen':'Exploring',selectedDressId:i===3?'florrie':'',followUpDate:i===0?today:''})});
 dresses.forEach((d,i)=>Object.assign(d,{sampleSize:['12','14','16','12','10','18'][i],colour:'Ivory',location:'Rail '+String.fromCharCode(65+i%3),stockKind:i>3?'Off the peg':'Made to order',unavailableFrom:'',unavailableUntil:''}));
 const messages=appointments.slice(0,3).map(a=>({id:uid(),appointmentId:a.id,brideId:a.brideId,kind:a.status==='pending'?'request':'confirmation',created:new Date().toISOString(),scheduledAt:a.date+'T'+a.time,status:'Preview ready'}));
 return {version:1,settings,brides,dresses,appointments,messages,orders:{b4:{stage:'Awaiting arrival',dressId:'florrie',total:1399,paid:500,expected:today,fitting:addDays(today,14),collection:addDays(today,40)}},waitlist:[{id:'w1',name:'Ruby Carter',email:'ruby@example.com',phone:'07700 900107',weddingDate:addDays(today,210),typeId:'bridal',from:today,to:addDays(today,21),guests:2,status:'Waiting'},{id:'w2',name:'Freya Taylor',email:'freya@example.com',phone:'07700 900108',weddingDate:addDays(today,250),typeId:'bridal',from:today,to:addDays(today,30),guests:1,status:'Waiting'}],activity:[{id:uid(),text:'Your sample boutique is ready to explore.',time:new Date().toISOString()}]};
}
