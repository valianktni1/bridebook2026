"""Staff availability and safe account/assignment changes within one transaction."""
import json
from datetime import datetime,date
from . import store
from .booking import TZ,today,minute,local_visit,text,available


def future_visits(c,user_id):
 rows=c.execute("SELECT * FROM appointments WHERE staff_id=? AND status IN ('requested','confirmed') AND date>=? ORDER BY date,time,id",(user_id,today().isoformat())).fetchall()
 return [r for r in rows if local_visit(r['date'],r['time'])>datetime.now(TZ)]


def account_guard(c,user,active=None,role=None):
 new_active=bool(user['active']) if active is None else bool(active)
 new_role=role or user['role']
 if user['role']=='owner' and user['active'] and (not new_active or new_role!='owner'):
  other=c.execute("SELECT 1 FROM users WHERE shop_id=? AND role='owner' AND active=1 AND id!=?",(user['shop_id'],user['id'])).fetchone()
  if not other:raise ValueError('This is the last active owner. Promote another active team member to owner before changing this account.')
 if user['role'] in ('owner','staff') and user['active'] and not new_active:
  visits=future_visits(c,user['id'])
  if visits:raise ValueError(f"Reassign this stylist’s {len(visits)} upcoming appointment(s) before disabling their account. Use Move upcoming visits below.")


def work_intervals(shop,schedule,off,day):
 """Return minute intervals available after boutique hours, shifts, breaks and time off."""
 weekday=date.fromisoformat(day).weekday();boutique=json.loads(shop['hours'])[weekday]
 if not boutique['open']:return []
 h=schedule[weekday] if schedule else boutique
 if not h['open']:return []
 start=max(minute(boutique['from']),minute(h['from']));end=min(minute(boutique['to']),minute(h['to']))
 intervals=[(start,end)] if end>start else []
 blocks=[]
 if h.get('break_from') and h.get('break_to'):blocks.append((minute(h['break_from']),minute(h['break_to'])))
 for row in off:
  if row['from_date']<=day<=row['to_date']:blocks.append((0,1440) if row['all_day'] else (minute(row['from_time']),minute(row['to_time'])))
 for lo,hi in blocks:
  parts=[]
  for a,b in intervals:
   if hi<=a or lo>=b:parts.append((a,b))
   else:
    if a<lo:parts.append((a,lo))
    if hi<b:parts.append((hi,b))
  intervals=parts
 return intervals


def staff_intervals(c,shop,user_id,day):
 row=c.execute('SELECT hours FROM staff_schedules WHERE user_id=? AND shop_id=?',(user_id,shop['id'])).fetchone()
 off=c.execute('SELECT * FROM staff_time_off WHERE user_id=? AND shop_id=? AND from_date<=? AND to_date>=?',(user_id,shop['id'],day,day)).fetchall()
 return work_intervals(shop,json.loads(row['hours']) if row else None,off,day)


def fits(intervals,start,duration):return any(lo<=start and start+duration<=hi for lo,hi in intervals)


def read_schedule(d):
 hours=[]
 for i in range(7):
  h={'open':d.get(f'work{i}')=='on','from':d.get(f'from{i}','09:00'),'to':d.get(f'to{i}','17:00'),'break_from':d.get(f'break_from{i}',''),'break_to':d.get(f'break_to{i}','')}
  lo=minute(h['from']);hi=minute(h['to'])
  if h['open'] and hi<=lo:raise ValueError('A working shift must finish after it starts.')
  if bool(h['break_from'])!=bool(h['break_to']):raise ValueError('Add both lunch/break times, or leave both blank.')
  if h['break_from']:
   a=minute(h['break_from']);b=minute(h['break_to'])
   if not lo<=a<b<=hi:raise ValueError('The lunch/break must sit within the working shift.')
  hours.append(h)
 return hours


def validate_schedule_change(c,shop,user_id,schedule,off):
 for a in future_visits(c,user_id):
  if not fits(work_intervals(shop,schedule,off,a['date']),minute(a['time']),a['duration']):
   raise ValueError(f"An existing visit on {a['date']} at {a['time']} conflicts with this change. Move or reassign it in the diary first; no availability has been changed.")


def reassign(c,shop,source_id,target_id,actor):
 if source_id==target_id:raise ValueError('Choose a different stylist.')
 source=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role IN ('owner','staff')",(source_id,shop['id'])).fetchone()
 target=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role IN ('owner','staff') AND active=1",(target_id,shop['id'])).fetchone()
 if not source or not target:raise ValueError('Choose two team members from the same boutique, with an active replacement stylist.')
 visits=future_visits(c,source_id)
 if not visits:raise ValueError('There are no upcoming visits to move for that stylist.')
 # Caller holds BEGIN IMMEDIATE. If any visit fails, every move/email rolls back.
 for a in visits:
  choices=available(c,shop,a['type_id'],a['date'],a['time'],target_id,a['id'],duration=a['duration'])
  if (target_id,a['room']) not in choices:raise ValueError(f"{target['name']} is unavailable on {a['date']} at {a['time']}. No visits have been moved. Reassign that visit individually in the diary, then try again.")
  c.execute('UPDATE appointments SET staff_id=?,updated=?,revision=revision+1 WHERE id=?',(target_id,store.now(),a['id']))
  c.execute("UPDATE outbox SET status='cancelled' WHERE appointment_id=? AND status='queued'",(a['id'],))
  bride=c.execute('SELECT * FROM users WHERE id=?',(a['bride_id'],)).fetchone();link=store.invite(c,bride) if not bride['password'] else store.BASE+'/login'
  store.queue(c,bride['email'],'Your bridal stylist has been updated',f"Your visit at {shop['name']} on {a['date']} at {a['time']} (UK time) will now be with {target['name']}. Your time, fitting area and booking status are unchanged.\n\nYour private area: {link}\nContact: {shop['email']}",shop['id'],bride['id'],appointment=a['id'])
 store.audit(c,actor,f'Reassigned {len(visits)} upcoming visits',shop['id'])
 return len(visits)
