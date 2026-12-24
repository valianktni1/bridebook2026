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
    def read(url,**kwargs):
        path=url.split('/v1/')[1]
        calls.append(path)
        result=Mock(status_code=200)
        result.json.return_value=price if path.startswith('prices/') else {'object':'list'}
        return result
    monkeypatch.setattr(billing.requests,'get',read)
    if error:
        with pytest.raises(SystemExit):
            exec(m.PROBE,{})
        assert calls==['prices/price_example']
    else:
        exec(m.PROBE,{})
        assert calls==['prices/price_example','subscriptions','checkout/sessions']

@pytest.mark.parametrize('stage,code',[
    ('prices/price_example',401),('subscriptions',403),('checkout/sessions',403),
    ('prices/price_example',404),('prices/price_example',500),('subscriptions',400),
    ('checkout/sessions','timeout'),('prices/price_example','tls'),
    ('prices/price_example','version'),('prices/price_example','network'),
    ('active',None),('pending',None),('platform',None),('lookup',None)])
def test_read_only_diagnostics(monkeypatch,stage,code,capsys):
    from app import boutique_billing as billing,store
    m=helper()
    marker='not-for-output'
    key='rk_'+'live_'+marker
    monkeypatch.setattr(store,'BASE','https://bridebook.ivorydigital.uk')
    monkeypatch.setenv('IVORY_STRIPE_KEY',key)
    monkeypatch.setenv('IVORY_STRIPE_LIVE','enabled' if stage!='platform' else '')
    monkeypatch.setenv('IVORY_BOUTIQUE_KEY',key if stage!='pending' else '')
    monkeypatch.setenv('IVORY_BOUTIQUE_LIVE','enabled')
    monkeypatch.setenv('IVORY_BOUTIQUE_TAX','off')
    monkeypatch.setenv('IVORY_BOUTIQUE_PRICE','price_example')
    no_price=stage in ('pending','lookup')
    monkeypatch.setattr(sys,'argv',['-','' if no_price else 'price_example','off','IVORY_STRIPE_KEY','diagnose'])
    price=dict(id='price_example',billing_scheme='per_unit',livemode=True,active=True,unit_amount=2000,
               currency='gbp',lookup_key='ivory_bridal_monthly_gbp_20',
               recurring=dict(interval='month',interval_count=1,usage_type='licensed'))
    calls=[]
    def read(url,**kw):
        assert url.startswith('https://api.stripe.com/v1/')
        assert kw['allow_redirects'] is False and kw['headers']['Authorization']=='Bearer '+key
        path=url.split('/v1/')[1]
        calls.append(path)
        response=Mock(status_code=200)
        response.json.return_value={'object':'list','data':[price]}
        if path=='prices/price_example':
            response.json.return_value=price
        if path==stage:
            if code in ('timeout','tls','network'):
                raise {'timeout':billing.requests.Timeout,'tls':billing.requests.exceptions.SSLError,
                       'network':billing.requests.ConnectionError}[code](marker)
            response.status_code=code if isinstance(code,int) else 400
            response.json.return_value={'error':{'message':('Invalid API Version ' if code=='version' else '')+marker}}
        return response
    monkeypatch.setattr(billing.requests,'get',read)
    monkeypatch.setattr('socket.getaddrinfo',lambda *args:[])
    monkeypatch.setattr(billing.requests,'post',lambda *a,**k:pytest.fail('No writes'))
    try:
        exec(m.PROBE,{})
        exit_code=0
    except SystemExit as exc:
        exit_code=exc.code
    out=capsys.readouterr().out
    assert marker not in out
    proc=subprocess.CompletedProcess([],exit_code,out,marker)
    if stage in ('active','lookup'):
        m.check_result(proc)
        assert calls[-1]=='checkout/sessions'
    else:
        with pytest.raises(SystemExit) as e:
            m.check_result(proc)
        reason='http'+str(code) if isinstance(code,int) else code or stage
        assert '['+reason+']' in str(e.value) and marker not in str(e.value)
    if no_price:
        assert calls[0]=='prices'

def test_container_logs_are_never_forwarded():
    m=helper()
    for message in ('CHECK price private','CHECK secret http401','CHECK price http401 private','private'):
        with pytest.raises(SystemExit) as e:
            m.check_result(subprocess.CompletedProcess([],2,message,'private'))
        assert 'private' not in str(e.value)

def test_diagnostic_does_not_save_or_restart(nas):
    m,active,path=nas
    old=path.read_bytes()
    m.diagnose()
    m.probe.assert_called_once_with('','off','IVORY_STRIPE_KEY','diagnose')
    assert path.read_bytes()==old and not active['IVORY_BOUTIQUE_LIVE']


