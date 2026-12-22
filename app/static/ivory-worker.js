const root = new URL(self.registration.scope).pathname.replace(/\/$/,'');
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
// Never cache records, queue writes or replay a booking after an outage.
self.addEventListener('fetch',event=>{
  const req=event.request, url=new URL(req.url);
  if (req.mode!=='navigate' || url.origin!==location.origin ||
      (url.pathname!==root && !url.pathname.startsWith(root+'/'))) return;
  event.respondWith(fetch(req).catch(()=>new Response(
    '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Ivory Bridal</title>'+
    '<body style="margin:12vh 8vw;background:#faf7f5;color:#563b50;font:18px/1.6 system-ui"><main style="max-width:460px;margin:auto">IVORY BRIDAL'+
    '<h1 style="font:40px Georgia">Connection lost</h1><p>Reconnect and check your diary before repeating a change. Nothing is queued on this device.</p>'+
    '<a style="color:inherit" href="'+root+'">Return to your boutique</a></main></body></html>',
    {headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})));
});
self.addEventListener('push',event=>{
  let data={};
  try { data=event.data.json(); } catch {}
  const id=/^[a-f0-9]{32}$/.test(data.id) ? data.id : '';
  const tasks=[self.registration.showNotification('Ivory Bridal',{
    body:data.test?'Your test notification has arrived.':'You have a new boutique update. Tap to view.',
    icon:'/static/ivory-192.png',tag:id || 'ivory',data:{id}
  })];
  if (self.navigator.setAppBadge && self.Notification?.permission==='granted' && Number.isInteger(data.count))
    tasks.push(self.navigator.setAppBadge(data.count).catch(()=>{}));
  event.waitUntil(Promise.all(tasks));
});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const id=event.notification.data?.id;
  const path=root+'/notifications'+(/^[a-f0-9]{32}$/.test(id)?'/'+id:'');
  event.waitUntil(self.clients.openWindow(new URL(path,location.origin).href));
});
