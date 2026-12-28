"""Password recovery and read-only platform support information."""
from . import store

SUBJECT = 'Reset your Ivory Bridal password'
WINDOW = 15 * 60
ATTEMPTS = 10


def recipient(c, token):
    """A GET never spends the link. Call again under the save transaction."""
    if not isinstance(token, str) or not token or len(token) > 128:
        return None
    return c.execute("""
        SELECT u.* FROM tokens t JOIN users u ON u.id=t.user_id
        LEFT JOIN shops s ON s.id=u.shop_id
        WHERE t.token=? AND t.expires>? AND u.active=1
          AND (u.role='admin' OR (s.active=1 AND NOT EXISTS
              (SELECT 1 FROM admin_bin WHERE shop=s.id)))
        """, (store.digest(token), store.now())).fetchone()


def send_reset(c, user):
    shop = c.execute('SELECT name FROM shops WHERE id=?',(user['shop_id'],)).fetchone()
    account = 'your Ivory Bridal account'
    if shop:
        account = ('your bridal account at ' if user['role']=='bride' else 'your team account at ') + shop['name']
    elif user['role']=='admin':
        account = 'your Ivory Bridal administrator account'
    link = store.invite(c, user)
    body = (f"Use the link below to choose a new password for {account}.\n\n"
            "Only the newest email for this account works. The link works once and expires in seven days.\n\n"
            f"{link}\n\n"
            "Choose at least 12 characters and select Save my password. "
            "Once you see “Password saved”, sign in using your new password.\n\n"
            "If you didn’t request this, ignore this email. Please keep the link private.\n\nIvory Digital")
    store.queue(c,user['email'],SUBJECT,body,user['shop_id'],user['id'],category='account')


def diagnostics(c):
    """One row per person. No form data, reset links, session IDs or IPs."""
    recent = c.execute("""
        WITH events AS (
          SELECT actor,MAX(CASE WHEN action='Signed in' THEN created END) AS signed,
            MAX(CASE WHEN action IN ('Password set using single-use link',
              'Changed password and revoked sessions') THEN created END) AS changed
          FROM audit GROUP BY actor
        ), messages AS (
          SELECT user_id,created,status,ROW_NUMBER() OVER (
            PARTITION BY user_id ORDER BY created DESC,rowid DESC) AS n
          FROM outbox WHERE category='account' AND subject IN (?, ?, ?)
        )
        SELECT u.id,e.signed,e.changed,m.created AS mailed,m.status AS delivery,
          l.count AS attempts,l.reset AS until_time,s.active AS enabled,t.expires AS link_until
        FROM users u LEFT JOIN shops s ON u.shop_id=s.id
          LEFT JOIN (SELECT user_id,MAX(expires) AS expires FROM tokens WHERE expires>? GROUP BY user_id) t ON t.user_id=u.id
          LEFT JOIN events e ON e.actor=u.id
          LEFT JOIN messages m ON m.user_id=u.id AND m.n=1
          LEFT JOIN limits l ON l.key='login:'||u.email AND l.reset>=?
        WHERE u.role IN ('staff','owner','admin')
        """,(SUBJECT,'Set your Bridebook password','Choose your Bridebook password',store.now(),store.now()))
    return {r['id']:dict(r,locked=(r['attempts'] or 0)>=ATTEMPTS) for r in recent}
