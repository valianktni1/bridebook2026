"""Owner order desk. Customer-facing data remains in the existing order record."""
from collections import Counter
from datetime import date, timedelta
from fastapi import APIRouter, HTTPException, Request
from .store import connect, transaction, uid, now, audit
from .inventory import owner, field
from .booking import today, email
from .advanced import pence

router = APIRouter()
QUERY = """SELECT o.*,u.name AS customer,u.wedding,d.name AS gown,d.designer AS brand,
 x.source,x.item_id,x.visit_id,x.supplier_id,x.style,x.designer,x.measurements,x.alterations,
 x.event_day,x.cost,x.deposit,x.po,x.supplier_ref,x.ordered,v.name AS supplier,
 v.contact,v.email,v.phone
 FROM bridal_orders o JOIN users u ON u.id=o.bride_id AND u.shop_id=o.shop_id
 LEFT JOIN dresses d ON d.id=o.dress_id AND d.shop_id=o.shop_id
 LEFT JOIN order_details x ON x.bride_id=o.bride_id AND x.shop_id=o.shop_id
 LEFT JOIN trade_suppliers v ON v.id=x.supplier_id AND v.shop_id=o.shop_id
 WHERE o.shop_id=?"""


def alerts(row):
    if row['stage']=='Cancelled':
        return []
    day=today()
    week=(day+timedelta(days=7)).isoformat()
    result=[]
    if row['paid']<row['total']:
        result.append('Balance outstanding')
    if row['stage']=='Collected':
        return result
    if row['stage'] in ('Considering','Ordered','Awaiting arrival') and row['source']!='stock':
        if row['expected'] and row['expected']<=week:
            result.append('Delivery overdue' if row['expected']<day.isoformat() else 'Due within 7 days')
        event=row['event_day'] or row['wedding']
        if event and event<=(day+timedelta(days=30)).isoformat():
            result.append('Event at risk')
    if row['fitting'] and day.isoformat()<=row['fitting']<=week:
        result.append('Upcoming fitting')
    return result


def dashboard(c,sid):
    return Counter(a for row in c.execute(QUERY,(sid,)) for a in alerts(row))


def scoped(c,table,sid,ident):
    row=c.execute(f'SELECT * FROM {table} WHERE id=? AND shop_id=?',(ident,sid)).fetchone()
    if not row:
        raise HTTPException(404,'Record not found.')
    return row


def customer(c,sid,bid,visit):
    user=scoped(c,'users',sid,bid)
    if user['role']!='bride' or (visit and scoped(c,'appointments',sid,visit)['bride_id']!=bid):
        raise HTTPException(404)
    return user


def check_version(row,data):
    if str(row['revision'] if row else 0)!=data.get('revision'):
        raise HTTPException(409,'This record changed. Reload before saving.')


def day(data,key):
    val=field(data,key)
    return date.fromisoformat(val).isoformat() if val else ''


def notes(data,key):
    val=str(data.get(key,'')).strip()
    if len(val)>2000:
        raise ValueError('Please keep each note within 2,000 characters.')
    return val


