"""Regression checks for public booking, the staff diary and cancellation offers."""
import asyncio
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qsl, urlsplit

from app import main, booking, journey, onboarding, payments, store, studio


def day(offset):
    return (booking.today() + timedelta(days=offset)).isoformat()


class BookingReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for module in (store, main, booking):
            change = patch.object(module, 'DATA', Path(temp.name))
            change.start()
            self.addCleanup(change.stop)
        store.init()
        with store.transaction() as db:
            hours = json.dumps([{**h, 'open': True} for h in booking.DEFAULT_HOURS])
            db.execute("INSERT INTO shops(id,name,slug,email,hours,created) VALUES ('s','Willow','willow','shop@example.invalid',?,?)", (hours, store.now()))
            for uid, name, role in [('a','Anna','owner'), ('b','Zoe','staff'), ('c','Holly Dale','bride')]:
                db.execute("INSERT INTO users(id,name,email,phone,shop_id,role,created) VALUES (?,?,?,'07700900123','s',?,?)", (uid,name,uid+'@example.invalid',role,store.now()))
            db.execute("INSERT INTO types(id,shop_id,name,duration,guests,colour) VALUES ('t','s','Bridal appointment',90,3,'rose')")
        self.data = dict(type_id='t', date=day(5), time='10:30', staff_id='a', room='1',
                         name='Holly Dale', email='c@example.invalid', phone='07700900123', guests='1')

    def request(self, uid='a', path='/shop/willow', **query):
        with store.connect() as db:
            user = db.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        state = SimpleNamespace(user=user, session={'csrf':'test'})
        return SimpleNamespace(state=state, query_params=query, client=SimpleNamespace(host='127.0.0.1'), url=SimpleNamespace(path=path))

    def post(self, handler, data, *args, uid='a'):
        with patch.object(main, 'form', AsyncMock(return_value=data)):
            return asyncio.run(handler(self.request(uid), *args))

    def book(self, **changes):
        with store.transaction() as db:
            shop = db.execute("SELECT * FROM shops WHERE id='s'").fetchone()
            return booking.create_booking(db, shop, {**self.data, **changes})

    def one(self, sql, *args):
        with store.connect() as db:
            return db.execute(sql, args).fetchone()

    def test_attendance_time_and_restore(self):
        ident = self.book()
        messages = "SELECT count(*) FROM outbox WHERE appointment_id=? AND status='queued'"
        count = self.one(messages, ident)[0]
        for action in ('attended', 'no-show'):
            with self.assertRaisesRegex(ValueError, 'started'):
                self.post(main.appointment_action, dict(id=ident, action=action))
        self.assertEqual(self.one(messages, ident)[0], count)
        with self.assertRaises(ValueError):
            self.book(email='another@example.invalid')
        with store.transaction() as db:
            db.execute("UPDATE appointments SET date=?,status='confirmed' WHERE id=?", (day(-1),ident))
        self.post(main.appointment_action, dict(id=ident, action='no-show'))
        self.post(main.appointment_action, dict(id=ident, action='correct-attendance', notify='on'))
        self.assertEqual(self.one('SELECT status FROM appointments WHERE id=?', ident)[0], 'confirmed')
        with self.assertRaises(ValueError):
            self.post(main.appointment_action, dict(id=ident, action='correct-attendance'))

    def test_move_uses_remaining_room(self):
        ident = self.book()
        self.book(date=day(6), staff_id='b', email='other@example.invalid')
        self.post(journey.move_visit, dict(date=day(6), time='10:30'), ident, uid='c')
        self.assertEqual(tuple(self.one('SELECT date,room FROM appointments WHERE id=?', ident)), (day(6),2))
        with self.assertRaises(ValueError):
            self.book(date=day(6), room='any', staff_id='any', email='third@example.invalid')

    def test_preferences_and_receipt(self):
        ident = self.book(phone='07700900456', comfort='Need step-free access')
        self.assertEqual(self.one("SELECT phone FROM users WHERE id='c'")[0], '07700900123')
        page = studio.workspace(self.request(tab='diary',visit=ident)).body
        self.assertIn(b'Need step-free access', page)
        self.assertIn(b'07700900456', page)
        self.assertIn(b'Need step-free access', studio.visit_brief(self.request(), ident).body)
        receipt = main.booking_receipt('willow', ident, None)
        query = dict(parse_qsl(urlsplit(receipt.headers['location']).query))
        page = main.booking_thanks(self.request(None, '/book/willow/thanks', **query), 'willow').body
        self.assertIn(b'10:30', page)
        self.assertNotIn(b'07700900456', page)
        query['visit'] = 'different'
        with self.assertRaises(ValueError):
            main.booking_thanks(self.request(None, **query), 'willow')

        with store.transaction() as db:
            db.execute("INSERT INTO users(id,name,email,role,created) VALUES ('admin','Admin','admin@example.invalid','admin',?)", (store.now(),))
        self.post(main.admin_user, dict(id='c', action='anonymise'), uid='admin')
        self.assertIsNone(self.one('SELECT details FROM visit_updates WHERE appointment_id=?', ident))

    def test_booking_receipt_follows_actual_status(self):
        for auto, message in [(0, b'Your request is with us.'), (1, b'Your visit is confirmed.')]:
            with store.transaction() as db:
                db.execute("UPDATE shops SET auto_confirm=?", (auto,))
            data = {**self.data, 'privacy':'on', 'date':day(4+auto)}
            response = self.post(main.public_submit, data, 'willow', uid=None)
            query = dict(parse_qsl(urlsplit(response.headers['location']).query))
            page = main.booking_thanks(self.request(None, '/book/willow/thanks', **query), 'willow').body
            self.assertIn(message, page)
            self.assertIn(b'12:00', page)

    def test_save_hours_and_advance(self):
        data = dict(name='Willow', email='shop@example.invalid', open0='on', from0='11:00',
                    to0='16:00', save_next='details', return_setup='details')
        result = self.post(main.shop_settings, data)
        self.assertIn('/onboarding?step=visits', result.headers['location'])
        with store.connect() as db:
            shop = db.execute('SELECT * FROM shops').fetchone()
            self.assertEqual(json.loads(shop['hours'])[0]['from'], '11:00')
            self.assertIn('details', onboarding.progress(db, shop)['done'])
        for step in onboarding.KEYS:
            page = asyncio.run(onboarding.page(self.request(step=step)))
            self.assertEqual(page.status_code, 200)
        self.assertIn(b'Review checks', studio.workspace(self.request()).body)

    def test_quiet_day_matches_setup_progress_and_role(self):
        def overview(uid='a'):
            return studio.workspace(self.request(uid)).body.decode()
        first = overview()
        self.assertIn('class="clear-diary"', first)
        self.assertIn('Your boutique', first)
        self.assertIn('Start setup', first)
        self.assertNotIn('class="studio-stats"', first)
        self.assertIn('id="help"', first)
        self.assertIn('/book/willow', first)
        with store.transaction() as db:
            store.put(db,'onboarding:s',{'done':['brand']})
        resumed = overview()
        self.assertIn('<h2>Your boutique</h2>', resumed)
        self.assertIn('Start setup', resumed)
        self.assertIn('0 of 3 steps reviewed', resumed)
        with store.transaction() as db:
            store.put(db,'onboarding:s',{'done':['brand','details']})
        self.assertEqual(overview().count('Continue setup'), 1)
        self.assertIn('1 of 3 steps reviewed', overview())
        self.assertIn('Review checks', resumed)
        staff = overview('b')
        self.assertIn('View booking form', staff)
        self.assertNotIn('Continue setup', staff)
        self.assertNotIn('/readiness', staff)
        with store.transaction() as db:
            store.put(db,'onboarding:s',{'done':onboarding.KEYS, 'complete':True})
        self.assertIn('Check your booking form', overview())
        self.assertNotIn('Continue setup', overview())

    def test_quiet_day_never_hides_work(self):
        def full():
            body = studio.workspace(self.request()).body.decode()
            self.assertNotIn('class="clear-diary"', body)
            self.assertIn('class="studio-stats"', body)
            self.assertIn('Needs attention', body)
            return body
        with patch.object(journey,'daily_actions',return_value=[dict(title='Call back',detail='Today',url='/')]):
            self.assertIn('Call back', full())
        with store.transaction() as db:
            db.execute("INSERT INTO waitlist(id,shop_id,user_id,created,type_id) VALUES('w','s','c',?,'t')", (store.now(),))
        self.assertIn('On the cancellation list', full())
        with store.transaction() as db:
            db.execute('DELETE FROM waitlist')
        ident = self.book(date=day(5))
        for status in ['confirmed', 'requested']:
            with store.transaction() as db:
                db.execute("UPDATE appointments SET status=? WHERE id=?", (status,ident))
            self.assertIn('visit='+ident,full())

    def test_setup_header_and_scoped_controls(self):
        body = asyncio.run(onboarding.page(self.request(step='brand'))).body.decode()
        self.assertIn('setup-stage', body)
        self.assertIn('data-brand-preview', body)
        self.assertEqual(body.count('data-brand-preset='), 6)
        self.assertEqual(body.count('aria-current="step"'), 1)
        self.assertIn('form="keep-look"', body)
        self.assertLess(body.index('Finish later'),body.index('data-brand-form'))
        self.assertLess(body.index('data-brand-form'),body.index('Copy your team sign-in link'))
        self.assertNotIn('boutique-start.css', studio.workspace(self.request(tab='diary')).body.decode())

    def test_search_and_all_pending(self):
        for q in ('Holly', 'c@example.invalid'):
            result = studio.workspace(self.request(tab='diary', q=q)).body
            self.assertIn(b'for_bride=c', result)
            self.assertIn(b'Holly Dale', result)
        for offset in range(1, 26, 3):
            ident = self.book(date=day(offset))
        agenda = studio.workspace(self.request(tab='diary', view='agenda', scope='all', status='requested')).body
        self.assertIn(ident.encode(), agenda)
        result = studio.public_availability(self.request(None, type_id='t', date=day(6), next='1'), 'willow')
        self.assertEqual([r['date'] for r in result['dates']], [day(7),day(8),day(9)])
        self.assertIn(b'Bridal appointment', main.public_booking(self.request(None, '/book/willow'), 'willow').body)

    def test_next_visit_skips_pending_requests_and_cancellations(self):
        pending = self.book(date=day(2))
        confirmed = self.book(date=day(3))
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='requested' WHERE id=?", (pending,))
            db.execute("UPDATE appointments SET status='confirmed' WHERE id=?", (confirmed,))
        body = studio.workspace(self.request()).body.decode()
        card = body.split('class="next-visit"', 1)[1].split('</a>', 1)[0]
        self.assertIn('visit='+confirmed, card)
        self.assertNotIn('visit='+pending, card)
        requests = body.split('id="pending-requests"',1)[1].split('</section>',1)[0]
        self.assertIn('visit='+pending, requests)
        self.assertIn(main.env.filters['display_date'](day(2), '%a %-d %b'), requests)
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (confirmed,))
        self.assertIn(b'No confirmed visits coming up', studio.workspace(self.request()).body)

    def test_day_and_phone_agenda_preserve_date_and_filters(self):
        ident = self.book(date=day(2))
        later = self.book(date=day(3))
        for view in ({}, {'view':'agenda'}, {'view':'day'}):
            body = studio.workspace(self.request(tab='diary', date=day(2), staff='a', room='1', **view)).body.decode()
            content = body.split('class="diary-main"',1)[1].split('id="diary-filters"',1)[0]
            self.assertIn('visit='+ident, content)
            self.assertNotIn('visit='+later, content)
            self.assertIn('staff=a', content)
            self.assertIn('room=1', content)
            self.assertIn('date='+day(3), content)
            if not view:
                self.assertIn('class="agenda-list"',content)
                self.assertIn('class="calendar-event',content)
        body = studio.workspace(self.request(tab='diary', date=day(2), staff='b', view='agenda')).body.decode()
        self.assertIn('No appointments', body)

    def test_visit_actions_and_finish_time(self):
        ident = self.book()
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='requested' WHERE id=?", (ident,))
        page = studio.workspace(self.request(tab='diary', visit=ident)).body.decode()
        detail = page.split('id="visit-details"',1)[1].split('</dialog>',1)[0]
        self.assertIn('10:30 – 12:00',detail)
        self.assertIn('Confirm visit &amp; email Holly',detail)
        self.assertIn('name="action" value="confirmed"',detail)
        self.assertIn('tabindex="-1" autofocus',detail)
        self.assertLess(detail.index('10:30'),detail.index('class="prep-fold"'))

    def test_upfront_fee_and_confirmation_terms(self):
        rules = dict(fee='all',flat=2500,method='offline',terms='Credit on purchase',credit=True)
        with store.transaction() as db:
            db.execute("INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage) VALUES('x','s','test','a@example.invalid','email','advanced',?,'Inventory enabled')", (store.now(),))
            store.put(db, 'advanced-guide:x', dict(enabled_payments=True,published=rules))
        page = main.public_booking(self.request(None, '/book/willow'), 'willow').body.decode()
        first = page.split('data-booking-step>',1)[1].split('</section>',1)[0]
        self.assertIn('Credit on purchase',first)
        self.assertIn('£25.00',first)
        self.assertIn('class="time-buttons"',first)
        self.assertIn('name="accept_fee"',page)
        self.assertIn(payments.quote(rules, 't'),page)


    def offer(self):
        ident = self.book(email='cancelled@example.invalid')
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (ident,))
            db.execute("INSERT INTO waitlist(id,shop_id,user_id,created,type_id) VALUES('w','s','c',?,'t')", (store.now(),))
            db.execute("INSERT INTO waitlist_offers VALUES('offer','s','w',?,?,?,'offered')", (ident,store.now(),store.now()+7200))

    def accept(self, **changes):
        return self.post(journey.accept_offer, dict(id='offer', **changes), uid='c')

    def test_paid_invitation_rechecks_price_and_charges_once(self):
        self.offer()
        rules = dict(fee='all',flat=2500,method='offline',terms='Booking fee',credit=False)
        with store.transaction() as db:
            db.execute("INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage) VALUES('x','s','test','a@example.invalid','email','advanced',?,'Inventory enabled')", (store.now(),))
            store.put(db, 'advanced-guide:x', dict(enabled_payments=True,published=rules))
        quote = payments.quote(rules, 't')
        self.assertIn(quote.encode(), main.bride_page(self.request('c','/bride')).body)
        with self.assertRaises(ValueError):
            self.accept(quote_t='old',accept_fee='yes')
        with self.assertRaises(ValueError):
            self.accept(quote_t=quote)
        self.assertEqual(self.one('SELECT status FROM waitlist_offers')[0], 'offered')
        response = self.accept(quote_t=quote,accept_fee='yes')
        self.assertIn('/book/willow/thanks?', response.headers['location'])
        with self.assertRaises(ValueError):
            self.accept(quote_t=quote,accept_fee='yes')
        self.assertEqual(tuple(self.one('SELECT count(*),sum(amount) FROM booking_fees')), (1,2500))

    def test_online_invitation_goes_to_payment(self):
        self.offer()
        rules = dict(fee='all', flat=2000, method='online', terms='Booking fee', credit=True)
        with store.transaction() as db:
            db.execute("INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage) VALUES('x','s','test','a@example.invalid','email','advanced',?,'Inventory enabled')", (store.now(),))
            store.put(db, 'advanced-guide:x', dict(enabled_payments=True,published=rules))
        with patch('app.checkout.account', return_value='acct_test'):
            response = self.accept(quote_t=payments.quote(rules, 't'), accept_fee='yes')
        query = dict(parse_qsl(urlsplit(response.headers['location']).query))
        self.assertEqual(query['checkout'], self.one('SELECT token FROM booking_fees')[0])
        page = main.booking_thanks(self.request('c', '/book/willow/thanks', **query), 'willow')
        self.assertIn(('/pay/'+query['checkout']).encode(), page.body)

    def test_expired_taken_and_free_invitations(self):
        self.offer()
        with store.transaction() as db:
            db.execute("UPDATE waitlist_offers SET expires=0")
        with self.assertRaises(ValueError):
            self.accept()
        with store.transaction() as db:
            db.execute("UPDATE waitlist_offers SET expires=?", (store.now()+7200,))
        self.book(email='first@example.invalid')
        self.book(email='second@example.invalid',staff_id='b',room='2')
        with self.assertRaises(ValueError):
            self.accept()
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='cancelled'")
        self.assertEqual(self.accept().status_code, 303)
        self.assertEqual(self.one("SELECT count(*) FROM booking_fees")[0], 0)
