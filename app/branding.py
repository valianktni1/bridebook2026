"""Tenant-scoped visual identity; only validated, generated colours reach CSS."""
import colorsys,io,re,warnings
from functools import lru_cache
from PIL import Image,ImageOps
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import FileResponse
from . import main as core
from .store import connect,transaction,settings,put,uid,audit
router=APIRouter()
DEFAULT='#563b50'
def rgb(value):return tuple(int(value[i:i+2],16)/255 for i in (1,3,5))
def hexcolour(parts):return '#'+''.join(f'{round(max(0,min(1,x))*255):02x}' for x in parts)
def luminance(value):
 parts=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb(value)]
 return sum(v*w for v,w in zip(parts,(.2126,.7152,.0722)))
def contrast(a,b):
 x,y=sorted((luminance(a),luminance(b)));return (y+.05)/(x+.05)
def palette(value):
 if not re.fullmatch(r'#[0-9a-fA-F]{6}',str(value)):raise ValueError('Use a six-digit colour such as #a62d66.')
 value=value.lower();h,l,s=colorsys.rgb_to_hls(*rgb(value));s=max(.12,min(s,.72));primary=value
 # Keep buttons and the sidebar legible even for a pale brand colour.
 while contrast(primary,'#ffffff')<4.5:
  l=max(0,l-.015);primary=hexcolour(colorsys.hls_to_rgb(h,l,s))
 def tint(light,offset=0,saturation=None):return hexcolour(colorsys.hls_to_rgb((h+offset)%1,light,s if saturation is None else saturation))
 tokens={'brand':value,'plum':primary,'paper':tint(.985,saturation=.22),'ink':tint(.15,saturation=.18),'muted':tint(.34,saturation=.13),'line':tint(.85,saturation=.22),'rose':tint(.91),'gold':tint(.94,-.07),'lilac':tint(.92,.07),'sage':tint(.94,.14),'focus':primary}
 return tokens
@lru_cache(maxsize=64)
def css_tokens(value):
 tokens=palette(value);h,_,s=colorsys.rgb_to_hls(*rgb(value));original_h=colorsys.rgb_to_hls(*rgb(DEFAULT))[0]
 # Legacy illustrations, cards, diary hues and gradients use the same identity too.
 source=(core.ROOT/'static/style.css').read_text()
 for old in set(re.findall(r'--tone-([0-9a-f]{6,8})',source)):
  oh,ol,os=colorsys.rgb_to_hls(*rgb('#'+old[:6]));delta=(oh-original_h+.5)%1-.5;nh=(h+max(-.14,min(.14,delta)))%1
  ns=min(.65,max(.1,s*.65)) if os>.04 else 0
  nl=ol if ol>.58 else min(ol,.36)
  tone=hexcolour(colorsys.hls_to_rgb(nh,nl,ns))
  if ol<=.58:
   while contrast(tone,'#ffffff')<4.5:
    nl=max(0,nl-.015);tone=hexcolour(colorsys.hls_to_rgb(nh,nl,ns))
  tokens['tone-'+old]=tone+old[6:]
 return ';'.join('--'+k+':'+v for k,v in tokens.items())
def identity(c,sid):return settings(c,'brand:'+sid,{})
def context(c,shop):
 brand=identity(c,shop['id']);colour=brand.get('colour')
 return {'brand':brand,'brand_css':css_tokens(colour) if colour else '', 'brand_colour':colour or DEFAULT}
