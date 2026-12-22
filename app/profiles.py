import json
from .store import uid,now,invite,queue,audit
from .booking import email,text
SOURCES=['Bridal show','Facebook','Google','Referral','Wedding Style Collective','Word of mouth','Instagram','Vow & Gather','Other','Prefer not to say']
JOURNEYS=['Exploring','Shortlisting','Found her dress','Fitting booked','Ready for the wedding']
PROFILE_FIELDS=['budget','size','style','source','contact_method','phone_type','address1','address2','city','county','postcode','comfort','journey','sms_opt_in','followup_date','followup_done','followup_note']
PREP={'notes_read':'Bride’s notes reviewed','gowns_ready':'Favourite gowns prepared','room_ready':'Fitting area ready','followup_ready':'Follow-up noted'}

def profile(c,user_id):
 row=c.execute('SELECT data FROM bride_profiles WHERE user_id=?',(user_id,)).fetchone()
 data=json.loads(row[0]) if row else {}
 return {**{k:'' for k in PROFILE_FIELDS},'journey':'Exploring','contact_method':'Email','phone_type':'Mobile',**data}
def save_profile(c,user_id,shop_id,d):
 old=profile(c,user_id)
 for key in PROFILE_FIELDS:
  if key in d:old[key]=bool(d[key] in ('on','true',True)) if key in ('sms_opt_in','followup_done') else text(d[key],1000 if key in ('style','comfort') else 200)
 if old.get('followup_date'):
  from datetime import date
  date.fromisoformat(old['followup_date'])
 if old['journey'] not in JOURNEYS:raise ValueError('Choose a valid bride journey stage.')
 if old['contact_method'] not in ('Email','Phone',''):raise ValueError('Choose email or phone as the contact preference.')
 if old['phone_type'] not in ('Mobile','Home','Work',''):raise ValueError('Choose a valid phone type.')
 c.execute('INSERT INTO bride_profiles VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data',(user_id,shop_id,json.dumps(old)))
 return old
def checked_dresses(c,shop_id,ids):
 if isinstance(ids,str):ids=[ids] if ids else []
 ids=list(dict.fromkeys(ids or []))
 if len(ids)>30:raise ValueError('Choose up to 30 favourite dresses.')
 for ident in ids:
  if not c.execute('SELECT 1 FROM dresses WHERE id=? AND shop_id=?',(ident,shop_id)).fetchone():raise ValueError('Choose dresses from this boutique only.')
 return ids
def replace_favourites(c,user_id,shop_id,ids):
 ids=checked_dresses(c,shop_id,ids)
 if set(ids)!={r[0] for r in c.execute('SELECT dress_id FROM favourites WHERE user_id=?',(user_id,))}:
  from .alerts import emit
  emit(c,shop_id,'shortlist','bride',user_id)
 c.execute('DELETE FROM favourites WHERE user_id=?',(user_id,))
 c.executemany('INSERT INTO favourites VALUES(?,?)',[(user_id,ident) for ident in ids])
def create_bride(c,shop,d,actor=None):
 name=text(d.get('name'));address=email(d.get('email',''));phone=text(d.get('phone'),50)
 if not name or len(phone)<5:raise ValueError('Add the bride’s name and a contact telephone number.')
 if c.execute('SELECT 1 FROM users WHERE email=? AND shop_id=?',(address,shop['id'])).fetchone():raise ValueError('An account already uses that email at this boutique. Open the existing profile.')
 wedding=text(d.get('wedding'),10)
 if wedding:
  from datetime import date
  date.fromisoformat(wedding)
 ident=uid();c.execute("INSERT INTO users(id,email,name,role,shop_id,phone,wedding,notes,created) VALUES(?,?,?,'bride',?,?,?,?,?)",(ident,address,name,shop['id'],phone,wedding,text(d.get('private_notes'),5000),now()))
 save_profile(c,ident,shop['id'],d)
 if d.get('invite')=='on':
  row=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone();queue(c,address,'Your private bridal area',f"Welcome to {shop['name']}. Set your own password using this private link:\n{invite(c,row)}",shop['id'],ident)
 audit(c,actor,'Created bride profile '+ident,shop['id']);return ident
