import json,re
from datetime import datetime,date,timedelta
from zoneinfo import ZoneInfo
from .store import *
TZ=ZoneInfo('Europe/London')
DEFAULT_HOURS=[{'open':i!=0,'from':'09:00','to':'17:00'} for i in range(7)]
def today():return datetime.now(TZ).date()
def email(value):
 v=value.strip().lower()
 if len(v)>254 or not re.fullmatch(r'[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]+',v):raise ValueError('Enter a valid email address.')
 return v
def text(value,n=200):return str(value or '').strip()[:n]
def minute(s):
 if not re.fullmatch(r'\d{2}:\d{2}',s):raise ValueError('Choose a valid appointment time.')
 h,m=map(int,s.split(':'))
 if h>23 or m>59:raise ValueError('Choose a valid appointment time.')
 return h*60+m
def available(c,shop,type_id,day,time_,staff_id='any',exclude=''):
 t=c.execute('SELECT * FROM types WHERE id=? AND shop_id=? AND active=1',(type_id,shop['id'])).fetchone()
 if not t or not shop['active']:return []
 try:d=date.fromisoformat(day);start=minute(time_)
 except ValueError:return []
 if d<today() or d>today()+timedelta(days=180):return []
 if datetime.combine(d,datetime.strptime(time_,'%H:%M').time(),TZ)<=datetime.now(TZ):return []
 hours=json.loads(shop['hours'])[d.weekday()]
 if not hours['open'] or start<minute(hours['from']) or start+t['duration']>minute(hours['to']) or start%15:return []
 if c.execute('SELECT 1 FROM closures WHERE shop_id=? AND date=?',(shop['id'],day)).fetchone():return []
 staff=c.execute("SELECT id FROM users WHERE shop_id=? AND active=1 AND role IN ('owner','staff')",(shop['id'],)).fetchall()
 apps=c.execute("SELECT * FROM appointments WHERE shop_id=? AND date=? AND status IN ('requested','confirmed') AND id!=?",(shop['id'],day,exclude)).fetchall()
 overlap=[a for a in apps if start<minute(a['time'])+a['duration']+shop['buffer'] and start+t['duration']+shop['buffer']>minute(a['time'])]
 return [(s['id'],room) for s in staff if staff_id=='any' or s['id']==staff_id for room in range(1,shop['rooms']+1) if not any(a['staff_id']==s['id'] or a['room']==room for a in overlap)]
def slots(c,shop,type_id,day):return [f'{h//60:02}:{h%60:02}' for h in range(0,24*60,15) if available(c,shop,type_id,day,f'{h//60:02}:{h%60:02}')]
def create_booking(c,shop,d,bride=None):
 choices=available(c,shop,d.get('type_id',''),d.get('date',''),d.get('time',''),d.get('staff_id','any'))
 if not choices:raise ValueError('That time is no longer available. Please choose another time.')
 t=c.execute('SELECT * FROM types WHERE id=?',(d['type_id'],)).fetchone()
 try:g=int(d.get('guests',0))
 except ValueError:raise ValueError('Choose a valid number of guests.')
 if not 0<=g<=t['guests']:raise ValueError(f"This visit allows up to {t['guests']} guests.")
 if bride is None:
  name=text(d.get('name'));address=email(d.get('email',''));phone=text(d.get('phone'),50)
  if not name or len(phone)<5:raise ValueError('Add your name and a contact phone number.')
  bride=c.execute("SELECT * FROM users WHERE email=? AND shop_id=?",(address,shop['id'])).fetchone()
  if bride and (bride['role']!='bride' or not bride['active']):raise ValueError('Please contact the boutique to arrange this visit.')
  if not bride:
   wedding=text(d.get('wedding'),10)
   if wedding:
    try:
     if date.fromisoformat(wedding)<date.fromisoformat(d['date']):raise ValueError()
    except ValueError:raise ValueError('Your wedding date must be on or after the visit.')
   ident=uid();c.execute("INSERT INTO users(id,email,name,role,shop_id,phone,wedding,created) VALUES(?,?,?,'bride',?,?,?,?)",(ident,address,name,shop['id'],phone,wedding,now()));bride=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone()
  # Never overwrite an existing customer's personal details from a public form.
 existing=c.execute("SELECT * FROM appointments WHERE bride_id=? AND date=? AND status IN ('requested','confirmed')",(bride['id'],d['date'])).fetchall()
 if any(minute(d['time'])<minute(a['time'])+a['duration'] and minute(d['time'])+t['duration']>minute(a['time']) for a in existing):raise ValueError('There is already a visit for this bride around that time. Please contact the boutique if you need to change it.')
 staff_id,room=choices[0];ident=uid()
 c.execute("INSERT INTO appointments(id,shop_id,bride_id,staff_id,type_id,date,time,duration,room,guests,status,notes,created) VALUES(?,?,?,?,?,?,?,?,?,?,'requested',?,?)",(ident,shop['id'],bride['id'],staff_id,t['id'],d['date'],d['time'],t['duration'],room,g,text(d.get('notes'),2000),now()))
 link=invite(c,bride) if not bride['password'] else BASE+'/login'
 queue(c,bride['email'],f"Your appointment request · {shop['name']}",f"Thank you. Your request for {t['name']} on {d['date']} at {d['time']} (UK time) has been received by {shop['name']}. It is awaiting the shop's confirmation.\n\nYour private booking area: {link}\n\nPlease contact {shop['email']} if you need help.",shop['id'],bride['id'],appointment=ident)
 queue(c,shop['email'],'New bridal appointment request',f"A new request is waiting in your diary for {d['date']} at {d['time']}. Sign in at {BASE}/shop/{shop['slug']} to review it.",shop['id'],appointment=ident)
 audit(c,bride,'Appointment requested '+ident,shop['id']);return ident