async def save_brand(request:Request):
 core.owner_only(request);d=await core.form(request);colour=d.get('colour',DEFAULT)
 try:palette(colour)
 except ValueError as exc:raise core.FormError(str(exc),'colour')
 if d.get('remove_logo')=='on' and getattr(d.get('logo'),'filename',''):raise ValueError('Choose either a new logo or remove the current logo.')
 data=None;upload=d.get('logo')
 if upload and getattr(upload,'filename',''):
  raw=await upload.read(2*1024*1024+1)
  if len(raw)>2*1024*1024:raise core.FormError('Choose a logo smaller than 2 MB.','logo')
  try:
   with warnings.catch_warnings():
    warnings.simplefilter('error',Image.DecompressionBombWarning)
    with Image.open(io.BytesIO(raw)) as opened:
     if opened.format not in ('PNG','JPEG','WEBP') or opened.width*opened.height>12000000:raise ValueError()
     im=ImageOps.exif_transpose(opened).convert('RGBA');im.thumbnail((1200,600));out=io.BytesIO();im.save(out,format='PNG');data=out.getvalue()
  except Exception:raise core.FormError('Choose a valid PNG, JPEG or WebP logo under 12 megapixels. SVG files are not supported.','logo')
 filename=uid()+'.png' if data else None
 try:
  with transaction() as c:
   shop=core.shop_for(request,c);brand=identity(c,shop['id']);brand['colour']=colour.lower()
   if filename:
    (core.DATA/'uploads'/filename).write_bytes(data);brand['logo']=filename
   elif d.get('remove_logo')=='on':brand.pop('logo',None)
   put(c,'brand:'+shop['id'],brand);audit(c,core.current(request),'Updated boutique logo and brand colours',shop['id'])
   if d.get('continue_setup')=='brand':
    from .onboarding import progress
    state=progress(c,shop);state['done']=list(dict.fromkeys([*state['done'],'brand']));state['deferred']=False
    put(c,'onboarding:'+shop['id'],state)
    audit(c,core.current(request),'Reviewed boutique setup: brand',shop['id'])
 except Exception:
  if filename:(core.DATA/'uploads'/filename).unlink(missing_ok=True)
  raise
 if d.get('continue_setup')=='brand':
  return core.redirect(core.workspace_root(request,shop)+'/onboarding?step=details&notice=Your+logo+and+colours+are+saved')
 return core.redirect(core.shop_url(request,shop,'settings','Your boutique branding is saved'))
@router.get('/brand/{slug}/logo')
def logo(request:Request,slug:str):
 with connect() as c:
  shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
  if not shop:raise HTTPException(404,'Logo not found.')
  filename=identity(c,shop['id']).get('logo','')
 if not re.fullmatch('[0-9a-f]{32}\\.png',filename):raise HTTPException(404,'Logo not found.')
 path=core.DATA/'uploads'/filename
 if not path.is_file():raise HTTPException(404,'Logo not found.')
 return FileResponse(path,media_type='image/png',headers={'Cache-Control':'no-store'})
for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 router.add_api_route(prefix+'/brand',save_brand,methods=['POST'])

async def save_cover(request: Request):
 core.owner_only(request)
 d=await core.form(request)
 filename=''
 if not d.get('remove'):
  upload=d.get('cover')
  if not getattr(upload,'filename',None):
   raise ValueError('Choose a boutique photo first.')
  raw=await upload.read(5*1024*1024+1)
  if len(raw)>5*1024*1024:
   raise ValueError('Choose a photo smaller than 5 MB.')
  try:
   with warnings.catch_warnings():
    warnings.simplefilter('error',Image.DecompressionBombWarning)
    with Image.open(io.BytesIO(raw)) as src:
     if src.format not in ('PNG','JPEG','WEBP') or src.width*src.height>24000000:
      raise ValueError()
     src.thumbnail((1800,1800))
     photo=ImageOps.exif_transpose(src).convert('RGB')
     dest=io.BytesIO()
     photo.save(dest,format='JPEG',quality=87)
  except (OSError,ValueError,Image.DecompressionBombWarning,Image.DecompressionBombError) as exc:
   raise ValueError('Please choose a JPEG, PNG or WebP up to 24 megapixels.') from exc
  filename=uid()+'.jpg'
 try:
  with transaction() as c:
   shop=core.shop_for(request,c)
   brand=identity(c,shop['id'])
   if filename:
    (core.DATA/'uploads'/filename).write_bytes(dest.getvalue())
    brand['cover']=filename
   else:
    brand.pop('cover',None)
   put(c,'brand:'+shop['id'],brand)
   audit(c,core.current(request),'Updated booking photo',shop['id'])
 except Exception:
  if filename:(core.DATA/'uploads'/filename).unlink(missing_ok=True)
  raise
 return core.redirect(core.shop_url(request,shop,'settings','Booking photo updated'))

@router.get('/brand/{slug}/cover')
def cover(slug:str):
 with connect() as c:
  s=c.execute('SELECT id FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
  filename=identity(c,s['id']).get('cover','') if s else ''
 if not re.fullmatch(r'[0-9a-f]{32}\.jpg',filename) or not (core.DATA/'uploads'/filename).is_file():
  raise HTTPException(404)
 return FileResponse(core.DATA/'uploads'/filename,media_type='image/jpeg')

for prefix in ('/shop/{slug}', '/admin/shops/{slug}'):
 router.add_api_route(prefix+'/cover',save_cover,methods=['POST'])