@pytest.mark.parametrize('dedicated,ending,expected',[
    (False,'ture','MATCH'),(True,'xYz9','MATCH'),(True,'ture','DIFFERENT')])
def test_compare_masked_key_only(nas,capsys,dedicated,ending,expected):
    m,active,path=nas
    field='IVORY_BOUTIQUE_KEY' if dedicated else 'IVORY_STRIPE_KEY'
    if dedicated:
        active[field]='rk_'+'live_'+'privateTestValuexYz9'
    before=path.read_bytes()
    m.diagnose(ending)
    out=capsys.readouterr().out
    assert expected in out and field in out
    assert active[field][-4:] not in out and 'privateTestValue' not in out
    m.probe.assert_called_once_with('','off',field,'diagnose')
    assert path.read_bytes()==before


@pytest.mark.parametrize('value',['long-and-private','', 'abc!', 'a\ntc'])
def test_malformed_ending_never_echoed(nas,value):
    m,active,path=nas
    with pytest.raises(SystemExit) as exc:
        m.diagnose(value)
    assert 'four visible' in str(exc.value)
    assert not value or value not in str(exc.value)
    m.probe.assert_not_called()


@pytest.mark.parametrize('phase,reason,label,expected_requests',[
    ('diagnose','Missing permission rak_plan_read','Prices read access',4),
    ('before','Missing permission plan_read','Prices read access',1),
    ('diagnose','Restricted IP address 192.0.2.3','access policy',1),
    ('diagnose','Request denied by access policy','access policy',1),
    ('diagnose','No permissions with this key','insufficient permissions',4),
    ('diagnose','Unexpected error','Reason unclear',4),
    ('diagnose',None,'No Stripe error message',1),
    ('diagnose','Requires product_read','Products read access',4)])
def test_forbidden_details_use_only_safe_tokens(monkeypatch,capsys,phase,reason,label,expected_requests):
    import time
    from app import boutique_billing as billing, store
    m=helper()
    marker='never-print-private-data'
    key='rk_'+'live_'+marker
    monkeypatch.setattr(store,'BASE','https://bridebook.ivorydigital.uk')
    monkeypatch.setenv('IVORY_STRIPE_KEY',key)
    monkeypatch.setenv('IVORY_STRIPE_LIVE','enabled')
    price='price_example' if phase=='before' else ''
    monkeypatch.setattr(sys,'argv',['-',price,'off','IVORY_STRIPE_KEY',phase])
    calls=[]
    def get(url,**kw):
        path=url.split('/v1/')[1]
        calls.append(path)
        assert kw['headers']['Authorization']=='Bearer '+key and kw['allow_redirects'] is False
        assert 'Stripe-Account' not in kw['headers']
        if not path.startswith('prices'):
            assert kw['params']['created[gte]']>time.time() and kw['params']['limit']==1
        response=Mock(status_code=403)
        response.headers={'Request-Id':'req_MockId123' if len(calls)==1 else 'req_invalid\n'+marker}
        if reason is None:
            response.json.side_effect=ValueError(marker)
        else:
            denied={'subscriptions':'rak_subscription_read','invoices':'invoice_read',
                    'checkout/sessions':'rak_checkout_session_read'}.get(path,reason)
            response.json.return_value={'error':{'message':denied+' '+key,'request_log_url':marker}}
        return response
    monkeypatch.setattr(billing.requests,'get',get)
    monkeypatch.setattr(billing.requests,'post',lambda *a,**k:pytest.fail('Unexpected POST'))
    with pytest.raises(SystemExit) as proc:
        exec(m.PROBE,{})
    assert proc.value.code==2
    out=capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        m.check_result(subprocess.CompletedProcess([],2,out,marker))
    message=str(exc.value)
    for hidden in (marker,'192.0.2.3','req_invalid',key):
        assert hidden not in out+message
    assert label in message and 'req_MockId123' in message
    assert len(calls)==expected_requests
    if expected_requests==4:
        assert calls==['prices','subscriptions','invoices','checkout/sessions']
        assert all(word in message for word in ['Subscriptions read','Invoices read','Checkout Sessions read'])


def test_invalid_report_rejected_in_full():
    m=helper()
    for extra in ['CHECK price http403 prices req_bad?private','CHECK price http403 private -',
                  'CHECK private http403 prices -','private']:
        result=subprocess.CompletedProcess([],2,'CHECK price http403 prices req_Example123\n'+extra,'private')
        with pytest.raises(SystemExit) as e:
            m.check_result(result)
        assert 'Container check did not complete' in str(e.value)
