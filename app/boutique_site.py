"""Read a boutique's public site for editable suggestions. No account changes."""
import base64
from html.parser import HTMLParser
import io
import json
import re
import time
from urllib.parse import unquote, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
import warnings

from PIL import Image, ImageOps
from . import collection_import as importer
from http.client import HTTPException as FetchError
from .booking import email

DAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
DAY = r'(?:mo(?:n(?:day)?)?|tu(?:e(?:s(?:day)?)?)?|we(?:d(?:nesday)?)?|th(?:u(?:rs?(?:day)?)?)?|fr(?:i(?:day)?)?|sa(?:t(?:urday)?)?|su(?:n(?:day)?)?)'
CLOCK = r'\d{1,2}(?:[.:]\d\d)?\s*(?:am|pm)?'
SCHEDULE = re.compile(
    rf'\b({DAY}(?:\s*(?:-|to|,|&|and)\s*{DAY})*)\b\s*[:\-]?\s*'
    rf'(?:(closed)\b|({CLOCK})\s*(?:-|to)\s*({CLOCK})(?!\w))', re.I)
MAIL = re.compile(r'[\w.+-]{1,64}@[\w.-]{1,120}\.[a-zA-Z]{2,20}\b')
PHONE = re.compile(r'(?<!\d)(?:\+44\s*(?:\(0\))?\s*|0)[12738](?:[\s().-]*\d){8,9}(?!\d)')
POSTCODE = re.compile(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', re.I)
COLOUR = re.compile(r'--(?:brand(?:-colou?r)?|primary(?:-colou?r)?|e-global-color-primary|accent(?:-colou?r)?)\s*:\s*(#[0-9a-f]{6})\b', re.I)


def plain(value, length=250):
    if not isinstance(value, str):
        return ''
    return ' '.join(importer.clean(value[:2000], length).split())


def clock(raw):
    m = re.fullmatch(r'(\d{1,2})(?:[.:](\d\d))?(am|pm)?', raw.lower().replace(' ', ''))
    if not m:
        return None
    h, minute, period = int(m[1]), int(m[2] or '0'), m[3]
    if h > 23 or minute > 59 or period and not 1 <= h <= 12:
        return None
    if period:
        h = h % 12 + (12 if period == 'pm' else 0)
    return f'{h:02d}:{minute:02d}'


def weekdays(expr):
    names = [name[:2].lower() for name in DAYS]
    for part in re.split(r'\s*(?:,|&|and)\s*', expr.lower()):
        pair = re.split(r'\s*(?:-|to)\s*', part.strip())
        if not all(k[:2] in names for k in pair):
            continue
        first, last = names.index(pair[0][:2]), names.index(pair[-1][:2])
        for offset in range((last-first) % 7 + 1):
            yield (first+offset) % 7


def add_hours(hours, days, start, end, closed=False):
    if not closed:
        # "2 to 5pm" is ambiguous. Don't turn it into a 2am opening.
        if re.fullmatch(r'[1-7](?:[.:]\d\d)?', start.strip()) and end.strip().lower().endswith('pm'):
            for day in days:
                hours[day] = None
            return
        a, b = clock(start), clock(end)
        if not a or not b or b <= a:
            return
    period = {'open': False} if closed else {'open': True, 'from': a, 'to': b}
    for day in days:
        # A single interval cannot represent split hours or conflicting branches.
        if day in hours and hours[day] != period:
            hours[day] = None
        else:
            hours[day] = period


def text_hours(hours, text):
    value = re.sub(r'[–—−]', '-', text.lower().replace('a.m.', 'am').replace('p.m.', 'pm'))
    for m in SCHEDULE.finditer(value):
        if re.match(r'\s*(?:,|&|and|/)?\s*\d{1,2}(?:[:.]\d{2}|am|pm)?\s*(?:-|to)', value[m.end():m.end()+32]):
            for day in weekdays(m[1]):
                hours[day] = None
            continue
        add_hours(hours, weekdays(m[1]), m[3], m[4], bool(m[2]))


def as_list(value):
    return value if isinstance(value, list) else [value]


def business_hours(node, hours):
    for spec in as_list(node.get('openingHoursSpecification')):
        if not isinstance(spec, dict) or spec.get('validFrom') or spec.get('validThrough'):
            continue
        days = [i for i, name in enumerate(DAYS) if any(
            str(d).rsplit('/', 1)[-1].lower() in (name.lower(), name[:2].lower(), name[:3].lower())
            for d in as_list(spec.get('dayOfWeek')))]
        a, b = plain(spec.get('opens')), plain(spec.get('closes'))
        add_hours(hours, days, a, b, a == b == '00:00')
    for value in as_list(node.get('openingHours')):
        text_hours(hours, plain(value, 600))


def address_of(value):
    if isinstance(value, str):
        return plain(value, 440)
    if isinstance(value, dict) and (value.get('streetAddress') or value.get('postalCode')):
        return ', '.join(dict.fromkeys(plain(value[k]) for k in
            ('streetAddress', 'addressLocality', 'addressRegion', 'postalCode') if plain(value.get(k))))[:480]
    return ''


class Details(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self.scripts, self.logos, self.meta = [], [], [], [], {}
        self.block = self.anchor = None
        self.business, self.style = [], ''
        self.mails, self.phones, self.addresses = [], [], []
        self.address_start = None

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k,v in attrs}
        if tag in ('script', 'style', 'noscript','svg'):
            self.block = 'json' if tag == 'script' and 'ld+json' in a.get('type','').lower() else tag
            self.scripts = []
        if self.block:
            return
        if tag == 'address':
            self.address_start = len(self.parts)
        prop = a.get('itemprop','').lower()
        content = a.get('content','')
        if prop == 'telephone' and content:
            self.phones.append(content)
        if prop == 'email' and content:
            self.mails.append(content)
        if prop == 'openinghours' and content:
            self.parts.extend(('\n',content,'\n'))
        if prop == 'logo' and (a.get('href') or content):
            self.logos.append(a.get('href') or content)
        if tag == 'meta':
            self.meta[(a.get('name') or a.get('property','')).lower()] = a.get('content','')
        if tag == 'a':
            href = a.get('href','')
            self.anchor = [href, '']
            if href.lower().startswith('mailto:'):
                self.mails.append(unquote(href[7:]).split('?')[0])
            if href.lower().startswith('tel:'):
                self.phones.append(unquote(href[4:]))
        if tag == 'img':
            src = a.get('data-src') or a.get('data-lazy-src') or a.get('src','')
            if prop == 'logo' or 'logo' in ' '.join((src, a.get('class',''), a.get('id',''), a.get('alt',''))).lower():
                self.logos.append(src)
        if tag in ('address','p','div','br','li','tr','h1','h2','h3','footer'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag == 'address' and self.address_start is not None:
            parts = ' '.join(self.parts[self.address_start:]).splitlines()
            self.addresses.append(', '.join(plain(part) for part in parts if part.strip()))
            self.address_start = None
            self.parts.append('\n')
        if tag in ('script','style','noscript','svg'):
            if self.block == 'json' and tag == 'script':
                try:
                    payload = json.loads(''.join(self.scripts))
                    for n in importer.nodes(payload):
                        if set(importer.types(n)) & {'LocalBusiness','Organization','Store','ClothingStore','ProfessionalService','BridalShop','WeddingStore'}:
                            self.business.append(n)
                except (ValueError, RecursionError):
                    pass
            self.block = None
        elif tag == 'a' and self.anchor:
            self.links.append(self.anchor)
            self.anchor = None

    def handle_data(self, data):
        if self.block == 'json':
            self.scripts.append(data)
        elif self.block == 'style' and not self.style:
            match = COLOUR.search(data)
            if match:
                self.style = match[1]
        elif not self.block:
            self.parts.append(data.strip())
            if self.anchor:
                self.anchor[1] += data[:120]


def read_page(html, url, values, hours, logos, links):
    p = Details()
    p.feed(html)
    p.close()
    lines = [' '.join(line.split()) for line in ' '.join(p.parts).splitlines() if line.strip()]
    text = ' '.join(lines)[:100000]
    text_hours(hours, text)
    colour = p.meta.get('theme-color') or p.style
    if re.fullmatch(r'#[0-9a-fA-F]{6}', colour) and colour.lower() not in ('#ffffff','#000000'):
        values.setdefault('colour', colour.lower())
    for node in p.business:
        site = importer.first_url(node.get('url'), url)
        if site and not importer.same_site(site, url):
            continue
        if plain(node.get('name')):
            values.setdefault('name', plain(node['name'],120))
        business_hours(node, hours)
        p.mails.insert(0, plain(node.get('email')).removeprefix('mailto:'))
        p.phones.insert(0, plain(node.get('telephone')))
        addr = address_of(node.get('address'))
        if addr:
            values.setdefault('address', addr)
        for candidate in as_list(node.get('logo')):
            logos.append(importer.first_url(candidate, url))
    if plain(p.meta.get('og:site_name')):
        values.setdefault('name', plain(p.meta['og:site_name'],120))
    logos.extend(importer.first_url(src,url) for src in p.logos[:5])
    for candidate in p.mails + MAIL.findall(text)[:6]:
        try:
            if MAIL.fullmatch(candidate) and not candidate.lower().endswith(('.webp','.png','.jpg')):
                values.setdefault('email', email(candidate))
        except ValueError:
            pass
    for candidate in p.phones + PHONE.findall(text)[:6]:
        if re.fullmatch(r'\+?[\d .()-]{7,30}', candidate) and 9 <= len(re.sub(r'\D','',candidate)) <= 16:
            values.setdefault('phone', candidate)
    for candidate in p.addresses:
        if POSTCODE.search(candidate) and len(candidate)<180 and '@' not in candidate and not PHONE.search(candidate):
            values.setdefault('address', candidate)
    for i, line in enumerate(lines):
        if POSTCODE.search(line):
            address = PHONE.sub('', ', '.join(lines[max(0,i-3):i+1]))
            street = re.search(r'\b\d{1,4}[A-Z]?(?:\s*[-–]\s*\d{1,4})?\s+[A-Za-z]', address)
            postcode = POSTCODE.search(address)
            if street and postcode and street.start()<postcode.start():
                address = address[street.start():postcode.end()]
                if len(address) < 180 and '@' not in address and not PHONE.search(address):
                    values.setdefault('address', address)
    for href, label in p.links[:350]:
        target = importer.first_url(href, url)
        if target and importer.same_site(target,url) and re.search(
            r'contact|find[- ]us|opening[- ]hours|visit[- ]us|our[- ]boutique',
            urlsplit(target).path + ' ' + label, re.I):
            links.append(target)


def normal_logo(raw):
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as original:
            if original.format not in ('PNG', 'WEBP', 'JPEG') or original.width * original.height > 12000000:
                raise ValueError('Unsupported logo')
            im = ImageOps.exif_transpose(original).convert('RGBA')
            im.thumbnail((600, 300))
            out = io.BytesIO()
            im.save(out, format='PNG')
            sample = im.copy()
            sample.thumbnail((70, 40))
            colours = sample.getcolors(3000) or []
            hue = next(('#%02x%02x%02x' % (r,g,b) for _,(r,g,b,a) in sorted(colours, reverse=True)
                        if a > 180 and max(r,g,b)-min(r,g,b) > 20 and min(r,g,b)<210), None)
            return out.getvalue(), hue


def discover(site):
    """Limit work to the public boutique and a few relevant pages and logos."""
    deadline = time.monotonic() + 10
    links, seen, logos = [site], set(), []
    values, hours, robots = {}, {}, {}

    def get(url, limit):
        origin = urlunsplit((*urlsplit(url)[:2], '', '', ''))
        if origin not in robots:
            _, raw, kind = importer.fetch(origin+'/robots.txt', deadline, limit=256*1024, site=site)
            policy = RobotFileParser()
            policy.parse(raw.decode('utf-8','replace').splitlines() if kind != 'missing' else [])
            robots[origin] = policy
        if not robots[origin].can_fetch(importer.AGENT,url):
            raise ValueError('Restricted page')
        return importer.fetch(url, deadline, limit=limit, site=site)

    while links and len(seen)<3 and time.monotonic()<deadline:
        link=links.pop(0)
        if link in seen:
            continue
        seen.add(link)
        try:
            final, raw, kind = get(link, 2*1024*1024)
            if kind in ('text/html','application/xhtml+xml'):
                read_page(raw.decode('utf-8','replace'),final,values,hours,logos,links)
        except (ValueError, OSError, FetchError, RecursionError, TypeError):
            continue
    for url in list(dict.fromkeys(logo for logo in logos if logo and importer.same_site(logo,site)))[:3]:
        if time.monotonic()>=deadline:
            break
        try:
            _, raw, kind = get(url, 2*1024*1024)
            if kind not in ('image/png','image/webp','image/jpeg'):
                continue
            data, hue = normal_logo(raw)
            values['logo'] = base64.b64encode(data).decode('ascii')
            if hue:
                values.setdefault('colour', hue)
            break
        except (ValueError, OSError, FetchError, Image.DecompressionBombError,
                Image.DecompressionBombWarning, SyntaxError):
            continue
    values['hours'] = {str(i): interval for i, interval in hours.items() if interval}
    values['check'] = [DAYS[i] for i, interval in hours.items() if not interval]
    return values
