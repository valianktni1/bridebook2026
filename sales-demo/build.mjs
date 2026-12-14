// Build a self-contained demo from the same UI served by the production app.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {gunzipSync} from 'node:zlib';
process.chdir(fileURLToPath(new URL('.',import.meta.url)));
const read=path=>fs.readFileSync(path,'utf8').trim();
const src=name=>read('../app/static/'+name);
const data=read('pages.b64');
const screens=JSON.parse(gunzipSync(Buffer.from(data,'base64')));
const assets=JSON.parse(read('source/asset-map.json'));
const photos=Object.fromEntries(Object.entries(assets).filter(([k])=>!['hero','boutique','logo'].includes(k)));
const css=['fonts','style','onboarding','boutique-journey','advanced','visit-flow'].map(f=>src(f+'.css')).join('\n');
const icons=src('icons.svg').replace('<svg ','<svg aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden" ');
const studio=src('studio.js').replace(/  \/\/ Keep the original inputs[\s\S]+$/,'})();').replaceAll('sessionStorage','memory');
const preview=src('boutique-preview.js').replaceAll('sessionStorage','memory').replace(/  const css = document.createElement[\s\S]+?document.head.append\(css\);/,'');
const brand=src('branding.js').split('// Track unsaved')[0];
const app=src('app.js').split("document.querySelectorAll('form[data-confirm]")[0];
const client=read('tour.js').replace('/*PRODUCTION*/',[app,studio,brand,preview,src('advanced.js')].join('\n;\n'));
const bundle={css,icons,previewCSS:src('boutique-preview.css'),client,photos,data,version:'1.6.1'};
if(!screens.pages.book.includes('data-booking-flow')||!screens.pages.overview0.includes('v'+bundle.version)||Object.keys(screens.pages).length<125)throw Error('Incomplete demo render');
if(/localStorage|sessionStorage|indexedDB|document\.cookie|fetch\(['"]https?:/.test(client))throw Error('Unexpected external action or storage');
const html=read('shell.html').replace('/*BUNDLE*/',()=>JSON.stringify(bundle).replaceAll('<','\\u003c'));
// The demo host adds its own scripts at the first literal closing body tag.
if((html.match(/<\/body\s*>/gi)||[]).length!==1||!html.endsWith('</body></html>'))
 throw Error('Demo would be corrupted by the host script insertion');
fs.writeFileSync('index.html',html);
console.log('Built',Buffer.byteLength(html),'bytes from',Object.keys(screens.pages).length,'live templates and states');
