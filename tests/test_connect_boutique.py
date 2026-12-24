"""Exercise the deployment helper without a NAS, customers, live credentials or Stripe calls."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

def helper():
    path=Path(__file__).resolve().parents[1]/'scripts'/'connect-boutique.py'
    spec=importlib.util.spec_from_file_location('connect_boutique',path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

@pytest.fixture
def nas(monkeypatch,tmp_path):
    m=helper()
    monkeypatch.setattr(m,'ROOT',tmp_path)
    for var in (*m.FIELDS,*m.PLATFORM):
        monkeypatch.delenv(var,raising=False)
    (tmp_path/'.dockerignore').write_text('.env\n.env.*\n')
    (tmp_path/'.env').write_text('MY_EXISTING_SETTING=keep\n')
    before={k:'' for k in (*m.FIELDS,*m.PLATFORM)}
    before.update(IVORY_STRIPE_KEY='rk_'+'live_'+'fixture',IVORY_STRIPE_LIVE='enabled',PUBLIC_URL='https://bridebook.ivorydigital.uk')
    active=before.copy()
    def config(extra=()):
        path=Path(extra[1]) if extra else tmp_path/'.env'
        cfg=before.copy()
        for line in path.read_text().splitlines():
            if line.startswith('IVORY_BOUTIQUE_'):
                k,v=line.split('=',1)
                cfg[k]=v.replace('${IVORY_STRIPE_KEY}',before['IVORY_STRIPE_KEY'])
        return cfg
    def run(args,**kwargs):
        if args[0]=='bash':
            active.update(config())
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(m,'capture',lambda cmd: '' if cmd[0]=='git' else 'bridebook2026')
    monkeypatch.setattr(m,'running',lambda:active.copy())
    monkeypatch.setattr(m,'compose_values',config)
    monkeypatch.setattr(m.os,'geteuid',lambda:0)
    monkeypatch.setattr(m.subprocess,'run',run)
    monkeypatch.setattr(m,'probe',Mock())
    return m,active,tmp_path/'.env'

def test_verify_then_apply_idempotent(nas,capsys):
    m,active,path=nas
    initial=path.read_text()
    m.configure('price_example','off',False)
    assert path.read_text()==initial
    assert active['IVORY_BOUTIQUE_LIVE']==''
    m.configure('price_example','off',True)
    assert active['IVORY_BOUTIQUE_PRICE']=='price_example'
    assert active['IVORY_BOUTIQUE_LIVE']=='enabled'
    assert active['IVORY_BOUTIQUE_KEY']==active['IVORY_STRIPE_KEY']
    assert path.read_text().startswith(initial)
    assert path.stat().st_mode & 0o777 == 0o600
    text=path.read_text()
    m.configure('price_example','off',True)
    assert text==path.read_text()
    assert active['IVORY_STRIPE_KEY'] not in text+capsys.readouterr().out

@pytest.mark.parametrize('mode',['changed','probe','wrong-deployment','update-failure','bad-price','unconfirmed-tax'])
def test_reject_or_preserve(nas,mode,monkeypatch):
    m,active,path=nas
    initial=path.read_text()
    if mode=='changed':
        active['IVORY_CONNECT_SECRET']='unrelated'
    elif mode=='probe':
        m.probe.side_effect=SystemExit(1)
    elif mode=='wrong-deployment':
        monkeypatch.setattr(m,'capture',lambda cmd: '' if cmd[0]=='git' else 'different')
    elif mode=='update-failure':
        run=m.subprocess.run
        def fail(args,**kw):
            if args[0]=='bash':
                raise subprocess.CalledProcessError(1,args)
            return run(args,**kw)
        monkeypatch.setattr(m.subprocess,'run',fail)
    with pytest.raises((SystemExit,subprocess.CalledProcessError)):
        m.configure('price_bad/other' if mode=='bad-price' else 'price_example','' if mode=='unconfirmed-tax' else 'off',True)
    assert path.read_text()==initial
    assert active['IVORY_BOUTIQUE_LIVE']==''

@pytest.mark.parametrize('error',[None,'currency','lookup_key','unit_amount','interval','active','livemode'])
def test_probe_read_only_and_validates_catalog(monkeypatch,error):
    from app import boutique_billing as billing,store
    m=helper()
    monkeypatch.setenv('IVORY_STRIPE_KEY','rk_'+'live_'+'fixture')
    monkeypatch.setenv('IVORY_STRIPE_LIVE','enabled')
    monkeypatch.setattr(store,'BASE','https://bridebook.ivorydigital.uk')
    monkeypatch.setattr(sys,'argv',['-','price_example','off','IVORY_STRIPE_KEY','before'])
    price=dict(id='price_example',billing_scheme='per_unit',livemode=True,active=True,unit_amount=2000,
               currency='gbp',lookup_key='ivory_bridal_monthly_gbp_20',
               recurring=dict(interval='month',interval_count=1,usage_type='licensed'))
    if error=='interval':
        price['recurring']['interval']='year'
    elif error:
        price[error]=False
    calls=[]
    def read(cfg,path,*,params=None):
        calls.append(path)
        return price
    monkeypatch.setattr(billing,'api',read)
    if error:
        with pytest.raises(SystemExit):
            exec(m.PROBE,{})
        assert calls==['prices/price_example']
    else:
        exec(m.PROBE,{})
        assert calls==['prices/price_example','subscriptions','checkout/sessions']
