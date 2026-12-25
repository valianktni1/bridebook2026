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


def fake_key():
    return 'rk_'+'live_'+'localBillingTestValueOnly'


@pytest.mark.parametrize('apply,write_check',[(False,False),(True,False),(True,True)])
def test_separate_key_is_kept_private_and_never_replaces_connect(nas,monkeypatch,capsys,apply,write_check):
    m,active,path=nas
    old=active.copy()
    before=path.read_bytes()
    prompt=Mock(return_value=fake_key())
    monkeypatch.setattr(m,'read_restricted_key',prompt)
    m.configure('price_example','off',apply,new_key=True,verify_checkout=write_check)
    assert m.probe.call_args_list[0].args==('price_example','off','IVORY_BOUTIQUE_KEY','preflight')
    assert m.probe.call_args_list[1].args==('price_example','off','IVORY_BOUTIQUE_KEY',
                                            'verify-checkout' if write_check else 'candidate',fake_key())
    assert all(active[k]==old[k] for k in m.PLATFORM)
    if apply:
        assert active['IVORY_BOUTIQUE_KEY']==fake_key()
        assert active['IVORY_BOUTIQUE_TAX']=='off' and active['IVORY_BOUTIQUE_LIVE']=='enabled'
        assert path.stat().st_mode & 0o777==0o600
        assert path.read_bytes().startswith(before) and path.read_text().count(fake_key())==1
        assert m.probe.call_args.args==('price_example','off','IVORY_BOUTIQUE_KEY','after')
        saved=path.read_bytes()
        with pytest.raises(SystemExit,match='already exists'):
            m.configure('price_example','off',True,new_key=True,verify_checkout=True)
        assert path.read_bytes()==saved
    else:
        assert active==old and path.read_bytes()==before
    prompt.assert_called_once_with()
    out=capsys.readouterr()
    assert fake_key() not in out.out+out.err


@pytest.mark.parametrize('failure',['same-key','permission','deny-git','wrong-user','rollback','late-change','flags'])
def test_separate_key_fails_closed(nas,monkeypatch,capsys,failure):
    m,active,path=nas
    old=active.copy()
    before=path.read_bytes()
    prompt=Mock(return_value=active['IVORY_STRIPE_KEY'] if failure=='same-key' else fake_key())
    monkeypatch.setattr(m,'read_restricted_key',prompt)
    original=m.subprocess.run
    def run(cmd,**kwargs):
        if (failure,cmd[0])==('deny-git','git'):
            return subprocess.CompletedProcess(cmd,1)
        if (failure,cmd[0])==('rollback','bash'):
            raise subprocess.CalledProcessError(1,cmd)
        return original(cmd,**kwargs)
    monkeypatch.setattr(m.subprocess,'run',run)
    if failure=='wrong-user':
        monkeypatch.setattr(m.os,'geteuid',lambda:1)
    if failure=='permission':
        m.probe.side_effect=[None,SystemExit('Checkout Sessions write access denied')]
    if failure=='late-change':
        m.probe.side_effect=lambda *a:path.write_bytes(before+b'OTHER_SETTING=true\n')
    with pytest.raises((SystemExit,subprocess.CalledProcessError)) as exc:
        m.configure('price_example','off',failure!='flags',new_key=True,verify_checkout=True)
    if failure in ('deny-git','wrong-user','flags'):
        prompt.assert_not_called()
    assert active==old and path.read_bytes()==before+(b'OTHER_SETTING=true\n' if failure=='late-change' else b'')
    out=capsys.readouterr()
    assert fake_key() not in str(exc.value)+out.out+out.err


@pytest.mark.parametrize('value',['', 'sk_'+'live_'+'a'*40, 'rk_'+'test_'+'a'*30,
                                  'rk_'+'live_'+'a'*30+'\nINJECT=1', 'rk_'+'live_'+'a'*30+'$x', 'masked'])
def test_full_access_test_or_unsafe_key_rejected(monkeypatch,value):
    m=helper()
    for stream in [m.sys.stdin,m.sys.stderr]:
        monkeypatch.setattr(stream,'isatty',lambda:True)
    monkeypatch.setattr(m.getpass,'getpass',lambda *_:value)
    with pytest.raises(SystemExit,match='restricted key') as exc:
        m.read_restricted_key()
    assert not value or value not in str(exc.value)


