import os,shutil,subprocess
from pathlib import Path
import pytest

@pytest.mark.skipif(not shutil.which('node'),reason='Node is used in the separate leadwebsites container')
def test_demo_replacement_keeps_private_backup_and_existing_metadata(tmp_path):
 data=tmp_path/'public';demo=data/'appointmentdemo';demo.mkdir(parents=True)
 original=b'Original demonstration bytes';(demo/'index.html').write_bytes(original)
 metadata=b'{"name":"Existing appointments demo","created":"2026-12-09"}';(demo/'.demo.json').write_bytes(metadata)
 config=tmp_path/'private';config.mkdir();stats=b'{"views":12}';(config/'analytics.json').write_bytes(stats)
 html=b'<!doctype html><html><body>Talk to Mark'+b' '*100001+b'</body></html>'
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
 assert run(b'bad upload').returncode!=0 and demo.joinpath('index.html').read_bytes()==html
