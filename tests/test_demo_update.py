import os,shutil,subprocess
from pathlib import Path
import pytest

@pytest.mark.skipif(not shutil.which('node'),reason='Node is used in the separate leadwebsites container')
def test_demo_replacement_keeps_private_backup_and_existing_metadata(tmp_path):
 data=tmp_path/'public';demo=data/'appointmentdemo';demo.mkdir(parents=True)
 original=b'Original demonstration bytes';(demo/'index.html').write_bytes(original)
 metadata=b'{"name":"Existing appointments demo","created":"2026-12-09"}';(demo/'.demo.json').write_bytes(metadata)
 config=tmp_path/'private';config.mkdir();stats=b'{"views":12}';(config/'analytics.json').write_bytes(stats)
 html=b'<!doctype html><html><body>https://bridebook.ivorydigital.uk/signup mailto:sales@ivorydigital.uk'+b' '*100001+b'</body></html>'
 env={**os.environ,'DATA_DIR':str(data),'CONFIG_DIR':str(config)}
 script=Path(__file__).resolve().parents[1]/'scripts/update-sales-demo.mjs'
 def run(payload):return subprocess.run(['node',str(script)],input=payload,env=env,capture_output=True)
 result=run(html);assert result.returncode==0,result.stderr
 backups=list((config/'demo-revisions/appointmentdemo').glob('*/index.html'))
 assert len(backups)==1 and backups[0].read_bytes()==original
 assert demo.joinpath('index.html').read_bytes()==html
 assert demo.joinpath('.demo.json').read_bytes()==metadata
 assert config.joinpath('analytics.json').read_bytes()==stats
 assert run(html).returncode==0 and len(list((config/'demo-revisions/appointmentdemo').glob('*/index.html')))==1
 # The host replaces the first body close, including one in an inline script.
 broken=html.replace(b'<body>', b'<body><script>const end="</body>"</script>')
 assert run(broken).returncode!=0
 assert demo.joinpath('index.html').read_bytes()==html
 assert run(b'bad upload').returncode!=0 and demo.joinpath('index.html').read_bytes()==html

@pytest.mark.skipif(not shutil.which('node'),reason='Node is used in the separate leadwebsites container')
def test_publisher_works_without_copying_into_read_only_container(tmp_path):
 root=Path(__file__).resolve().parents[1]
 data=tmp_path/'public';demo=data/'appointmentdemo';demo.mkdir(parents=True)
 original=b'Existing demo';(demo/'index.html').write_bytes(original)
 config=tmp_path/'private';config.mkdir()
 binary=tmp_path/'bin';binary.mkdir()
 # Simulate Docker rejecting archive copies into the read-only rootfs. Execute
 # the actual Node command with the actual HTML stream against mounted datasets.
 docker=binary/'docker'
 docker.write_text('''#!/usr/bin/env python3
import os,sys
args=sys.argv[1:]
if args[0]=='inspect':sys.exit(0)
if args[0]=='exec' and args[1]=='bridebook2026-app':sys.exit(0)
if args[:5]==['exec','-w','/app','-i','leadwebsites'] and args[5:8]==['node','--input-type=module','-e']:
 os.execvp('node',args[5:])
sys.exit('Unsupported Docker operation: '+repr(args[:6]))
''')
 docker.chmod(0o755)
 result=subprocess.run(['bash',str(root/'scripts/publish-sales-demo.sh')],env={**os.environ,'PATH':str(binary)+os.pathsep+os.environ['PATH'],'DATA_DIR':str(data),'CONFIG_DIR':str(config),'LEADWEBSITES_CONTAINER':'leadwebsites'},capture_output=True)
 assert result.returncode==0,result.stderr
 published=(demo/'index.html').read_bytes()
 before,marker,rest=published.partition(b'<style id="boutique-studio-theme">')
 css,end,after=rest.partition(b'</style>')
 assert marker and end and b'#stage' in css and b'<' not in css
 source=(root/'sales-demo/index.html').read_bytes()
 assert published==source
 assert source.lower().count(b'</body>')==1
 injected=source.replace(b'</body>', b'<script src="/bridal-walkthrough/watch.js?v=1"></script></body>',1)
 code=injected.split(b'<script>',1)[1].split(b'</script>',1)[0]
 result=subprocess.run(['node','--check','-'],input=code,capture_output=True)
 assert result.returncode==0,result.stderr
 assert b'sfzcY-zxz0k' in source and b'www.youtube-nocookie.com/embed/' in source
 assert b"form-action 'none'" in source and b"connect-src 'none'" in source
 assert all(name not in source for name in (b'localStorage',b'sessionStorage',b'indexedDB',b'document.cookie'))
 backups=list((config/'demo-revisions/appointmentdemo').glob('*/index.html'))
 assert len(backups)==1 and backups[0].read_bytes()==original