def test_prompt_rejects_echo_fallback_and_non_terminals(monkeypatch):
    import warnings
    m=helper()
    def fallback(*args):
        warnings.warn('echoing input',m.getpass.GetPassWarning)
        pytest.fail('Echoing fallback must never run')
    monkeypatch.setattr(m.getpass,'getpass',fallback)
    monkeypatch.setattr(m.sys.stdin,'isatty',lambda:False)
    with pytest.raises(SystemExit,match='interactive'):
        m.read_restricted_key()
    for stream in [m.sys.stdin,m.sys.stderr]:
        monkeypatch.setattr(stream,'isatty',lambda:True)
    with pytest.raises(SystemExit,match='Secure input'):
        m.read_restricted_key()


def test_candidate_only_in_stdin(monkeypatch,capsys):
    m=helper()
    def run(cmd,**kwargs):
        assert kwargs.pop('input')==m.PROBE.encode()+fake_key().encode()+b'\n'
        assert fake_key() not in repr(cmd)+repr(kwargs) and m.PROBE not in cmd
        assert cmd[:6]==['docker','exec','-i',m.APP,'python','-c']
        assert len(cmd[6])<100 and '\n' not in cmd[6]
        assert kwargs['capture_output']
        return subprocess.CompletedProcess(cmd,0,b'CHECK verified ok',fake_key().encode())
    monkeypatch.setattr(m.subprocess,'run',run)
    m.probe('price_example','off','IVORY_BOUTIQUE_KEY','candidate',fake_key())
    out=capsys.readouterr()
    assert fake_key() not in out.out+out.err


@pytest.mark.parametrize('case',['reads-only','ok','retry','invoices','wrong-price','forbidden',
                                'old-image','after','old-after','conflict','bad-param','private-param',
                                'prior-card-fix','missing-after','managed-on','managed-rejection',
                                'wrong-ref','expiry-failed','expiry-unconfirmed','unreachable','bad-url'])
