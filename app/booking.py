import json,re
from datetime import datetime,date,timedelta,timezone
from zoneinfo import ZoneInfo
from .store import *
TZ=ZoneInfo('Europe/London')
DEFAULT_HOURS=[{'open':i!=0,'from':'09:00','to':'17:00'} for i in range(7)]
COLOURS=('rose','gold','sage','lilac','plum')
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
def clock(n):return f'{n//60:02}:{n%60:02}'
def local_visit(day,time_):
 dt=datetime.combine(date.fromisoformat(day),datetime.strptime(time_,'%H:%M').time(),TZ)
 if dt.astimezone(timezone.utc).astimezone(TZ).replace(tzinfo=None)!=dt.replace(tzinfo=None):raise ValueError('Choose another time; the clocks change at that time.')
 return dt
def guest_limit(t,day):return t['guests']+(t['sunday_extra'] if date.fromisoformat(day).weekday()==6 else 0)
def exclusive_visit(shop,t,day):return bool(t['exclusive'] or date.fromisoformat(day).weekday() in json.loads(shop['exclusive_days']))
def available(c,shop,type_id,day,time_,staff_id='any',exclude='',duration=None):
 from .trials import blocked
 if blocked(c,shop['id']):return []
 t=c.execute('SELECT * FROM types WHERE id=? AND shop_id=?',(type_id,shop['id'])).fetchone()
 length=duration if duration is not None else t['duration'] if t else 0
 if not t or not shop['active'] or not t['active'] and not exclude:return []
 try:d=date.fromisoformat(day);start=minute(time_);dt=local_visit(day,time_)
 except ValueError:return []
 if d<today() or d>today()+timedelta(days=365) or dt<=datetime.now(TZ):return []
 hours=json.loads(shop['hours'])[d.weekday()]
 if d.weekday() not in json.loads(t['days']) or not hours['open'] or start<minute(hours['from']) or start+length>minute(hours['to']) or start%15:return []
 if c.execute('SELECT 1 FROM closures WHERE shop_id=? AND date=?',(shop['id'],day)).fetchone():return []
 staff=c.execute("SELECT id FROM users WHERE shop_id=? AND active=1 AND role IN ('owner','staff')",(shop['id'],)).fetchall()
 apps=c.execute("SELECT * FROM appointments WHERE shop_id=? AND date=? AND status IN ('requested','confirmed') AND id!=?",(shop['id'],day,exclude)).fetchall()
 overlap=[a for a in apps if start<minute(a['time'])+a['duration']+shop['buffer'] and start+length+shop['buffer']>minute(a['time'])]
 if overlap and (exclusive_visit(shop,t,day) or any(a['exclusive'] for a in overlap)):return []
 from .working import staff_intervals,fits
 staff=[s for s in staff if fits(staff_intervals(c,shop,s['id'],day),start,length)]
 return [(s['id'],room) for s in staff if staff_id=='any' or s['id']==staff_id for room in range(1,shop['rooms']+1) if not any(a['staff_id']==s['id'] or a['room']==room for a in overlap)]
def slots(c,shop,type_id,day,staff_id='any',exclude=''):return [clock(h) for h in range(0,24*60,15) if available(c,shop,type_id,day,clock(h),staff_id,exclude)]
def booking_values(c,shop,d,exclude='',bride_id=None):
 t=c.execute('SELECT * FROM types WHERE id=? AND shop_id=?',(d.get('type_id'),shop['id'])).fetchone()
 choices=available(c,shop,d.get('type_id',''),d.get('date',''),d.get('time',''),d.get('staff_id') or 'any',exclude)
 if d.get('room') not in (None,'','any'):
  try:room=int(d['room'])
  except ValueError:raise ValueError('Choose a valid fitting room.')
  choices=[x for x in choices if x[1]==room]
 if not t or not choices:raise ValueError('That time, stylist or fitting area is no longer available. Please choose another slot.')
 try:g=int(d.get('guests',0))
 except ValueError:raise ValueError('Choose a valid number of guests.')
 if not 0<=g<=guest_limit(t,d['date']):raise ValueError(f"This visit allows up to {guest_limit(t,d['date'])} guests.")
 if bride_id:
  existing=c.execute("SELECT * FROM appointments WHERE bride_id=? AND date=? AND status IN ('requested','confirmed') AND id!=?",(bride_id,d['date'],exclude)).fetchall()
  if any(minute(d['time'])<minute(a['time'])+a['duration'] and minute(d['time'])+t['duration']>minute(a['time']) for a in existing):raise ValueError('There is already a visit for this bride around that time. Open the existing appointment to move it.')
 sid,room=choices[0];return t,sid,room,g

def visit_updates(c,visit_id):
 row=c.execute('SELECT details FROM visit_updates WHERE appointment_id=?',(visit_id,)).fetchone()
 return json.loads(row[0]) if row else {}

