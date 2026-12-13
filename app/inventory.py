"""Owner stock register. Quantities are independent of catalogue visibility."""
import re
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Request
from .advanced import pence
from .store import connect, transaction, uid, now, audit

router = APIRouter()
KINDS = ('Sample','For sale','Accessory','Other')
ACTIONS = ('Delivery','Sale','Return','Write-off','Stocktake')


def owner(request,c):
    shop = request.state.portal_shop
    user = request.state.user
    if not shop or not user or user['role']!='owner' or user['shop_id']!=shop['id']:
        raise HTTPException(403)
    if not c.execute("""SELECT 1 FROM advanced_requests WHERE shop_id=?
                        AND stage='Inventory enabled'""",(shop['id'],)).fetchone():
        raise HTTPException(403,'Inventory is not enabled for this boutique.')
    return shop


def number(value):
    if not re.fullmatch('[0-9]{1,6}',str(value)):
        raise ValueError('Enter a whole number from 0 to 999999.')
    return int(value)


def field(data,key,required=False):
    value=str(data.get(key,'')).strip()
    if (required and not value) or len(value)>200 or not value.isprintable() and value:
        raise ValueError('Check the '+key+' field (up to 200 characters).')
    return value


@router.get('/shop/{slug}/inventory')
def inventory(request: Request, slug: str):
    from . import main as core
    q=request.query_params
    with connect() as c:
        shop=owner(request,c)
        sid=shop['id']
        items=c.execute("""SELECT i.*,d.image FROM inventory_items i LEFT JOIN dresses d
            ON d.id=i.dress_id AND d.shop_id=i.shop_id WHERE i.shop_id=? ORDER BY i.name,i.code""",(sid,)).fetchall()
        active=[i for i in items if not i['archived']]
        low=[i for i in active if i['qty']<=i['threshold']]
        selected=next((i for i in items if i['id']==q.get('item')),None)
        if q.get('item') and not selected:
            raise HTTPException(404)
        history=c.execute('SELECT * FROM inventory_moves WHERE item_id=? ORDER BY id DESC',(selected['id'],)).fetchall() if selected else []
        dresses=c.execute('SELECT id,name,designer,price,size FROM dresses WHERE shop_id=? ORDER BY name',(sid,)).fetchall()
    view=q.get('view','all')
    shown={'low':low,'archived':[i for i in items if i['archived']]}.get(view,active)
    term=q.get('q','').strip()[:200]
    if term:
        shown=[i for i in shown if any(term.casefold() in i[k].casefold() for k in ('code','name','designer','size','colour','location','kind'))]
        shown.sort(key=lambda i:i['code'].casefold()!=term.casefold())
    return core.render(request,'inventory.html',shop=shop,tab='inventory',items=shown,
        units=sum(i['qty'] for i in active),value=sum(i['qty']*i['cost'] for i in active),
        low=len(low),view=view,term=term,item=selected,history=history,dresses=dresses,
        create='new' in q,kinds=KINDS,actions=ACTIONS,
        notice='Stock record saved.' if q.get('saved') else None)