def test_isolated_checkout_can_only_expire_its_own_session(monkeypatch,capsys,case):
    import io
    from app import boutique_billing as billing,store
    m=helper()
    key=fake_key()
    sid='cs_live_'+'PrivateFixtureSession'
    monkeypatch.setattr(store,'BASE','https://bridebook.ivorydigital.uk')
    monkeypatch.setenv('IVORY_STRIPE_KEY','never-use-the-appointment-key')
    monkeypatch.setattr(sys,'stdin',io.StringIO(key))
    phase='candidate' if case=='reads-only' else 'verify-checkout'
    if case in ('after','old-after','missing-after'):
        phase='after'
        for field,value in zip(m.FIELDS,(key,'price_example','off','enabled')):
            monkeypatch.setenv(field,value)
    if case in ('old-image','old-after','conflict','prior-card-fix','missing-after','managed-on'):
        original=billing.checkout_data
        def previous(*args):
            values=original(*args)
            values.pop('managed_payments[enabled]')
            if case in ('old-image','old-after','conflict'):
                values['payment_method_types[0]']=values.pop('allowed_payment_method_types[0]')
            if case=='managed-on':
                values['managed_payments[enabled]']='true'
            if case=='conflict':
                values['allowed_payment_method_types[0]']='link'
            return values
        monkeypatch.setattr(billing,'checkout_data',previous)
    monkeypatch.setattr(sys,'argv',['-c','price_example','off','IVORY_BOUTIQUE_KEY',phase])
    reads=[]
    writes=[]
    def check_headers(kwargs):
        assert kwargs['headers']['Authorization']=='Bearer '+key
        assert kwargs['headers']['Stripe-Version']=='2026-12-16.endive'
        assert 'Stripe-Account' not in kwargs['headers']
        assert kwargs['allow_redirects'] is False
    def get(url,**kwargs):
        check_headers(kwargs)
        reads.append(url.split('/v1/')[1])
        reply=Mock(status_code=200,headers={})
        reply.json.return_value={'object':'list','data':[]}
        if reads[-1]=='prices/price_example':
            reply.json.return_value=dict(id='price_example',billing_scheme='per_unit',livemode=True,active=True,
               unit_amount=2200 if case=='wrong-price' else 2000,currency='gbp',lookup_key='ivory_bridal_monthly_gbp_20',
               recurring=dict(interval='month',interval_count=1,usage_type='licensed'))
        if case=='invoices' and reads[-1]=='invoices':
            reply.status_code=403
            reply.json.return_value={'error':{'message':'Missing invoice_read '+key}}
        return reply
    def post(url,**kwargs):
        check_headers(kwargs)
        writes.append((url,kwargs['headers']['Idempotency-Key'],kwargs['data']))
        root='https://api.stripe.com/v1/checkout/sessions'
        reply=Mock(status_code=200,headers={})
        if url==root:
            data=kwargs['data']
            assert data['mode']=='subscription' and data['line_items[0][price]']=='price_example'
            assert {k:v for k,v in data.items() if 'payment_method_types' in k}=={'allowed_payment_method_types[0]':'card'}
            assert data['automatic_tax[enabled]']=='false' and data['subscription_data[proration_behavior]']=='none'
            assert data['managed_payments[enabled]']=='false'
            assert '£20 a month' in data['custom_text[submit][message]']
            assert data['success_url']==data['cancel_url']=='https://bridebook.ivorydigital.uk/login'
            assert not set(data).intersection({'customer','customer_email','payment_method'})
            if case=='unreachable' or (case=='retry' and len(writes)==1):
                raise billing.requests.Timeout(key)
            if case=='forbidden':
                reply.status_code=403
                reply.json.return_value={'error':{'message':'missing rak_checkout_session_write '+key}}
                return reply
            if case in ('bad-param','private-param'):
                reply.status_code=400
                reply.headers={'Request-Id':'req_123456789' if case=='bad-param' else key}
                param='subscription_data[billing_cycle_anchor]' if case=='bad-param' else key
                reply.json.return_value={'error':{'message':key,'param':param}}
                return reply
            if case=='managed-rejection':
                reply.status_code=400
                reply.json.return_value={'error':{'message':'custom_text cannot be used with Managed Payments '+key}}
                return reply
            reply.json.return_value={'id':sid,'mode':'subscription','status':'open','livemode':True,
               'url':'bad' if case=='bad-url' else 'https://checkout.stripe.com/c/pay/'+sid,
               'client_reference_id':'different' if case=='wrong-ref' else data['client_reference_id']}
        else:
            assert url==root+'/'+sid+'/expire' and kwargs['data']=={}
            assert writes[0][1]!=writes[-1][1]
            if case=='expiry-failed':
                reply.status_code=500
            reply.json.return_value={'status':'open' if case=='expiry-unconfirmed' else 'expired','id':sid}
        return reply
    monkeypatch.setattr(billing.requests,'get',get)
    monkeypatch.setattr(billing.requests,'post',post)
    try:
        exec(m.PROBE,{})
        status=0
    except SystemExit as exc:
        status=exc.code
    out=capsys.readouterr().out
    proc=subprocess.CompletedProcess([],status,out,key)
    if case in ('ok','retry','reads-only','old-image','prior-card-fix','after'):
        m.check_result(proc)
        expected=['prices/price_example','subscriptions','invoices','checkout/sessions']
        if case=='after':
            expected.remove('invoices')
        assert reads==expected
    else:
        with pytest.raises(SystemExit) as exc:
            m.check_result(proc)
        out+=str(exc.value)
        if case=='forbidden':
            assert 'Checkout Sessions Write' in out
        if case in ('old-after','conflict','missing-after','managed-on'):
            assert '[release]' in out
        if case=='managed-rejection':
            assert '[http400]' in out and 'managed_payments' in out
        if case=='bad-param':
            assert '[http400]' in out and 'subscription_data' in out and 'req_123456789' in out
        if case=='private-param':
            assert '[http400]' in out and 'Stripe request' not in out
    assert key not in out and sid not in out
    if case in ('reads-only','wrong-price','invoices','after','old-after','conflict','missing-after','managed-on'):
        assert not writes
    elif case in ('forbidden','wrong-ref','bad-param','private-param','managed-rejection'):
        assert len(writes)==1
    elif case in ('unreachable','retry'):
        assert writes[0]==writes[1] and len(writes)==(2 if case=='unreachable' else 3)
    else:
        assert len(writes)==2 and writes[-1][0].endswith('/expire')


