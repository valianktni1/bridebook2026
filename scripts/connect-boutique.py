"""Check an existing Ivory Bridal monthly price on the NAS. Never creates prices or customers."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import warnings

ROOT = Path(__file__).resolve().parents[1]
APP = 'bridebook2026-app'
COMPOSE = ['docker','compose','-p','bridebook2026','-f',str(ROOT/'compose.yaml')]
FIELDS = ('IVORY_BOUTIQUE_KEY','IVORY_BOUTIQUE_PRICE','IVORY_BOUTIQUE_TAX','IVORY_BOUTIQUE_LIVE')
PLATFORM = ('IVORY_STRIPE_KEY','IVORY_STRIPE_LIVE','IVORY_CONNECT_SECRET','IVORY_CONNECT_ACCOUNTS')
CHECKOUT_FIELDS = ('allowed_payment_method_types','payment_method_types','payment_method_collection',
                   'integration_identifier','mode','line_items','client_reference_id','subscription_data',
                   'managed_payments','automatic_tax','cancel_url','success_url','expires_at','custom_text')
# The existing container hides provider errors in its customer-facing responses.
# Only status tokens and validated Stripe request IDs may cross this boundary.
PROBE = r"""
import os, sys, time, socket, re
denials=[]
def fail(step,reason):
    if denials:
        finish_denials()
    print('CHECK',step,reason)
    sys.exit(2)
try:
    import requests
    from app import boutique_billing as b, store
except Exception:
    fail('app','import')
price, tax, field, phase = sys.argv[1:]
candidate=phase in ('candidate','verify-checkout','preflight')
key=sys.stdin.readline(300).rstrip('\n') if candidate else os.environ.get(field,'')
if store.BASE!='https://bridebook.ivorydigital.uk':
    fail('app','url')
if phase=='preflight':
    if key!='ivory-input-check':
        fail('app','stdin')
    if not callable(getattr(b,'checkout_data',None)) or not callable(getattr(b,'validate_price',None)):
        fail('app','release')
    print('CHECK preflight ready')
    sys.exit(0)
if candidate and (field!='IVORY_BOUTIQUE_KEY' or not key.startswith('rk_live_')):
    fail('app','key')
if not key.startswith(('rk_live_', 'sk_live_')):
    fail('app','key')
if field=='IVORY_STRIPE_KEY' and os.environ.get('IVORY_STRIPE_LIVE')!='enabled':
    fail('app','platform')
if key!=key.strip():
    fail('app','whitespace')
cfg=dict(key=key,price=price,live=True,tax=tax)
if phase=='after' and b.config()!=cfg:
    fail('app','config')

def request_id(response):
    rid=getattr(response,'headers',{}).get('Request-Id','')
    return rid if isinstance(rid,str) and re.fullmatch(r'req_[a-zA-Z0-9]{6,64}',rid) else '-'

def denied(step,response):
    # Stripe messages may contain credentials, IPs and customer identifiers.
    # Map known indicators to fixed labels. Never print a message or a URL.
    try:
        error=response.json()['error']
        msg=(str(error.get('code',''))+' '+str(error.get('message',''))).lower()
    except (AttributeError,ValueError,KeyError,TypeError):
        msg=''
    reason='unknown'
    if any(term in msg for term in ('ip address','ip_address','ip restriction','access policy','ip allowlist')):
        reason='policy'
    elif 'api version' in msg or 'stripe-version' in msg:
        reason='version'
    elif 'checkout_session_write' in msg:
        reason='checkout-write'
    else:
        for name,label in [('plan','prices'),('price','prices'),('invoice','invoices'),
                           ('subscription','subscriptions'),('checkout_session','checkout'),('product','products')]:
            if re.search(r'\b(?:rak_)?'+name+r'_read\b',msg):
                reason=label
                break
        if reason=='unknown' and 'permission' in msg:
            reason='permission'
        if not msg.strip():
            reason='unrecognised'
    denials.append((step,reason,request_id(response)))
    if (phase!='diagnose' and not candidate) or reason in ('policy','unrecognised','version'):
        finish_denials()

