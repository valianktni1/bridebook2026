"""Check an existing Ivory Bridal monthly price on the NAS. Never creates prices or customers."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP = 'bridebook2026-app'
COMPOSE = ['docker','compose','-p','bridebook2026','-f',str(ROOT/'compose.yaml')]
FIELDS = ('IVORY_BOUTIQUE_KEY','IVORY_BOUTIQUE_PRICE','IVORY_BOUTIQUE_TAX','IVORY_BOUTIQUE_LIVE')
PLATFORM = ('IVORY_STRIPE_KEY','IVORY_STRIPE_LIVE','IVORY_CONNECT_SECRET','IVORY_CONNECT_ACCOUNTS')
# This runs inside the existing container. Only a status message crosses stdout.
PROBE = """
import os, sys, time
from app import boutique_billing as b, store
price, tax, field, phase = sys.argv[1:]
key=os.environ.get(field,'')
if store.BASE!='https://bridebook.ivorydigital.uk' or not key.startswith(('rk_live_', 'sk_live_')):
    sys.exit('The live app or its server-side Stripe credential is unavailable.')
if field=='IVORY_STRIPE_KEY' and os.environ.get('IVORY_STRIPE_LIVE')!='enabled':
    sys.exit('The existing platform connection is not enabled.')
cfg=dict(key=key,price=price,live=True,tax=tax)
if phase=='after' and b.config()!=cfg:
    sys.exit('The running app did not load the selected checkout configuration.')
try:
    p=b.api(cfg, 'prices/'+price)
    b.validate_price(cfg,p)
    if not p.get('active') or p.get('lookup_key')!='ivory_bridal_monthly_gbp_20':
        sys.exit('This price is inactive or belongs to another plan.')
    b.api(cfg,'subscriptions',params={'price':price,'limit':1})
    b.api(cfg,'checkout/sessions',params={'created[gte]':int(time.time())+3600,'limit':1})
except Exception:
    sys.exit('Stripe read checks failed. Check the account, price and server key permissions.')
print('Verified the active Ivory Bridal GBP 20 monthly price and Stripe read access.')
"""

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

def planned(original, current, price, tax):
    if original.get('PUBLIC_URL')!='https://bridebook.ivorydigital.uk':
        raise SystemExit('Unexpected app URL. Check the production Compose file.')
    if any(current.get(k,'')!=original.get(k,'') for k in (*FIELDS,*PLATFORM)):
        raise SystemExit('Compose differs from the running payment settings. Check the Dockge project first.')
    source='IVORY_BOUTIQUE_KEY' if current.get('IVORY_BOUTIQUE_KEY') else 'IVORY_STRIPE_KEY'
    if not current.get(source,'').startswith(('rk_live_', 'sk_live_')):
        raise SystemExit('No live server key configured. Supply a restricted key in the private server environment.')
    desired=dict(zip(FIELDS,(current[source],price,tax,'enabled')))
    if any(current.get(k) and current[k]!=v for k,v in desired.items()):
        raise SystemExit('Existing billing settings differ. Leaving them unchanged.')
    return source,desired

def probe(price,tax,source,phase):
    result=subprocess.run(['docker','exec','-i',APP,'python','-',price,tax,source,phase],
                          input=PROBE,text=True,capture_output=True,timeout=45)
    if result.returncode:
        raise SystemExit('Unable to verify the live monthly price and required Stripe read access. Check the server settings.')
    print('Verified the active £20 GBP monthly price and Stripe read access.',flush=True)

def configure(price,tax,apply):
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
    original=compose_values()
    current=running()
    source,desired=planned(original,current,price,tax)
    probe(price,tax,source,'before')
    if all(current.get(k)==v for k,v in desired.items()):
        probe(price,tax,source,'after')
        print('Ivory Bridal already has these settings.')
        return
    if not apply:
        print('Read-only check complete. No billing settings changed.')
        return
    if os.geteuid()!=0:
        raise SystemExit('Run the update from the TrueNAS root shell.')
    if not (ROOT/'.dockerignore').is_file() or '.env' not in (ROOT/'.dockerignore').read_text().splitlines():
        raise SystemExit('The private .env must be excluded from the image.')
    if subprocess.run(['git','check-ignore','-q','.env'],cwd=ROOT).returncode:
        raise SystemExit('The private .env must be excluded from Git.')
    was_file=envfile.exists()
    before=envfile.read_bytes() if was_file else b''
    # Append only non-secret values or a reference to the existing server variable.
    lines=[]
    for k,v in desired.items():
        if current.get(k)==v:
            continue
        if k=='IVORY_BOUTIQUE_KEY':
            v='${IVORY_STRIPE_KEY}'
        lines.append(k+'='+v)
    draft=before+('\n# Ivory Bridal monthly checkout\n'+'\n'.join(lines)+'\n').encode()
    with tempfile.TemporaryDirectory(dir=ROOT,prefix='.env.') as folder:
        preview=Path(folder)/'candidate'
        preview.write_bytes(draft)
        preview.chmod(0o600)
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
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('price')
    p.add_argument('--tax',required=True,choices=['off','inclusive'])
    p.add_argument('--apply',action='store_true',help='Save the verified configuration and run the existing update procedure.')
    args=p.parse_args()
    try:
        configure(args.price,args.tax,args.apply)
    except (OSError,subprocess.SubprocessError,KeyError,ValueError):
        raise SystemExit('Connection check incomplete. Review the local app and Docker status before continuing.') from None