def test_failed_startup_never_prompts_or_saves(nas,monkeypatch):
    m,active,path=nas
    old=path.read_bytes()
    prompt=Mock()
    monkeypatch.setattr(m,'read_restricted_key',prompt)
    m.probe.side_effect=SystemExit('preflight error')
    with pytest.raises(SystemExit,match='preflight error'):
        m.configure('price_example','off',True,new_key=True,verify_checkout=True)
    prompt.assert_not_called()
    assert not active['IVORY_BOUTIQUE_KEY'] and path.read_bytes()==old


@pytest.mark.parametrize('out,err,status,reason',[
    ('CHECK verified ok','',0,'unexpected response'),
    ('CHECK preflight ready','',1,'unexpected response'),
    ('CHECK price http403\nCHECK preflight ready','',0,'unexpected response'),
    ('','OCI runtime exec failed',126,'container launch failed'),
    ('','is not running',1,'app stopped'),
    ('','SyntaxError',1,'Python syntax error')])
def test_launch_details_are_sanitised(out,err,status,reason):
    m=helper()
    proc=subprocess.CompletedProcess([],status,out,err+' '+fake_key())
    with pytest.raises(SystemExit) as exc:
        m.check_result(proc,'preflight')
    shown=str(exc.value)
    assert reason in shown and 'before key entry' in shown and fake_key() not in shown


@pytest.mark.parametrize('phase',['preflight','candidate','verify-checkout'])
def test_real_interpreter_receives_program_and_data_separately(tmp_path,monkeypatch,capsys,phase):
    """Run the actual Python command and pipe, substituting only Docker and Stripe."""
    import os
    m=helper()
    (tmp_path/'requests.py').write_text("""
from types import SimpleNamespace
import os

def response(obj):
    return SimpleNamespace(status_code=200,json=lambda:obj)

def get(url,headers,**kwargs):
    assert headers['Authorization']=='Bearer rk_'+'live_'+'localBillingTestValueOnly'
    if url.endswith('/prices/price_example'):
        return response(dict(id='price_example',billing_scheme='per_unit',livemode=True,
           active=True,unit_amount=2000,currency='gbp',lookup_key='ivory_bridal_monthly_gbp_20',
           recurring=dict(interval='month',interval_count=1,usage_type='licensed')))
    return response({'object':'list','data':[]})

def post(url,data,**kwargs):
    assert os.environ['CHECK_PHASE']=='verify-checkout'
    sid='cs_live_FixtureOnly'
    if url.endswith('/sessions'):
        assert data['allowed_payment_method_types[0]']=='card' and 'payment_method_types[0]' not in data
        assert data['managed_payments[enabled]']=='false'
        return response({'id':sid,'mode':'subscription','livemode':True,'status':'open',
            'client_reference_id':data['client_reference_id'],'url':'https://checkout.stripe.com/example'})
    assert url.endswith('/'+sid+'/expire')
    return response({'id':sid,'status':'expired'})
""")
    actual=subprocess.run
    def execute(cmd,**kwargs):
        assert cmd[:5]==['docker','exec','-i',m.APP,'python']
        assert all(len(arg)<120 and '\n' not in arg and fake_key() not in arg for arg in cmd)
        env=dict(os.environ,DATA_DIR=str(tmp_path),PYTHONPATH=str(m.ROOT),
                 PUBLIC_URL='https://bridebook.ivorydigital.uk',CHECK_PHASE=phase)
        return actual([sys.executable,*cmd[5:]],cwd=tmp_path,env=env,**kwargs)
    monkeypatch.setattr(m.subprocess,'run',execute)
    m.probe('price_example','off','IVORY_BOUTIQUE_KEY',phase,None if phase=='preflight' else fake_key())
    out=capsys.readouterr().out
    assert fake_key() not in out
    assert ('hidden input check passed' in out)==(phase=='preflight')
    assert ('created and expired' in out)==(phase=='verify-checkout')