@router.post('/shop/{slug}/inventory')
async def change(request: Request, slug: str):
    from . import main as core
    data=await core.form(request)
    action=data.get('action')
    with transaction() as c:
        shop=owner(request,c)
        sid=shop['id']
        ident=data.get('id')
        old=balance=0
        if action!='Create':
            row=c.execute('SELECT * FROM inventory_items WHERE id=? AND shop_id=?',(ident,sid)).fetchone()
            if not row:
                raise HTTPException(404)
            if str(row['revision'])!=data.get('revision'):
                raise HTTPException(409,'Stock has changed. Reload this item before continuing.')
            if row['archived'] and action!='Restore':
                raise ValueError('Restore the item before making changes.')
            old=balance=row['qty']
        if action in ('Create','Edit'):
            dress=data.get('dress') or None
            if dress and not c.execute('SELECT 1 FROM dresses WHERE id=? AND shop_id=?',(dress,sid)).fetchone():
                raise ValueError('Choose a dress in your own collection.')
            code=field(data,'code',True)
            if c.execute('SELECT 1 FROM inventory_items WHERE shop_id=? AND code=? AND id!=?',
                         (sid,code,ident if action=='Edit' else '')).fetchone():
                raise ValueError('That code already exists. Check archived stock too.')
            if data.get('kind') not in KINDS:
                raise ValueError('Choose an item type.')
            values=(dress,code,field(data,'name',True),field(data,'designer'),field(data,'size'),
                    field(data,'colour'),field(data,'location'),data['kind'],pence(data.get('cost')),
                    pence(data.get('retail')),number(data.get('threshold')))
            if action=='Create':
                ident=uid()
                balance=number(data.get('qty'))
                c.execute("""INSERT INTO inventory_items(dress_id,code,name,designer,size,colour,location,
                    kind,cost,retail,threshold,id,shop_id,qty) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",values+(ident,sid,balance))
            else:
                c.execute("""UPDATE inventory_items SET dress_id=?,code=?,name=?,designer=?,size=?,colour=?,
                    location=?,kind=?,cost=?,retail=?,threshold=? WHERE id=? AND shop_id=?""",values+(ident,sid))
        elif action in ACTIONS:
            n=number(data.get('qty'))
            if action!='Stocktake' and not n:
                raise ValueError('Enter at least one unit.')
            balance=n if action=='Stocktake' else old+(-n if action in ('Sale','Write-off') else n)
            if not 0<=balance<=999999:
                raise ValueError('This change would leave an invalid stock level. Check the quantity.')
        elif action in ('Archive','Restore'):
            if old or bool(row['archived'])!=(action=='Restore'):
                raise ValueError('Only items with zero units can be archived.')
            c.execute('UPDATE inventory_items SET archived=? WHERE id=? AND shop_id=?',(int(action=='Archive'),ident,sid))
        else:
            raise ValueError('Choose a stock action.')
        c.execute('UPDATE inventory_items SET qty=?,revision=revision+1 WHERE id=? AND shop_id=?',(balance,ident,sid))
        c.execute("""INSERT INTO inventory_moves(item_id,actor,created,action,previous,balance,note)
                     VALUES(?,?,?,?,?,?,?)""",(ident,request.state.user['name'],now(),action,old,balance,field(data,'note')))
        audit(c,request.state.user,f'Inventory {action} {ident} · {old} to {balance}',sid)
    return core.redirect('/shop/'+slug+'/inventory?'+urlencode({'item':ident,'saved':1}))


@router.get('/shop/{slug}/inventory/labels')
def labels(request:Request,slug:str,item:str,fmt:str='barcode',copies:int=1):
    """A4, two columns of 90 x 42 mm cut-out labels. Never expose unit cost."""
    from io import BytesIO
    from fastapi.responses import Response
    from reportlab.graphics.barcode import createBarcodeDrawing
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    with connect() as c:
        shop=owner(request,c)
        row=c.execute('SELECT * FROM inventory_items WHERE shop_id=? AND id=?',
                      (shop['id'],item)).fetchone()
        if not row:
            raise HTTPException(404)
    code=row['code']
    if not 1<=copies<=100 or fmt not in ('barcode','qr'):
        raise ValueError('Choose a label format and 1 to 100 copies.')
    if fmt=='barcode':
        if not (code.isascii() and code.isprintable() and len(code)<=20):
            raise ValueError('Choose QR for long or non-ASCII codes.')
        symbol=createBarcodeDrawing('Code128',value=code,barWidth=.27*mm,barHeight=14*mm,quiet=True)
    else:
        symbol=createBarcodeDrawing('QR',value=code,width=27*mm,height=27*mm)
    buf=BytesIO()
    pdf=Canvas(buf,pagesize=A4)
    for index in range(copies):
        if index and index%12==0:
            pdf.showPage()
        pdf.saveState()
        pdf.translate((15+90*(index%2))*mm,(232-42*((index%12)//2))*mm)
        pdf.setLineWidth(.25)
        pdf.setStrokeGray(.8)
        pdf.rect(0,0,90*mm,42*mm)
        symbol.drawOn(pdf,(90*mm-symbol.width)/2,6*mm)
        for y,label,size in [(37,row['name'],10),(33,' · '.join(filter(None,[row['size'],row['colour']])),8),(2,code,9)]:
            pdf.setFont('Helvetica',size)
            while pdf.stringWidth(label)>84*mm:
                label=label[:-4]+'...'
            pdf.drawCentredString(45*mm,y*mm,label)
        pdf.restoreState()
    pdf.save()
    return Response(buf.getvalue(),media_type='application/pdf',headers={
        'Content-Disposition':'inline; filename="stock-labels.pdf"','Cache-Control':'private, no-store'})
