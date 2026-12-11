import fs from'node:fs';import path from'node:path';import{build}from'esbuild';
const root=process.cwd(),assetMap=JSON.parse(fs.readFileSync('asset-map.json','utf8'));
const replace=text=>text.replace(/@@([a-z]+)@@/g,(token,key)=>assetMap[key]||token);
fs.mkdirSync('dist',{recursive:true});
await build({entryPoints:['app.jsx'],bundle:true,minify:true,format:'iife',target:['es2020'],outfile:'dist/app.js',define:{'process.env.NODE_ENV':'"production"'},plugins:[{name:'embedded-assets',setup(b){b.onLoad({filter:/\/(app\.jsx|domain\.js)$/},args=>({contents:replace(fs.readFileSync(args.path,'utf8')),loader:args.path.endsWith('.jsx')?'jsx':'js'}))}}]});
const fonts=fs.readFileSync('fonts-inline.css','utf8'),css=fs.readFileSync('dist/app.css','utf8'),js=fs.readFileSync('dist/app.js','utf8').replaceAll('</script','<\\/script');
const html=`<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Ivory Bridal · Boutique appointments studio</title><meta name="robots" content="noindex,nofollow"><meta name="description" content="An interactive, offline bridal boutique appointments demonstration by Ivory Digital. Sample information only."><style>${fonts}\n${css}</style></head><body><div id="root"></div><noscript>This interactive appointments demo needs JavaScript enabled.</noscript><script>${js}</script></body></html>`;
fs.writeFileSync('dist/index.html',html);fs.writeFileSync('../index.html',html);console.log(`Single-file demo built: ${(Buffer.byteLength(html)/1024/1024).toFixed(2)} MB`);