def finish_denials():
    if denials:
        for step,reason,rid in denials:
            print('CHECK',step,'http403',reason,rid)
        sys.exit(2)

def read(step,path,params=None):
    # Match the app's GETs, including its version, without exposing Stripe's body.
    try:
        response=requests.get('https://api.stripe.com/v1/'+path,
            headers={'Authorization':'Bearer '+key,'Stripe-Version':'2026-12-16.endive'},
            params=params,timeout=8,allow_redirects=False)
    except requests.exceptions.SSLError:
        fail(step,'tls')
    except requests.exceptions.Timeout:
        fail(step,'timeout')
    except requests.exceptions.ConnectionError:
        try:
            socket.getaddrinfo('api.stripe.com',443)
        except OSError:
            fail(step,'dns')
        fail(step,'network')
    except requests.RequestException:
        fail(step,'transport')
    if response.status_code!=200:
        if response.status_code==403:
            denied(step,response)
            return None
        if response.status_code==400:
            try:
                msg=response.json()['error']['message'].lower()
                if 'api version' in msg or 'stripe-version' in msg:
                    fail(step,'version')
            except (ValueError,KeyError,AttributeError,TypeError):
                pass
        fail(step,'http'+str(response.status_code))
    try:
        obj=response.json()
        if not isinstance(obj,dict):
            fail(step,'format')
        return obj
    except ValueError:
        fail(step,'format')

lookup='ivory_bridal_monthly_gbp_20'
if not price:
    catalogue=read('catalogue','prices',{'lookup_keys[]':lookup,'active':'true','limit':2})
    if catalogue is not None:
        items=catalogue.get('data')
        if not isinstance(items,list) or len(items)!=1:
            fail('catalogue','missing')
        price=items[0].get('id','')
        if not price.startswith('price_') or not price[6:].isalnum():
            fail('catalogue','format')
        cfg['price']=price
if price:
    p=read('price','prices/'+price)
    if p is not None:
        try:
            b.validate_price(cfg,p)
        except Exception:
            fail('price','mismatch')
        if not p.get('active') or p.get('lookup_key')!=lookup:
            fail('price','inactive')
# Check list permissions using an empty future interval, without downloading
# any customer's actual invoice, subscription or Checkout Session.
future={'created[gte]':int(time.time())+86400,'limit':1}
for stage,path in [('subscriptions','subscriptions'),('invoices','invoices'),('checkout','checkout/sessions')]:
    if phase!='diagnose' and not candidate and stage=='invoices':
        continue
    params=dict(future)
    if price and stage=='subscriptions':
        params['price']=price
    obj=read(stage,path,params)
    if obj is not None and obj.get('object')!='list':
        fail(stage,'format')
finish_denials()

if phase in ('verify-checkout','after'):
    # Check the real payload both before and after rebuilding the app.
    import secrets
    ref=secrets.token_hex(16)
    stamp=int(time.time())
    try:
        data=b.checkout_data(cfg,dict(ref=ref,created=stamp,deadline=stamp+2*86400,price=price),'billing-check')
    except Exception:
        fail('app','release')
    # Only the pre-upgrade check can use an older running image. The new
    # image must produce the Endive card filter itself, without a rewrite.
    methods={k:v for k,v in data.items() if k.split('[',1)[0] in
             ('payment_method_types','allowed_payment_method_types')}
    if phase=='verify-checkout' and methods=={'payment_method_types[0]':'card'}:
        data['allowed_payment_method_types[0]']=data.pop('payment_method_types[0]')
    elif methods!={'allowed_payment_method_types[0]':'card'}:
        fail('app','release')
    # Older builds inherit Stripe's account default. Managed Payments conflicts
    # with both custom_text and our explicit tax choice. Only correct the probe
    # before upgrading. After restart the app must set this on its own.
    if phase=='verify-checkout':
        data.setdefault('managed_payments[enabled]','false')
    if (data.get('managed_payments[enabled]')!='false' or
            data.get('automatic_tax[enabled]')!=('true' if tax=='inclusive' else 'false')):
        fail('app','release')