def keep_visit_updates(c,bride,visit_id,d):
 # Never mutate an existing profile on the strength of a public email address.
 from .profiles import profile
 saved={**dict(bride),**profile(c,bride['id'])}
 fields={'name':('Name',200),'phone':('Phone',50),'wedding':('Wedding date',10),
         'budget':('Budget',200),'size':('Size',100),'style':('Style',1000),
         'comfort':('Comfort or access',1000),'contact_method':('Contact preference',20),
         'source':('Referral',100)}
 changes={}
 for key,(label,limit) in fields.items():
  value=text(d.get(key),limit)
  if value and value!=str(saved.get(key) or '').strip():
   changes[label]=value
 if changes:
  c.execute('INSERT INTO visit_updates VALUES(?,?)',(visit_id,json.dumps(changes)))

def record_attendance(c,row,action):
 if local_visit(row['date'],row['time'])>datetime.now(TZ):
  raise ValueError('Record attendance only once the appointment has started.')
 c.execute('INSERT OR REPLACE INTO attendance_history VALUES(?,?)',(row['id'],row['status']))

def correct_attendance(c,shop,row,notify):
 from .payments import check_visit
 old=c.execute('SELECT previous FROM attendance_history WHERE appointment_id=?',(row['id'],)).fetchone()
 if not old or row['status'] not in ('attended','no-show'):
  raise ValueError('There is no attendance change to reverse for this visit.')
 # Attendance is historical. Check clashes even for dates that can no longer be booked.
 start=minute(row['time'])
 for other in c.execute("SELECT * FROM appointments WHERE shop_id=? AND date=? AND id<>? AND status IN ('requested','confirmed','attended')",(shop['id'],row['date'],row['id'])):
  same=(row['exclusive'] or other['exclusive'] or row['room']==other['room'] or
        row['staff_id']==other['staff_id'] or row['bride_id']==other['bride_id'])
  if same and start<minute(other['time'])+other['duration']+shop['buffer'] and minute(other['time'])<start+row['duration']+shop['buffer']:
   raise ValueError('Another appointment now overlaps. Review the diary before correcting attendance.')
 check_visit(c,row['id'],old['previous'],row['type_id'])
 c.execute('UPDATE appointments SET status=?,updated=?,revision=revision+1 WHERE id=?',(old['previous'],now(),row['id']))
 c.execute('DELETE FROM attendance_history WHERE appointment_id=?',(row['id'],))
 if notify:
  bride=c.execute('SELECT email FROM users WHERE id=?',(row['bride_id'],)).fetchone()
  queue(c,bride['email'],'Appointment record corrected',
        f"Your visit on {row['date']} at {row['time']} UK time is marked as {old['previous']}. Please contact {shop['email']} with any questions.",
        shop['id'],row['bride_id'],appointment=row['id'])

