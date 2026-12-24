"""Complete scoped CSV exports with stable headers, including empty datasets."""
import csv,io,json
from datetime import datetime, timezone
from .profiles import PROFILE_FIELDS,profile,PREP

def csv_text(headers,rows):
 def safe(v):
  value='' if v is None else str(v)
  return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value
 output=io.StringIO();writer=csv.writer(output);writer.writerow(headers)
 for row in rows:writer.writerow([safe(row.get(h,'')) for h in headers])
 return output.getvalue()


def bride_rows(c,shop_id=None,all_accounts=False):
 fields=['id','shop_id','shop_name','name','email','phone','wedding','role','active','created','private_notes']
 if all_accounts:fields+=['job_title','working_hours']
 fields+=PROFILE_FIELDS+['favourite_dress_ids','favourite_dresses','fitting_history_utc']
 where="" if all_accounts else " WHERE u.role='bride'"
 if shop_id:where+=(" AND " if where else ' WHERE ')+'u.shop_id=?'
 users=c.execute('SELECT u.*,s.name AS shop_name FROM users u LEFT JOIN shops s ON s.id=u.shop_id'+where+' ORDER BY u.name',(shop_id,) if shop_id else ()).fetchall();rows=[]
 for u in users:
  data={**dict(u),'private_notes':u['notes']}
  if u['role']=='bride':
   data.update(profile(c,u['id']))
   history=c.execute('SELECT created,summary FROM fitting_records WHERE bride_id=? AND shop_id=? ORDER BY created DESC,rowid DESC',(u['id'],u['shop_id']))
   data['fitting_history_utc']='\n'.join(datetime.fromtimestamp(ts,timezone.utc).isoformat()+' '+entry for ts,entry in history)
  if all_accounts:
   schedule=c.execute('SELECT hours FROM staff_schedules WHERE user_id=?',(u['id'],)).fetchone();data['working_hours']=schedule['hours'] if schedule else 'Boutique opening hours' if u['role'] in ('staff','owner') else ''
  favs=c.execute('SELECT d.id,d.name FROM favourites f JOIN dresses d ON d.id=f.dress_id WHERE f.user_id=? ORDER BY d.name',(u['id'],)).fetchall()
  data['favourite_dress_ids']='; '.join(d['id'] for d in favs);data['favourite_dresses']='; '.join(d['name'] for d in favs);rows.append(data)
 return fields,rows


def visit_rows(c,shop_id=None):
 fields=['id','shop_id','shop_name','bride_id','bride_name','email','phone','wedding','type_id','visit_type','date','time','duration','staff_id','stylist','room','guests','status','exclusive','notes','staff_notes','created','updated','revision',*PREP,'favourite_dress_ids','favourite_dresses']
 rows=[dict(r) for r in c.execute('SELECT a.*,s.name AS shop_name,b.name AS bride_name,b.email,b.phone,b.wedding,t.name AS visit_type,u.name AS stylist FROM appointments a JOIN shops s ON s.id=a.shop_id JOIN users b ON b.id=a.bride_id JOIN types t ON t.id=a.type_id JOIN users u ON u.id=a.staff_id'+(' WHERE a.shop_id=?' if shop_id else '')+' ORDER BY a.date,a.time',(shop_id,) if shop_id else ())]
 for row in rows:
  row.update(json.loads(row['prep']))
  dresses=c.execute('SELECT d.id,d.name FROM dresses d JOIN visit_favourites f ON f.dress_id=d.id WHERE f.appointment_id=? ORDER BY d.name',(row['id'],)).fetchall();row['favourite_dress_ids']='; '.join(d['id'] for d in dresses);row['favourite_dresses']='; '.join(d['name'] for d in dresses)
 return fields,rows


def wait_rows(c,shop_id=None):
 fields=['id','shop_id','shop_name','user_id','name','email','phone','wedding','type_id','visit_type','from_date','to_date','guests','preferred','notes','status','created']
 rows=[dict(r) for r in c.execute('SELECT w.*,s.name AS shop_name,u.name,u.email,u.phone,u.wedding,t.name AS visit_type FROM waitlist w JOIN shops s ON s.id=w.shop_id JOIN users u ON u.id=w.user_id LEFT JOIN types t ON t.id=w.type_id'+(' WHERE w.shop_id=?' if shop_id else '')+' ORDER BY w.created',(shop_id,) if shop_id else ())]
 return fields,rows
