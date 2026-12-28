import smtplib,ssl,threading,time
from email.message import EmailMessage
from email.utils import formataddr
from datetime import datetime,timedelta
from .store import *
from .booking import TZ

def invoice_pdf(row):
 import io
 from reportlab.pdfgen.canvas import Canvas
 from reportlab.lib.utils import simpleSplit
 b=io.BytesIO();pdf=Canvas(b);pdf.setTitle(row['number']);y=790
 for s,size in [('Ivory Digital',22),(f"Invoice {row['number']}",17),(f"To: {row['name']}",12),(row['recipient'],12),(f"Due: {row['due']}",12),('',12),(row['description'],12),('',12),(f"Total: GBP {row['amount']/100:.2f}",18),(f"Status: {row['status']}",12)]:
  pdf.setFont('Helvetica',size)
  for line in simpleSplit(s,'Helvetica',size,470):pdf.drawString(60,y,line);y-=size+10
 with connect() as c:payment=settings(c,'billing',{}).get('payment','')
 pdf.setFont('Helvetica',11)
 for line in simpleSplit('Payment details: '+payment,'Helvetica',11,470):pdf.drawString(60,y,line);y-=20
 pdf.save();return b.getvalue()
def deliver(row,config):
 msg=EmailMessage();sender='Ivory Digital';reply=None
 if row['category'].startswith('trial'):reply='sales@ivorydigital.uk'
 if row['shop_id'] and row['category'] not in ('billing','account','trial','trial-checkin','trial-ending','trial-verify'):
  with connect() as c:shop=c.execute('SELECT name,email FROM shops WHERE id=?',(row['shop_id'],)).fetchone()
  if shop:sender=shop['name'].replace('\r',' ').replace('\n',' ')+' via Ivory Digital';reply=shop['email']
 msg['From']=formataddr((sender,config['from_email']))
 if reply:msg['Reply-To']=reply
 msg['To']=row['recipient'];msg['Subject']=row['subject'].replace('\r',' ').replace('\n',' ');msg['Message-ID']=f"<{row['id']}@ivorydigital.uk>";msg.set_content(row['body'])
 if row['invoice_id']:
  with connect() as c:inv=c.execute('SELECT * FROM invoices WHERE id=?',(row['invoice_id'],)).fetchone()
  if inv:msg.add_attachment(invoice_pdf(inv),maintype='application',subtype='pdf',filename=inv['number']+'.pdf')
 password=cipher().decrypt(config['password'].encode()).decode() if config.get('password') else ''
 context=ssl.create_default_context()
 if config['security']=='ssl':client=smtplib.SMTP_SSL(config['host'],config['port'],timeout=20,context=context)
 else:
  client=smtplib.SMTP(config['host'],config['port'],timeout=20);client.ehlo();client.starttls(context=context);client.ehlo()
 try:
  if config.get('username'):client.login(config['username'],password)
  client.send_message(msg)
 finally:
  try:client.quit()
  except Exception:client.close()
def tick():
 with transaction() as c:
  c.execute("UPDATE outbox SET status='failed',error='Delivery uncertain after interruption. Check sent mail before retrying.',next_attempt=? WHERE status='sending' AND next_attempt<?",(now()+300,now()-600))
  # Reminder creation is transactional and idempotent.
  apps=c.execute("SELECT a.*,u.email,s.reminder_hours FROM appointments a JOIN users u ON u.id=a.bride_id JOIN shops s ON s.id=a.shop_id WHERE a.status='confirmed' AND a.reminded=0 AND s.active=1 AND u.active=1").fetchall()
  for a in apps:
   dt=datetime.fromisoformat(a['date']+'T'+a['time']).replace(tzinfo=TZ)
   remaining=dt.timestamp()-now()
   if 0<remaining<=a['reminder_hours']*3600:
    queue(c,a['email'],'Your bridal visit is coming up',f"A reminder of your confirmed visit on {a['date']} at {a['time']} (UK time). Your details: {BASE}/login",a['shop_id'],a['bride_id'],appointment=a['id'],category='reminder');c.execute('UPDATE appointments SET reminded=1 WHERE id=?',(a['id'],))
  from .payments import reminders
  reminders(c)
  from .trials import tick as trial_tick
  trial_tick(c)
  from .journey import workflow_tick
  workflow_tick(c)
  conf=settings(c,'smtp',{})
  if not conf.get('enabled'):return
  row=c.execute("SELECT * FROM outbox WHERE status='queued' AND next_attempt<=? ORDER BY created LIMIT 1",(now(),)).fetchone()
  if not row:return
  if row['category']=='dress-reminder':
   from .payments import policy
   if not policy(c,row['shop_id']).get('reminders'):
    c.execute("UPDATE outbox SET status='cancelled' WHERE id=?",(row['id'],))
    return
  # A retry or an old queue may contain a superseded password email.
  # Keep booking messages, even when they also contain an invitation.
  if row['category']=='account' and '/activate?token=' in row['body']:
   from .access_help import recipient
   token=row['body'].partition('/activate?token=')[2].split()
   account=recipient(c,token[0]) if token else None
   if not account or account['id']!=row['user_id'] or account['email']!=row['recipient']:
    c.execute("UPDATE outbox SET status='cancelled' WHERE id=?",(row['id'],))
    return
  c.execute("UPDATE outbox SET status='sending',attempts=attempts+1,next_attempt=? WHERE id=?",(now(),row['id']))
 try:
  deliver(row,conf)
  with transaction() as c:c.execute("UPDATE outbox SET status='sent',sent=?,error='' WHERE id=?",(now(),row['id']))
 except Exception as exc:
  # Do not store SMTP responses, credentials or recipient data in error logs.
  code='Authentication rejected' if isinstance(exc,smtplib.SMTPAuthenticationError) else 'Connection or delivery failed'
  with transaction() as c:c.execute("UPDATE outbox SET status=?,next_attempt=?,error=? WHERE id=?",('failed' if row['attempts']>=3 else 'queued',now()+min(3600,60*2**row['attempts']),code+'. Check email settings.',row['id']))
def run(stop):
 while not stop.wait(15):
  try:
   from . import boutique_billing
   tick()
   boutique_billing.refresh()
  except Exception as exc:
   import logging
   logging.getLogger("bridebook").error("Email worker could not complete a cycle (%s)",type(exc).__name__)
