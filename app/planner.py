from datetime import date,timedelta
import json
from .booking import minute,clock,today
STATUS={'requested':'Requested','confirmed':'Confirmed','attended':'Visited','cancelled':'Cancelled','no-show':'Did not attend'}
def place_events(rows,start,scale=1.4):
 """Place connected overlapping visits into stable, non-overwriting lanes."""
 events=[{**a,'start':minute(a['time']),'end':minute(a['time'])+a['duration']} for a in rows]
 events.sort(key=lambda a:(a['start'],a['end'],a['id']))
 groups=[];group=[];end=-1
 for event in events:
  if group and event['start']>=end:groups.append(group);group=[];end=-1
  group.append(event);end=max(end,event['end'])
 if group:groups.append(group)
 out=[]
 for group in groups:
  lane_ends=[]
  for a in group:
   lane=next((i for i,t in enumerate(lane_ends) if t<=a['start']),len(lane_ends))
   if lane==len(lane_ends):lane_ends.append(a['end'])
   else:lane_ends[lane]=a['end']
   a['lane']=lane
  count=len(lane_ends)
  for a in group:
   a.update(top=round((a['start']-start)*scale,2),height=max(20,round(a['duration']*scale-3,2)),left=round(a['lane']*100/count,3),width=round(100/count,3),lanes=count);out.append(a)
 return out

def planning(shop,appointments,team,selected,view='week',staff='all',status='all',room='all',kind='all',q='',all_dates=False):
 day=date.fromisoformat(selected);monday=day-timedelta(days=day.weekday());days=[monday+timedelta(days=i) for i in range(7)]
 filtered=[a for a in appointments if (staff=='all' or a['staff_id']==staff) and (status=='all' or a['status']==status) and (kind=='all' or a['type_id']==kind) and (room=='all' or a['exclusive'] or str(a['room'])==room)]
 if q:filtered=[a for a in filtered if q.casefold() in (' '.join(str(a.get(k,'')) for k in ['bride_name','email','phone','date','time','type_name','stylist'])).casefold()];view='agenda'
 visible=filtered if q or all_dates else [a for a in filtered if a['date']==selected] if view in ('day','agenda') else [a for a in filtered if monday.isoformat()<=a['date']<=days[-1].isoformat()]
 hours=json.loads(shop['hours'])
 # Fit a normal working day on screen. Keep early/late bookings and days off visible.
 period = days if view=='week' else [day]
 shifts = [hours[d.weekday()] for d in period if hours[d.weekday()]['open']]
 start=min([minute(h['from']) for h in shifts]+[minute(a['time']) for a in visible],default=9*60)
 end=max([minute(h['to']) for h in shifts]+[minute(a['time'])+a['duration'] for a in visible],default=17*60)
 start=start//30*30
 end=min(24*60,((end+29)//30)*30)
 scale = 1.8 if any(a['duration']<30 for a in visible) else 64/60
 closed_dates={c['date'] for c in shop.get('closures',[])};columns=[]
 if view=='day':
  members=[s for s in team if (staff=='all' or s['id']==staff) and (s['active'] or any(a['staff_id']==s['id'] for a in visible))]
  for s in members:
   h=hours[day.weekday()]
   from .working import work_intervals
   intervals=work_intervals(shop,None if s.get('inherits_hours',True) else s.get('working'),s.get('time_off',[]),selected) if s['active'] else []
   blocks=[];cursor=minute(h['from'])
   for lo,hi in intervals:
    if cursor<lo:blocks.append({'start':cursor,'end':lo})
    cursor=max(cursor,hi)
   if cursor<minute(h['to']):blocks.append({'start':cursor,'end':minute(h['to'])})
   for block in blocks:block.update(top=max(0,(block['start']-start)*scale),height=(block['end']-block['start'])*scale)
   columns.append({'key':s['id'],'date':selected,'title':s['name'],'subtitle':s.get('job_title') or 'Stylist','blocks':blocks,'closed':not h['open'] or selected in closed_dates or not intervals,'closed_label':'Not working' if h['open'] and selected not in closed_dates else 'Boutique closed','from':h['from'],'to':h['to'],'events':place_events([a for a in visible if a['staff_id']==s['id']],start,scale)})
 else:
  for d in days:
   h=hours[d.weekday()];columns.append({'key':d.isoformat(),'date':d.isoformat(),'title':d.strftime('%a'),'subtitle':str(d.day),'closed':not h['open'] or d.isoformat() in closed_dates,'from':h['from'],'to':h['to'],'events':place_events([a for a in visible if a['date']==d.isoformat()],start,scale)})
 for col in columns:
  col['unavailable']={n for n in range(start,end,30) if any(b['start']<=n<b['end'] for b in col.get('blocks',[]))}
  lanes=max((event['lanes'] for event in col['events']),default=1)
  col['min_width']=max(186 if view=='day' else 132,lanes*134)
  col['before']=max(0,(minute(col['from'])-start)*scale);col['after']=max(0,(end-minute(col['to']))*scale)
 step=7 if view=='week' else 1
 return {'scale':scale,'view':view,'columns':columns,'rows':visible,'days':days,'monday':monday,'end_day':days[-1],'start':start,'end':end,'height':(end-start)*scale,'ticks':[{'label':clock(n),'top':(n-start)*scale,'minute':n} for n in range(start,end,30)],'previous':(day-timedelta(days=step)).isoformat(),'next':(day+timedelta(days=step)).isoformat(),'week_label':'All dates' if all_dates or q else day.strftime('%A %-d %B %Y') if view!='week' else monday.strftime('%-d %b')+' – '+days[-1].strftime('%-d %b %Y')}
