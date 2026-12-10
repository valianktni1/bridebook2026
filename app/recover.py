"""Local-only account recovery; never exposes a network recovery endpoint."""
import sys
from .store import *
def main():
 if not sys.stdin.isatty():raise SystemExit('Use an interactive local terminal: docker exec -it bridebook2026-app python -m app.recover')
 with transaction() as c:
  u=c.execute("SELECT * FROM users WHERE email=? AND role='admin'",(ADMIN,)).fetchone()
  if not u:raise SystemExit('First-time setup is unfinished. Use the setup key instead.')
  raw=secrets.token_urlsafe(32);c.execute('DELETE FROM tokens WHERE user_id=?',(u['id'],));c.execute('INSERT INTO tokens VALUES(?,?,?)',(digest(raw),u['id'],now()+3600));c.execute('DELETE FROM sessions WHERE user_id=?',(u['id'],));audit(c,u,'Local administrator recovery link generated')
 print('Private one-use recovery link (expires in one hour):\n'+BASE+'/activate?token='+raw)
if __name__=='__main__':main()
