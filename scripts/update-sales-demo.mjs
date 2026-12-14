// Run inside the existing leadwebsites container; read HTML from stdin.
import fs from 'node:fs/promises';
import path from 'node:path';
import {createHash,randomUUID} from 'node:crypto';
const chunks=[];let size=0;
for await(const b of process.stdin){size+=b.length;if(size>50*1024*1024)throw Error('Demo exceeds the file limit.');chunks.push(b);}
const text=Buffer.concat(chunks).toString('utf8');
if(!text.startsWith('<!doctype html>')||!text.includes('https://bridebook.ivorydigital.uk/signup')||!text.includes('mailto:sales@ivorydigital.uk')||!text.endsWith('</html>')||size<100000)throw Error('The supplied demo did not pass validation. Existing page was not changed.');
// The hosting service injects its scripts at the first body close, even inside JS strings.
if((text.match(/<\/body\s*>/gi)||[]).length!==1||!text.endsWith('</body></html>'))
 throw Error('The demo is incompatible with the hosting script injection. Existing page was not changed.');
// The release includes the production styles. Publish exactly the reviewed bytes.
const html = Buffer.from(text,'utf8');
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