@router.get('/shop/{slug}/orders')
def orders(request:Request,slug:str):
    from . import main as core
    from .journey import ORDER_STAGES
    q=request.query_params
    bid=q.get('customer')
    with connect() as c:
        shop=owner(request,c)
        sid=shop['id']
        people=c.execute("SELECT id,name,email FROM users WHERE shop_id=? AND role='bride' ORDER BY name",(sid,)).fetchall()
        suppliers=c.execute('SELECT * FROM trade_suppliers WHERE shop_id=? ORDER BY name',(sid,)).fetchall()
        supplier=scoped(c,'trade_suppliers',sid,q['supplier']) if q.get('supplier') else None
        person=customer(c,sid,bid,q.get('visit')) if bid else None
        order=c.execute(QUERY+' AND o.bride_id=?',(sid,bid)).fetchone() if bid else None
        if 'print' in q:
            if not order or not order['supplier'] or not order['po'] or order['stage']=='Cancelled':
                raise HTTPException(404)
            return core.render(request,'purchase.html',shop=shop,o=order)
        items=dresses=rows=[]
        counts={}
        if person:
            items=c.execute('SELECT * FROM inventory_items WHERE shop_id=? AND (archived=0 OR id=?) ORDER BY name',
                            (sid,order['item_id'] if order else '')).fetchall()
            dresses=c.execute('SELECT * FROM dresses WHERE shop_id=? ORDER BY name',(sid,)).fetchall()
        else:
            all_rows=[dict(r,flags=alerts(r)) for r in c.execute(QUERY+' ORDER BY o.updated DESC',(sid,))]
            counts=Counter(a for r in all_rows for a in r['flags'])
            rows=[r for r in all_rows if (not q.get('filter') or q['filter'] in r['flags'])
                  and (not supplier or r['supplier_id']==supplier['id'])]
    return core.render(request,'orders.html',tab='orders',shop=shop,people=people,person=person,
        suppliers=suppliers,supplier=supplier,items=items,dresses=dresses,rows=rows,counts=counts,
        o=dict(order) if order else {},stages=ORDER_STAGES,q=q,notice='Saved.' if q.get('saved') else '')


@router.post('/shop/{slug}/orders/supplier')
async def supplier_save(request:Request,slug:str):
    from . import main as core
    data=await core.form(request)
    with transaction() as c:
        sid=owner(request,c)['id']
        key=data.get('id')
        row=scoped(c,'trade_suppliers',sid,key) if key else None
        check_version(row,data)
        key=key or uid()
        name=field(data,'name',True)
        addr=field(data,'email')
        if c.execute('SELECT 1 FROM trade_suppliers WHERE shop_id=? AND name=? AND id!=?',(sid,name,key)).fetchone():
            raise ValueError('This supplier already exists.')
        c.execute("""INSERT INTO trade_suppliers(id,shop_id,name,contact,email,phone,notes)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,contact=excluded.contact,
            email=excluded.email,phone=excluded.phone,notes=excluded.notes,revision=revision+1""",
            (key,sid,name,field(data,'contact'),email(addr) if addr else '',field(data,'phone'),notes(data,'notes')))
        audit(c,request.state.user,'Saved supplier '+key,sid)
    return core.redirect(f'/shop/{slug}/orders?supplier={key}&saved=1')


def movement(c,user,item,delta,ref):
    qty=item['qty']+delta
    if not 0<=qty<=999999 or (delta<0 and item['archived']):
        raise ValueError('Check the item is available and the stock count is correct.')
    c.execute('UPDATE inventory_items SET qty=?,revision=revision+1,archived=0 WHERE id=? AND shop_id=?',
              (qty,item['id'],item['shop_id']))
    c.execute("""INSERT INTO inventory_moves(item_id,actor,created,action,previous,balance,note)
                 VALUES(?,?,?,?,?,?,?)""",(item['id'],user['name'],now(),'Sale' if delta<0 else 'Return',
                 item['qty'],qty,'Order '+ref))


def save_record(c,table,values):
    cols=','.join(values)
    changes=','.join(f'{k}=excluded.{k}' for k in values if k not in ('shop_id','bride_id'))
    c.execute(f'INSERT INTO {table}({cols}) VALUES(:'+',:'.join(values)+
              ') ON CONFLICT(bride_id) DO UPDATE SET '+changes,values)