if phase=='verify-checkout':
    # Only this explicit check posts to Stripe. No shop record or payment data.
    data['success_url']=data['cancel_url']=store.BASE+'/login'
    def post(stage,path,body):
        headers={'Authorization':'Bearer '+key,'Stripe-Version':'2026-12-16.endive',
                 'Idempotency-Key':'ivory-check-'+stage+'-'+ref}
        for attempt in range(2):
            try:
                response=requests.post('https://api.stripe.com/v1/checkout/sessions'+path,
                    headers=headers,data=body,timeout=8,allow_redirects=False)
                break
            except requests.RequestException:
                if attempt:
                    fail(stage,'uncertain')
        if response.status_code==403:
            denied(stage,response)
            finish_denials()
        if response.status_code==400:
            try:
                error=response.json()['error']
                param=error.get('param')
                if not param and 'managed payments' in str(error.get('message','')).lower():
                    param='managed_payments'
                name=re.split(r'[.\[]',param,1)[0]
            except (ValueError,KeyError,TypeError,AttributeError):
                name='-'
            if name not in __CHECKOUT_FIELDS__:
                name='-'
            print('CHECK',stage,'http400',name,request_id(response))
            sys.exit(2)
        if response.status_code!=200:
            fail(stage,'http'+str(response.status_code))
        try:
            obj=response.json()
        except ValueError:
            fail(stage,'uncertain')
        if not isinstance(obj,dict):
            fail(stage,'uncertain')
        return obj
    session=post('create','',data)
    sid=session.get('id')
    if not (isinstance(sid,str) and re.fullmatch('cs_live_[a-zA-Z0-9_]+',sid)
            and session.get('client_reference_id')==ref and session.get('livemode') is True
            and session.get('status')=='open'):
        fail('create','uncertain')
    closed=post('expire','/'+sid+'/expire',{})
    if closed.get('id')!=sid or closed.get('status')!='expired':
        fail('expire','uncertain')
    if (session.get('mode')!='subscription' or session.get('subscription') or
            not str(session.get('url','')).startswith('https://checkout.stripe.com/')):
        fail('create','format')
if phase=='diagnose':
    if b.config()!=cfg:
        fail('app','pending')
    if b.config()['tax']!='off':
        fail('app','tax')
