// Run inside the existing leadwebsites container; read HTML from stdin.
import fs from 'node:fs/promises';
import path from 'node:path';
import {createHash,randomUUID} from 'node:crypto';
const chunks=[];let size=0;
for await(const b of process.stdin){size+=b.length;if(size>50*1024*1024)throw Error('Demo exceeds the file limit.');chunks.push(b);}
const text=Buffer.concat(chunks).toString('utf8');
if(!text.startsWith('<!doctype html>')||!text.includes('https://bridebook.ivorydigital.uk/signup')||!text.includes('mailto:sales@ivorydigital.uk')||!text.endsWith('</html>')||size<100000)throw Error('The supplied demo did not pass validation. Existing page was not changed.');
// Apply the workspace theme at publish time without modifying the bundled demo logic.
const theme = `<style id="boutique-studio-theme">
.app .sidebar{background:linear-gradient(165deg,var(--plum),#362332);color:#fff}
.sidebar :is(.studio-brand,.studio-brand small,.sidebar-label,.nav-item,.sidebar-note,.sidebar-note strong,.sidebar-bottom,.sidebar-bottom small){color:#fff8fc}
.sidebar .studio-brand img{background:#fff8fc;border-radius:12px}
.sidebar .nav-item:is(.selected,:hover){background:#ffffff20;color:white;box-shadow:inset 3px 0 #e5c398}
.sidebar .nav-item b{color:var(--plum)}
.app .main :is(.panel,.stat){border-radius:16px;box-shadow:0 4px 18px #30152208}
.app .stats .stat{background:white;border-top:3px solid var(--plum)}
.app .stats .stat:nth-child(2){border-top-color:#a88040}
.app .stats .stat:last-child{border-top-color:#638476}
.app .overview-right .next-bride{order:-1;background:linear-gradient(125deg,var(--gold-soft),white)}
.app .btn{border-radius:10px;min-height:44px}
@media(max-width:760px){.app .stats .stat{padding:12px}.app .main{padding-inline:12px}}
@media(max-width:640px){.app .topbar .breadcrumb{display:none}.app .topbar{padding-inline:8px;gap:4px}.app .topbar .top-actions{gap:5px;min-width:0}.app .topbar .btn.small{font-size:12px;padding-inline:8px;white-space:normal;line-height:1.15;text-align:center}}
</style>`;
const html = Buffer.from(text.includes('id="boutique-studio-theme"') ? text : text.replace('</head>',theme+'</head>'));
const data=await fs.realpath(path.resolve(process.env.DATA_DIR||'./data'));
const folder=await fs.realpath(path.join(data,'appointmentdemo'));
if(folder!==path.join(data,'appointmentdemo'))throw Error('Unexpected demo folder. No change made.');
const target=path.join(folder,'index.html');
if(await fs.realpath(target)!==target)throw Error('Unexpected homepage location. No change made.');
const config=path.resolve(process.env.CONFIG_DIR||'./config');
if(config===data||config.startsWith(data+path.sep))throw Error('Backups must stay outside the public dataset.');
const old=await fs.readFile(target),hash=b=>createHash('sha256').update(b).digest('hex');
if(hash(old)===hash(html)){console.log('Appointments demo is already up to date.');process.exit(0);}
const backup=path.join(config,'demo-revisions','appointmentdemo',new Date().toISOString().replace(/[:.]/g,'-'));
await fs.mkdir(backup,{recursive:true,mode:0o700});
await fs.writeFile(path.join(backup,'index.html'),old,{flag:'wx',mode:0o600});
if(hash(await fs.readFile(path.join(backup,'index.html')))!==hash(old))throw Error('Backup verification failed. Existing page was not changed.');
const tmp=path.join(folder,'.index-'+randomUUID()+'.tmp');
try{await fs.writeFile(tmp,html,{flag:'wx'});await fs.rename(tmp,target);}finally{await fs.rm(tmp,{force:true});}
if(hash(await fs.readFile(target))!==hash(html))throw Error('Updated bytes could not be verified. Backup is retained.');
console.log('Updated https://websites.ivorydigital.uk/appointmentdemo/');
console.log('Original retained privately at '+backup);
console.log('Existing demo entry, counters, link and all Serena demos preserved.');