@router.post('/shop/{slug}/orders')
async def save(request:Request,slug:str):
    from . import main as core
    from .journey import ORDER_STAGES
    data=await core.form(request)
    with transaction() as c:
        sid=owner(request,c)['id']
        bid=field(data,'customer',True)
        visit=field(data,'visit')
        customer(c,sid,bid,visit)
        old=c.execute(QUERY+' AND o.bride_id=?',(sid,bid)).fetchone()
        check_version(old,data)
        stage=field(data,'stage')
        source=field(data,'source')
        if stage not in ORDER_STAGES or source not in ('stock','supplier'):
            raise ValueError('Choose an order type and stage.')
        if old and old['source'] and source!=old['source']:
            raise ValueError('The original fulfilment method must stay the same.')
        if old and old['visit_id'] and visit!=old['visit_id']:
            raise ValueError('Keep the original appointment link.')
        deposit,paid,total,cost=[pence(data.get(k) or '0') for k in ('deposit','paid','total','cost')]
        if not deposit<=paid<=total:
            raise ValueError('Total paid must include the deposit and cannot exceed the selling price.')
        ref=field(data,'reference') or 'ORD-'+uid()[:10].upper()
        item_id=supplier=po=''
        dress=field(data,'dress')
        if source=='stock':
            item_id=field(data,'item',True)
            item=scoped(c,'inventory_items',sid,item_id)
            if old and old['item_id'] and item_id!=old['item_id']:
                raise ValueError('Keep the original stock item.')
            if stage in ('Considering','Ordered','Awaiting arrival'):
                raise ValueError('For stock in store, select Arrived or a later stage.')
            if stage=='Cancelled' and not (old and old['item_id']):
                raise ValueError('Only an existing stock sale can be cancelled.')
            if old and not old['source'] and data.get('stock_confirm')!='yes':
                raise ValueError('Please confirm this sale has not already been deducted.')
            dress=item['dress_id'] or ''
            was_sold=bool(old and old['item_id'] and old['stage']!='Cancelled')
            sold=stage!='Cancelled'
            if sold!=was_sold:
                movement(c,request.state.user,item,-1 if sold else 1,ref)
        else:
            supplier=field(data,'supplier',True)
            if supplier=='new':
                name=field(data,'new_supplier',True)
                if c.execute('SELECT 1 FROM trade_suppliers WHERE shop_id=? AND name=?',(sid,name)).fetchone():
                    raise ValueError('Choose the existing supplier from the list.')
                supplier=uid()
                c.execute("INSERT INTO trade_suppliers(id,shop_id,name,contact,email,phone,notes) VALUES(?,?,?,'','','','')",
                          (supplier,sid,name))
            else:
                scoped(c,'trade_suppliers',sid,supplier)
            po=field(data,'po') or 'PO-'+uid()[:10].upper()
            if c.execute('SELECT 1 FROM order_details WHERE shop_id=? AND po=? AND bride_id!=?',(sid,po,bid)).fetchone():
                raise ValueError('Use a unique purchase order reference.')
        if dress:
            scoped(c,'dresses',sid,dress)
        shared=dict(bride_id=bid,shop_id=sid,dress_id=dress,stage=stage,reference=ref,
                    size=field(data,'size'),colour=field(data,'colour'),expected=day(data,'expected') if supplier else '',
                    fitting=day(data,'fitting'),collection=day(data,'collection'),total=total,paid=paid,
                    balance_due=day(data,'balance_due'),notes=old['notes'] if old else '',updated=now(),
                    revision=(old['revision'] if old else 0)+1)
        detail=dict(bride_id=bid,shop_id=sid,visit_id=visit,source=source,item_id=item_id,supplier_id=supplier,
                    style=field(data,'style',True),designer=field(data,'designer'),measurements=notes(data,'measurements'),
                    alterations=notes(data,'alterations'),event_day=day(data,'event_day'),cost=cost,deposit=deposit,
                    po=po,supplier_ref=field(data,'supplier_ref'),ordered=day(data,'ordered'))
        save_record(c,'bridal_orders',shared)
        save_record(c,'order_details',detail)
        audit(c,request.state.user,'Order '+ref+' · '+stage,sid)
    return core.redirect(f'/shop/{slug}/orders?customer={bid}&saved=1')