print('CHECK verified ok')
""".replace('__CHECKOUT_FIELDS__',repr(CHECKOUT_FIELDS))

STEPS={'app':'App configuration','catalogue':'Price lookup','price':'Monthly price',
       'create':'Checkout creation','expire':'Checkout expiry (no link shared, automatic expiry in one hour)',
       'subscriptions':'Subscriptions','invoices':'Invoices','checkout':'Checkout Sessions'}
DENIED={
    'prices':'Stripe requires Prices read access.',
    'products':'Stripe requires Products read access.',
    'subscriptions':'Stripe requires Subscriptions read access.',
    'invoices':'Stripe requires Invoices read access.',
    'checkout':'Stripe requires Checkout Sessions read access. The app also needs Write to create checkout.',
    'checkout-write':'Stripe requires Checkout Sessions Write access.',
    'policy':'Stripe reported an IP or access policy restriction. Check the server network against the key policy.',
    'permission':'Stripe reported insufficient permissions on this account.',
    'version':'Stripe rejected the API version.',
    'unrecognised':'No Stripe error message received. Check the request log before editing permissions.',
    'unknown':'Reason unclear. Check this request in Stripe before editing permissions.',
}
REASONS={
    'stdin':'The container did not receive the private input stream.',
    'release':'The running app cannot prepare the monthly checkout. Check the deployed release.',
    'import':'The container could not load the billing module. Check the installed release.',
    'url':'The production app URL differs from the expected URL.',
    'key':'The container has no live server key for checkout.',
    'whitespace':'The server key contains extra whitespace.',
    'platform':'The existing platform key is not enabled for live use. Check IVORY_STRIPE_LIVE.',
    'config':'The app did not load the intended checkout settings.',
    'pending':'Stripe read checks passed, but monthly checkout is not configured as expected.',
    'tax':'The running checkout is not set to VAT off.',
    'tls':'Could not verify the secure connection. Check server time and certificates.',
    'timeout':'Stripe did not respond within the time limit.',
    'dns':'The app container could not resolve api.stripe.com.',
    'network':'The app container could not connect to Stripe.',
    'transport':'The secure request could not be sent.',
    'uncertain':'Unable to confirm the check in Stripe. Any unshared session expires within one hour.',
    'http400':'Stripe rejected the request. Review the failed request in the Stripe Dashboard.',
    'version':'Stripe rejected the API version.',
    'format':'Unexpected Stripe response format.',
    'missing':'No matching active plan on the account reached from the server.',
    'mismatch':'The price differs from the live GBP 20 monthly plan.',
    'inactive':'The price is inactive or has a different lookup key.',
    'http401':'Stripe rejected the server credential.',
    'http403':'Access denied. Check the failed request in Stripe before editing permissions.',
    'http404':'Stripe could not find the resource on this account.',
    'http429':'Stripe rate limit reached. Retry later.',
}

def check_result(result,phase=None):
    # Never relay the container logs, raw exceptions, keys or payment details.
    lines=result.stdout.strip().splitlines()
    expected='CHECK preflight ready' if phase=='preflight' else 'CHECK verified ok'
    if result.returncode==0 and lines==[expected]:
        return
    if result.returncode==2 and len(lines)==1:
        fields=lines[0].split()
        if (len(fields)==5 and fields[0]=='CHECK' and fields[1] in ('create','expire')
                and fields[2]=='http400' and fields[3] in (*CHECKOUT_FIELDS,'-')
                and re.fullmatch(r'-|req_[a-zA-Z0-9]{6,64}',fields[4])):
            reason='Stripe rejected the field '+fields[3]+'.' if fields[3]!='-' else REASONS['http400']
            ref=' Stripe request '+fields[4] if fields[4]!='-' else ''
            raise SystemExit(f'{STEPS[fields[1]]} [http400] {reason}{ref}')
    if result.returncode==2 and 1<=len(lines)<=4:
        details=[]
        for line in lines:
            fields=line.split()
            if len(fields)!=5 or fields[0]!='CHECK' or fields[2]!='http403':
                break
            _,step,_,reason,rid=fields
            if step not in STEPS or reason not in DENIED or not re.fullmatch(r'-|req_[a-zA-Z0-9]{6,64}',rid):
                break
            details.append(f'{STEPS[step]} [http403] {DENIED[reason]}')
            if rid!='-':
                details.append('Stripe request '+rid)
        else:
            raise SystemExit('\n'.join(details))
    parts=result.stdout.strip().split()
    if result.returncode==2 and len(parts)==3 and parts[0]=='CHECK' and parts[1] in STEPS:
        reason=parts[2]
        message=REASONS.get(reason)
        if not message and re.fullmatch('http[1-5][0-9]{2}',reason):
            message='Stripe returned an unexpected HTTP status.'
        if message:
            raise SystemExit(f'{STEPS[parts[1]]} [{reason}] {message}')
    # Only report fixed classifications and the numeric exit code. A failed
    # container launch can echo the entire command in stdout or stderr.
    error=((result.stderr or '')+' '+result.stdout).lower()
    reason='unexpected response'
    for indicator,description in [
            ('is not running','app stopped'),('no such container','app container missing'),
            ('permission denied','Docker access denied'),('cannot connect to the docker daemon','Docker unavailable'),
            ('argument list too long','launcher argument limit'),('syntaxerror','Python syntax error'),
            ('modulenotfounderror','Python dependency missing'),('attributeerror','incompatible app code'),
            ('traceback (most recent call last)','Python execution error'),('oci runtime','container launch failed')]:
        if indicator in error:
            reason=description
            break
    stage={'preflight':'before key entry','verify-checkout':'checkout verification','candidate':'key check',
           'before':'initial check','after':'after restart','diagnose':'read-only diagnosis'}.get(phase,'app check')
    raise SystemExit(f'Container check did not complete ({stage}, {reason}, exit {result.returncode}).')

def capture(cmd):
    run = subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
    if run.returncode:
        raise SystemExit('Could not inspect the existing app or its Compose settings. No secrets displayed.')
    return run.stdout

def running():
    raw = json.loads(capture(['docker','inspect','-f','{{json .Config.Env}}',APP]))
    return dict(x.split('=',1) for x in raw if '=' in x)

def compose_values(extra=()):
    doc=json.loads(capture([*COMPOSE,*extra,'config','--format','json']))
    return doc['services']['app'].get('environment') or {}

def read_restricted_key():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit('Use an interactive TrueNAS terminal for hidden input.')
    try:
        with warnings.catch_warnings():
            # getpass normally falls back to echoing on unsupported terminals.
            warnings.simplefilter('error',getpass.GetPassWarning)
            key=getpass.getpass('New restricted Stripe key (hidden) > ').strip()
    except (EOFError,KeyboardInterrupt,getpass.GetPassWarning,OSError):
        raise SystemExit('Secure input cancelled or unavailable. Nothing saved.') from None
    if not re.fullmatch('rk_live_[a-zA-Z0-9_-]{16,256}',key):
        raise SystemExit('Expected a live restricted key for monthly billing. Nothing saved.')
    return key

def planned(original, current, price, tax, new_key=False):
    if original.get('PUBLIC_URL')!='https://bridebook.ivorydigital.uk':
        raise SystemExit('Unexpected app URL. Check the production Compose file.')
    if any(current.get(k,'')!=original.get(k,'') for k in (*FIELDS,*PLATFORM)):
        raise SystemExit('Compose differs from the running payment settings. Check the Dockge project first.')
    if new_key:
        if current.get('IVORY_BOUTIQUE_KEY'):
            raise SystemExit('A billing key already exists. Run --diagnose to check it. Nothing changed.')
        if any(current.get(k) and current[k]!=v for k,v in zip(FIELDS[1:],(price,tax,'enabled'))):
            raise SystemExit('Existing billing settings differ. Leaving them unchanged.')
        # Exercise the same transport and image with a public sentinel first.
        # No Stripe request, key entry or settings change during this step.
        probe(price,tax,'IVORY_BOUTIQUE_KEY','preflight')
        key=read_restricted_key()
        if key==current.get('IVORY_STRIPE_KEY'):
            raise SystemExit('Use a separate billing key. The appointment key is unchanged.')
        return 'IVORY_BOUTIQUE_KEY',dict(zip(FIELDS,(key,price,tax,'enabled')))
    source='IVORY_BOUTIQUE_KEY' if current.get('IVORY_BOUTIQUE_KEY') else 'IVORY_STRIPE_KEY'
    if not current.get(source,'').startswith(('rk_live_', 'sk_live_')):
        raise SystemExit('No live server key configured. Supply a restricted key in the private server environment.')
    desired=dict(zip(FIELDS,(current[source],price,tax,'enabled')))
    if any(current.get(k) and current[k]!=v for k,v in desired.items()):
        raise SystemExit('Existing billing settings differ. Leaving them unchanged.')
    return source,desired

def probe(price,tax,source,phase,candidate=None):
    # Pipe the candidate through stdin. Never put it in an argument, script,
    # process environment, shell history or command output.
    if (candidate is not None)!=(phase in ('candidate','verify-checkout')):
        raise SystemExit('Invalid billing check mode.')
    # Never pass the multi-line program as an argument to Docker. The small
    # loader reads exactly the source bytes. The subsequent line is data only.
    if candidate is not None or phase=='preflight':
        code=PROBE.encode('utf-8')
        command=['-c',f'import sys;exec(sys.stdin.buffer.read({len(code)}))']
        value='ivory-input-check' if phase=='preflight' else candidate
        payload=code+value.encode('ascii')+b'\n'
    else:
        command=['-']
        payload=PROBE.encode('utf-8')
    result=subprocess.run(['docker','exec','-i',APP,'python',*command,price,tax,source,phase],
                          input=payload,capture_output=True,timeout=100 if phase=='verify-checkout' else 60)
    result.stdout=result.stdout.decode('utf-8','replace')
    result.stderr=result.stderr.decode('utf-8','replace')
    check_result(result,phase)
    if phase=='preflight':
        print('App and hidden input check passed. No Stripe key sent yet.',flush=True)
        return
    print('Verified the active £20 GBP monthly price and Stripe read access.',flush=True)
    if phase=='verify-checkout':
        print('Stripe created and expired the unshared checkout. No payment attempted.',flush=True)

def diagnose(key_ending=None):
    current=running()
    field='IVORY_BOUTIQUE_KEY' if current.get('IVORY_BOUTIQUE_KEY') else 'IVORY_STRIPE_KEY'
    key=current.get(field,'')
    if key_ending is not None:
        if not re.fullmatch('[a-zA-Z0-9]{4}',key_ending):
            raise SystemExit('Use only the four visible characters from the masked Dashboard key.')
        if key.startswith(('rk_live_','sk_live_')):
            kind='rk' if key.startswith('rk_') else 'sk'
            match='MATCH' if key.endswith(key_ending) else 'DIFFERENT'
            print(f'Dashboard ending {match} ({field}, {kind} live key).',flush=True)
    price=current.get('IVORY_BOUTIQUE_PRICE','')
    if price and not re.fullmatch('price_[A-Za-z0-9]+',price):
        raise SystemExit('Monthly price ID in the container is invalid.')
    probe(price,'off',field,'diagnose')
    print('Monthly checkout settings loaded with VAT off. No payment attempted.')

def configure(price,tax,apply,new_key=False,verify_checkout=False):
    if verify_checkout and not (new_key and apply):
        raise SystemExit('Use --verify-checkout only with --new-key and --apply.')
    if not re.fullmatch('price_[a-zA-Z0-9]+',price) or tax not in ('off','inclusive'):
        raise SystemExit('Provide a valid Stripe price ID and tax setting.')
    if capture(['git','status','--porcelain','--untracked-files=normal']).strip():
        raise SystemExit('Local changes found. Review them before updating.')
    if capture(['docker','inspect','-f','{{index .Config.Labels "com.docker.compose.project"}}',APP]).strip()!='bridebook2026':
        raise SystemExit('Unexpected Compose project.')
    envfile=ROOT/'.env'
    if envfile.is_symlink() or (envfile.exists() and not envfile.is_file()):
        raise SystemExit('Expected a regular private .env file.')
    if any(os.environ.get(k) for k in (*PLATFORM,*FIELDS)):
        raise SystemExit('Payment overrides found in this shell. Use the project environment.')
    if apply:
        if os.geteuid()!=0:
            raise SystemExit('Run the update from the TrueNAS root shell.')
        if not (ROOT/'.dockerignore').is_file() or '.env' not in (ROOT/'.dockerignore').read_text().splitlines():
            raise SystemExit('The private .env must be excluded from the image.')
        if subprocess.run(['git','check-ignore','-q','.env'],cwd=ROOT).returncode:
            raise SystemExit('The private .env must be excluded from Git.')
    was_file=envfile.exists()
    before=envfile.read_bytes() if was_file else b''
    original=compose_values()
    current=running()
    source,desired=planned(original,current,price,tax,new_key)
    if new_key:
        probe(price,tax,source,'verify-checkout' if verify_checkout else 'candidate',desired[source])
    else:
        probe(price,tax,source,'before')
    if all(current.get(k)==v for k,v in desired.items()):
        probe(price,tax,source,'after')
        print('Ivory Bridal already has these settings.')
        return
    if not apply:
        print('Read-only check complete. No billing settings changed.')
        return
    # Only store the dedicated key in the ignored, private Compose environment.
    lines=[]
    for k,v in desired.items():
        if current.get(k)==v:
            continue
        if k=='IVORY_BOUTIQUE_KEY' and not new_key:
            v='${IVORY_STRIPE_KEY}'
        lines.append(k+'='+v)
    draft=before+('\n# Ivory Bridal monthly checkout\n'+'\n'.join(lines)+'\n').encode()
    with tempfile.TemporaryDirectory(dir=ROOT,prefix='.env.') as folder:
        preview=Path(folder)/'candidate'
        with os.fdopen(os.open(preview,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:
            f.write(draft)
        values=compose_values(['--env-file',str(preview)])
        if values!={**original,**desired}:
            raise SystemExit('The proposed configuration is incomplete or changes unrelated settings.')
        if envfile.is_symlink() or envfile.exists()!=was_file or (was_file and envfile.read_bytes()!=before):
            raise SystemExit('Configuration changed during the check. Please try again.')
        os.replace(preview,envfile)
    try:
        if compose_values()!=values:
            raise SystemExit('Unexpected settings after loading the private environment.')
        subprocess.run(['bash','scripts/update-truenas.sh'],cwd=ROOT,check=True)
        live=running()
        if any(live.get(k,'')!=values.get(k,'') for k in (*FIELDS,*PLATFORM)):
            raise SystemExit('Running payment settings differ from the verified configuration.')
        probe(price,tax,'IVORY_BOUTIQUE_KEY','after')
    except BaseException:
        # Restore the file only if the original container configuration is still running.
        live=running()
        if all(live.get(k,'')==current.get(k,'') for k in FIELDS) and envfile.read_bytes()==draft:
            if was_file:
                with tempfile.NamedTemporaryFile(dir=ROOT,prefix='.env.',delete=False) as tmp:
                    tmp.write(before)
                os.replace(tmp.name,envfile)
            else:
                envfile.unlink()
            print('Prior payment settings preserved.')
        else:
            print('Check the running container and private settings before retrying. No customer data was restored.')
        raise
    print('Ivory Bridal monthly checkout configured. No subscription or charge was created by this command.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('price',nargs='?')
    p.add_argument('--diagnose',action='store_true',help='Check the running container without saving or restarting anything.')
    p.add_argument('--key-ending',help='Compare the four visible characters of a masked Dashboard key locally with --diagnose.')
    p.add_argument('--new-key',action='store_true',help='Prompt privately for a separate live restricted key for monthly billing.')
    p.add_argument('--verify-checkout',action='store_true',help='Create and immediately expire an unshared live Checkout Session before installing the new key.')
    p.add_argument('--tax',choices=['off','inclusive'])
    p.add_argument('--apply',action='store_true',help='Save the verified configuration and run the existing update procedure.')
    args=p.parse_args()
    try:
        if args.key_ending is not None and not args.diagnose:
            p.error('Use --key-ending only with --diagnose.')
        if args.diagnose:
            if args.apply or args.price or args.tax or args.new_key or args.verify_checkout:
                p.error('Use --diagnose on its own.')
            diagnose(args.key_ending)
        elif args.price and args.tax:
            configure(args.price,args.tax,args.apply,args.new_key,args.verify_checkout)
        else:
            p.error('Use --diagnose, or supply a price and --tax.')
    except (OSError,subprocess.SubprocessError,KeyError,ValueError):
        raise SystemExit('Connection check incomplete. Review the local app and Docker status before continuing.') from None