def create_booking(c,shop,d,bride=None,actor=None):
 from .trials import writable
 writable(c,shop['id'])
 from .profiles import save_profile,checked_dresses
 t,sid,room,g=booking_values(c,shop,d)
 if actor is None and not t['public']:raise ValueError('Please contact the boutique to request this visit type.')
 new_bride=False
 if bride is None:
  name=text(d.get('name'));address=email(d.get('email',''));phone=text(d.get('phone'),50)
  if not name or len(phone)<5:raise ValueError('Add your name and a contact phone number.')
  bride=c.execute('SELECT * FROM users WHERE email=? AND shop_id=?',(address,shop['id'])).fetchone()
  if bride and (bride['role']!='bride' or not bride['active']):raise ValueError('Please contact the boutique to arrange this visit.')
  if not bride:
   wedding=text(d.get('wedding'),10)
   if wedding:
    try:
     if date.fromisoformat(wedding)<date.fromisoformat(d['date']):raise ValueError()
    except ValueError:raise ValueError('Your wedding date must be on or after the visit.')
   ident=uid();c.execute("INSERT INTO users(id,email,name,role,shop_id,phone,wedding,created) VALUES(?,?,?,'bride',?,?,?,?)",(ident,address,name,shop['id'],phone,wedding,now()));bride=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone();new_bride=True
 t,sid,room,g=booking_values(c,shop,d,bride_id=bride['id'])
 from .payments import prepare,add_fee
 rules,amount=prepare(c,shop,t,d) if actor is None else ({},0)
 ident=uid();status=('confirmed' if d.get('status')=='confirmed' else 'requested') if actor else ('confirmed' if shop['auto_confirm'] else 'requested')
 if amount:status='requested'
 c.execute('INSERT INTO appointments(id,shop_id,bride_id,staff_id,type_id,date,time,duration,room,guests,status,notes,created,exclusive,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(ident,shop['id'],bride['id'],sid,t['id'],d['date'],d['time'],t['duration'],room,g,status,text(d.get('notes'),2000),now(),int(exclusive_visit(shop,t,d['date'])),now()))
 dresses=checked_dresses(c,shop['id'],d.get('dress_ids',[]));c.executemany('INSERT INTO visit_favourites VALUES(?,?)',[(ident,x) for x in dresses])
 from .alerts import emit
 if actor is None:emit(c,shop['id'],'lead','visit',ident,sid)
 emit(c,shop['id'],'visit','visit',ident,sid)
 if dresses:emit(c,shop['id'],'shortlist','visit',ident,sid)
 # Unverified requests never overwrite an existing customer's profile or global favourites.
 if not new_bride and actor is None and 'email' in d:
  keep_visit_updates(c,bride,ident,d)
 if new_bride:
  save_profile(c,bride['id'],shop['id'],{k:d[k] for k in ('budget','size','style','source','contact_method','phone_type','address1','address2','city','county','postcode','comfort','sms_opt_in') if k in d});c.executemany('INSERT OR IGNORE INTO favourites VALUES(?,?)',[(bride['id'],x) for x in dresses])
 if actor and d.get('wait_id'):
  wait=c.execute('SELECT * FROM waitlist WHERE id=? AND shop_id=? AND user_id=?',(d['wait_id'],shop['id'],bride['id'])).fetchone()
  if not wait:raise ValueError('Choose a waitlist entry for this bride and boutique.')
  c.execute("UPDATE waitlist SET status='booked' WHERE id=?",(wait['id'],))
 link=invite(c,bride) if not bride['password'] else BASE+'/login'
 wording='Your visit is confirmed.' if status=='confirmed' else "Your request is reserved while the boutique reviews it. It is not confirmed yet."
 if amount:
  wording+=' '+add_fee(c,shop,ident,rules,amount)
 queue(c,bride['email'],f"Bridal appointment {'confirmed' if status=='confirmed' else 'request received'} · {shop['name']}",f"Thank you. {t['name']} on {d['date']} at {d['time']} (UK time). {wording}\n\nYour private booking area: {link}\n\nContact {shop['email']} if you need help.",shop['id'],bride['id'],appointment=ident)
 queue(c,shop['email'],'New bridal appointment '+status,f"A visit has been {status} in your diary for {d['date']} at {d['time']}. Open {BASE}/shop/{shop['slug']} to review it.",shop['id'],appointment=ident)
 audit(c,actor or bride,'Created appointment '+ident,shop['id']);return ident

def edit_booking(c,shop,row,d,actor):
 from .profiles import checked_dresses
 if row['status'] not in ('requested','confirmed'):raise ValueError('Only an active visit can be changed. Create another visit instead.')
 values={**dict(row),**d};t,sid,room,g=booking_values(c,shop,values,row['id'],row['bride_id'])
 status=d.get('status',row['status'])
 if status not in ('requested','confirmed'):raise ValueError('Choose requested or confirmed for this visit.')
 from .payments import check_visit
 check_visit(c,row['id'],status,t['id'])
 c.execute('UPDATE appointments SET date=?,time=?,type_id=?,duration=?,staff_id=?,room=?,guests=?,notes=?,exclusive=?,status=?,updated=?,revision=revision+1,reminded=0,attendance_confirmed=0 WHERE id=?',(values['date'],values['time'],t['id'],t['duration'],sid,room,g,text(values.get('notes'),2000),int(exclusive_visit(shop,t,values['date'])),status,now(),row['id']))
 if 'favourites_present' in d:
  ids=checked_dresses(c,shop['id'],d.get('dress_ids',[]))
  if set(ids)!={f[0] for f in c.execute('SELECT dress_id FROM visit_favourites WHERE appointment_id=?',(row['id'],))}:
   from .alerts import emit
   emit(c,shop['id'],'shortlist','visit',row['id'],sid)
  c.execute('DELETE FROM visit_favourites WHERE appointment_id=?',(row['id'],));c.executemany('INSERT INTO visit_favourites VALUES(?,?)',[(row['id'],x) for x in ids])
 c.execute("UPDATE outbox SET status='cancelled' WHERE appointment_id=? AND status='queued'",(row['id'],))
 bride=c.execute('SELECT * FROM users WHERE id=?',(row['bride_id'],)).fetchone()
 queue(c,bride['email'],'Your bridal appointment has been updated',f"Your {t['name']} is now on {values['date']} at {values['time']} (UK time), with status {status}.\n\nYour boutique: {shop['name']} · {shop['email']}\nYour private area: {BASE}/login",shop['id'],bride['id'],appointment=row['id'])
 audit(c,actor,'Updated appointment '+row['id'],shop['id'])
