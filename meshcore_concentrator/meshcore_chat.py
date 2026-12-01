#!/usr/bin/env python3
"""MeshCore pe concentratorul SX1303 (Heltec HT-M2808): chat, mesaje directe, repetor, statistici.

Vorbeste cu lora_pkt_fwd prin protocolul Semtech UDP pe 127.0.0.1:1700/1701,
decodeaza pachetele MeshCore si serveste o pagina web.
"""
import base64, hashlib, heapq, hmac, json, math, os, random, socket, struct, sys, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from radio_rules import validate, BANDS, BWS, SFS, CRS, POWER_MIN, POWER_MAX
from net_rules import validate_net
try:
    from sensors import Sensors, sea_level
except ImportError:            # fara fcntl (ex. test pe Windows)
    Sensors = None
import subprocess, uuid
STATE = os.environ.get('STATE_DIRECTORY', '/var/lib/meshcore-chat')
CONF_PATH = os.environ.get('MC_CONF', os.path.join(HERE, 'meshcore_chat.json'))

DEFAULT_CONF = {
    'node_name': 'HT-M2808',
    'http_port': 8081,
    'freq_mhz': 869.525, 'sf': 8, 'bw_khz': 125, 'cr': '4/8', 'preamble': 8, 'tx_power': 14,
    'duty_cycle_pct': 10.0,
    'channels': [{'name': 'Public', 'psk': 'izOH6cXN6mrJ5e26oRXNcg=='}],
}
FEATURE_DEFAULTS = {'repeat': False, 'repeat_max_hops': 8, 'advert_hours': 12, 'lat': None, 'lon': None,
                    'altitude_m': None, 'pres_offset': 0.0, 'env_tx_min': 0, 'env_channel': 'M2808'}
ENV_TX_MIN = (0, 15, 30, 60, 120, 180, 360)   # minute intre mesajele cu datele senzorilor (0 = oprit)
ENV_PERIOD = 60     # s intre citirile senzorilor
ADVERT_HOURS = (0, 3, 6, 12, 24)

PT = {0: 'REQ', 1: 'RESPONSE', 2: 'TXT_MSG', 3: 'ACK', 4: 'ADVERT', 5: 'GRP_TXT', 6: 'GRP_DATA',
      7: 'ANON_REQ', 8: 'PATH', 9: 'TRACE', 10: 'MULTIPART', 15: 'RAW_CUSTOM'}
RT = {0: 'TRANSPORT_FLOOD', 1: 'FLOOD', 2: 'DIRECT', 3: 'TRANSPORT_DIRECT'}
NODE_TYPES = {1: 'chat', 2: 'repetor', 3: 'room', 4: 'senzor'}
MAX_TEXT = 150      # octeti pentru "nume: text" pe canal (MeshCore permite ~160)
MAX_DM = 150        # octeti text in mesaj direct
DM_TIMEOUT = 20     # s pana la retrimitere daca nu vine ACK
DM_ATTEMPTS = 3
BUCKET = 600        # statistici pe intervale de 10 minute
KEEP_STATS = 7 * 86400


def load_conf():
    conf = dict(DEFAULT_CONF)
    try:
        with open(CONF_PATH, encoding='utf-8') as f:
            conf.update(json.load(f))
    except FileNotFoundError:
        pass
    try:
        with open(os.path.join(STATE, 'settings.json'), encoding='utf-8') as f:
            saved = json.load(f)
        clean, err = validate({**conf, **saved})
        if not err:
            conf.update(clean)
    except (FileNotFoundError, ValueError):
        pass
    clean, err = validate(conf)
    if not err:
        conf['duty_cycle_pct'] = clean['duty_cycle_pct']
    return conf


def validate_features(s):
    out = dict(FEATURE_DEFAULTS)
    try:
        out['repeat'] = bool(s.get('repeat', False))
        out['repeat_max_hops'] = int(s.get('repeat_max_hops', 8))
        out['advert_hours'] = int(s.get('advert_hours', 12))
        out['pres_offset'] = round(float(s.get('pres_offset') or 0), 2)
        out['env_tx_min'] = int(s.get('env_tx_min') or 0)
        out['env_channel'] = str(s.get('env_channel') or 'M2808')
        alt = s.get('altitude_m')
        out['altitude_m'] = None if alt in (None, '') else int(round(float(alt)))
        lat, lon = s.get('lat'), s.get('lon')
        lat = None if lat in (None, '') else round(float(lat), 6)
        lon = None if lon in (None, '') else round(float(lon), 6)
    except (TypeError, ValueError):
        return None, 'valori invalide'
    if not 1 <= out['repeat_max_hops'] <= 32:
        return None, 'numarul maxim de hop-uri trebuie sa fie intre 1 si 32'
    if out['advert_hours'] not in ADVERT_HOURS:
        return None, 'interval de anunt invalid'
    if out['env_tx_min'] not in ENV_TX_MIN:
        return None, 'interval invalid pentru datele senzorilor'
    if not -20 <= out['pres_offset'] <= 20:
        return None, 'corectia de presiune trebuie sa fie intre -20 si +20 hPa'
    if out['altitude_m'] is not None and not -100 <= out['altitude_m'] <= 4000:
        return None, 'altitudinea trebuie sa fie intre -100 si 4000 m'
    if (lat is None) != (lon is None):
        return None, 'completeaza si latitudinea, si longitudinea (sau niciuna)'
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, 'coordonate in afara limitelor'
    out['lat'], out['lon'] = lat, lon
    return out, None


# ---------------------------------------------------------------- criptografie
class Channel:
    """Secret de 32 octeti: AES-128-ECB cu primii 16 + HMAC-SHA256 trunchiat la 2 octeti (ca in MeshCore)."""
    def __init__(self, name, psk_b64=None, secret=None):
        self.name = name
        if secret is None:
            psk = base64.b64decode(psk_b64)
            self.secret = psk + bytes(32 - len(psk))
            self.hash = hashlib.sha256(psk).digest()[0]
        else:
            self.secret = secret
            self.hash = None

    def _aes(self, data, enc):
        c = Cipher(algorithms.AES(self.secret[:16]), modes.ECB())
        o = c.encryptor() if enc else c.decryptor()
        return o.update(data) + o.finalize()

    def encrypt(self, plain):
        if len(plain) % 16:
            plain += bytes(16 - len(plain) % 16)
        ct = self._aes(plain, True)
        return hmac.new(self.secret, ct, hashlib.sha256).digest()[:2] + ct

    def decrypt(self, data):
        mac, ct = data[:2], data[2:]
        if not ct or len(ct) % 16:
            return None
        if not hmac.compare_digest(hmac.new(self.secret, ct, hashlib.sha256).digest()[:2], mac):
            return None
        return self._aes(ct, False)


P25519 = 2 ** 255 - 19


def ed_to_x25519(pub):
    """Cheia publica Ed25519 (y) -> coordonata Montgomery u = (1+y)/(1-y), ca ed25519_key_exchange din orlp."""
    y = int.from_bytes(pub, 'little') & ((1 << 255) - 1)
    u = (1 + y) * pow((1 - y) % P25519, P25519 - 2, P25519) % P25519
    return u.to_bytes(32, 'little')


class Identity:
    def __init__(self, path):
        try:
            with open(path, encoding='utf-8') as f:
                seed = bytes.fromhex(json.load(f)['seed'])
        except (FileNotFoundError, ValueError, KeyError):
            seed = Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'seed': seed.hex()}, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        self.sk = Ed25519PrivateKey.from_private_bytes(seed)
        self.pub = self.sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.xk = X25519PrivateKey.from_private_bytes(hashlib.sha512(seed).digest()[:32])

    def shared(self, peer_pub):
        return self.xk.exchange(X25519PublicKey.from_public_bytes(ed_to_x25519(peer_pub)))

    def sign(self, data):
        return self.sk.sign(data)


# ---------------------------------------------------------------- pachete
def parse_packet(b):
    h = b[0]
    rt, pt, ver = h & 3, (h >> 2) & 15, h >> 6
    i = 1
    if rt in (0, 3):
        i += 4
    pl = b[i]; i += 1
    hs = (pl >> 6) + 1
    n = pl & 0x3F
    if n * hs > 64 or i + n * hs > len(b):
        hs, n = 1, pl
    path = b[i:i + n * hs]
    i += n * hs
    return {'route': RT.get(rt, rt), 'route_id': rt, 'type': PT.get(pt, pt), 'type_id': pt, 'ver': ver,
            'hops': n, 'path': path.hex(), 'payload': b[i:]}


def parse_advert(p):
    if len(p) < 101:
        return None
    out = {'pubkey': p[:32].hex(), 'adv_time': struct.unpack('<I', p[32:36])[0]}
    try:
        Ed25519PublicKey.from_public_bytes(p[:32]).verify(p[36:100], p[:36] + p[100:])
        out['verified'] = True
    except (InvalidSignature, ValueError):
        out['verified'] = False
    ad = p[100:]
    if ad:
        f = ad[0]; j = 1
        out['kind'] = NODE_TYPES.get(f & 15, str(f & 15))
        if f & 0x10 and len(ad) >= j + 8:
            lat, lon = struct.unpack('<ii', ad[j:j + 8]); j += 8
            out['lat'], out['lon'] = lat / 1e6, lon / 1e6
        if f & 0x20: j += 2
        if f & 0x40: j += 2
        if f & 0x80:
            out['name'] = ad[j:].split(b'\x00')[0].decode('utf-8', 'replace')
    return out


def _read_json(name):
    try:
        with open(os.path.join(STATE, name), encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def _write_json(name, obj):
    tmp = os.path.join(STATE, name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f)
    os.replace(tmp, os.path.join(STATE, name))


def network_info():
    live = {}
    try:
        out = subprocess.run(['ip', '-4', '-j', 'addr', 'show', 'eth0'], capture_output=True, text=True, timeout=3).stdout
        live['addresses'] = [f"{a['local']}/{a['prefixlen']}" for i in json.loads(out or '[]') for a in i.get('addr_info', [])]
        out = subprocess.run(['ip', '-4', '-j', 'route', 'show', 'default'], capture_output=True, text=True, timeout=3).stdout
        live['gateway'] = next((r.get('gateway') for r in json.loads(out or '[]')), None)
    except Exception:
        pass
    return {'config': _read_json('network.json') or {'mode': 'dhcp'}, 'status': _read_json('network-status.json'), 'live': live}


def airtime_s(size, sf, bw_khz, cr_den, preamble):
    tsym = (2 ** sf) / (bw_khz * 1000)
    de = 1 if tsym > 0.016 else 0
    n = 8 + max(math.ceil((8 * size - 4 * sf + 28 + 16) / (4 * (sf - 2 * de))) * cr_den, 0)
    return (preamble + 4.25) * tsym + n * tsym


# ---------------------------------------------------------------- stare
class Hub:
    def __init__(self, conf):
        self.conf = conf
        self.channels = [Channel(c['name'], c['psk']) for c in conf['channels']]
        self.lock = threading.Lock()
        self.messages = deque(maxlen=1000)
        self.traffic = deque(maxlen=200)
        self.nodes = {}
        self.seen = {}            # cheie pachet -> id mesaj / timp
        self.next_id = 1
        self.rev = 0              # creste la orice mesaj nou sau modificat
        self.tx_log = deque()     # (timp, airtime)
        self.stats = {'rx': 0, 'tx': 0, 'fwd': 0, 'fwd_drop': 0, 'started': time.time(), 'fwd_seen': None, 'temp': None}
        self.down_addr = None
        self.tok = 0
        self.peer_ch = {}         # pubkey hex -> Channel cu secretul comun
        self.pending_acks = {}    # ack (4 octeti) -> id mesaj
        self.dm_seen = {}         # (pubkey, ts, text) -> timp, pentru retrimiterile expeditorului
        self.buckets = {}
        self.txq = []             # (scadenta, nr, element)
        self.txcond = threading.Condition()
        self.txseq = 0
        self.busy_until = 0.0
        self.last_user_tx = 0.0
        self.env = {}             # ultima citire a senzorilor
        self.last_env_tx = (_read_json('envtx.json') or {}).get('t', 0)
        self.sensors = Sensors() if Sensors else None
        self.tx_raw = {}          # sha256(pachet emis) -> timp: recunoaste ecoul propriei emisii
        os.makedirs(STATE, exist_ok=True)
        self.ident = Identity(os.path.join(STATE, 'identity.json'))
        self.me_hex = self.ident.pub.hex()
        self.features = validate_features(_read_json('features.json') or {})[0] or dict(FEATURE_DEFAULTS)
        adv = _read_json('advert.json') or {}
        self.last_advert = adv.get('t', 0)
        self.last_advert_ts = adv.get('ts', 0)
        self.msg_file = os.path.join(STATE, 'messages.jsonl')
        self.node_file = os.path.join(STATE, 'nodes.json')
        self._load()

    # ------------------------------------------------ persistenta
    def _load(self):
        try:
            byid = {}
            with open(self.msg_file, encoding='utf-8') as f:
                for line in f.readlines()[-3000:]:
                    m = json.loads(line)
                    if 'upd' in m:
                        if m['upd'] in byid:
                            byid[m['upd']].update({k: v for k, v in m.items() if k != 'upd'})
                        continue
                    self.messages.append(m)
                    byid[m['id']] = m
                    self.next_id = max(self.next_id, m['id'] + 1)
            for m in self.messages:
                if m.get('status') in ('trimis', 'retrimis'):
                    m['status'] = 'neconfirmat'
            self.rev = max([m.get('rev', 0) for m in self.messages] + [0])
        except (FileNotFoundError, ValueError):
            pass
        try:
            with open(self.node_file, encoding='utf-8') as f:
                self.nodes = json.load(f)
            self.nodes.pop(self.me_hex, None)
        except (FileNotFoundError, ValueError):
            pass
        st = _read_json('stats.json') or {}
        cut = time.time() - KEEP_STATS
        self.buckets = {int(k): v for k, v in st.get('buckets', {}).items() if int(k) >= cut}

    def save_stats(self):
        with self.lock:
            cut = time.time() - KEEP_STATS
            for k in [k for k in self.buckets if k < cut]:
                del self.buckets[k]
            data = {'buckets': {str(k): v for k, v in self.buckets.items()}}
        _write_json('stats.json', data)

    def _save_nodes(self):
        tmp = self.node_file + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.nodes, f)
        os.replace(tmp, self.node_file)

    def _bump(self, m):
        self.rev += 1
        m['rev'] = self.rev

    def _add_message(self, m):
        m['id'] = self.next_id; self.next_id += 1
        self._bump(m)
        self.messages.append(m)
        with open(self.msg_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(m, ensure_ascii=False) + '\n')
        return m

    def _update_message(self, m, **kw):
        m.update(kw)
        self._bump(m)
        with open(self.msg_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'upd': m['id'], **kw, 'rev': m['rev']}, ensure_ascii=False) + '\n')

    def _find(self, mid):
        for m in reversed(self.messages):
            if m['id'] == mid:
                return m
        return None

    def _bucket(self, now):
        k = int(now // BUCKET * BUCKET)
        b = self.buckets.get(k)
        if b is None:
            b = self.buckets[k] = {'rx': 0, 'dup': 0, 'tx': 0, 'fwd': 0, 'drop': 0,
                                   'rs': 0.0, 'ss': 0.0, 'ns': 0, 'rmin': None, 'rmax': None, 'air': 0.0}
        for k in ('et', 'eh', 'ep'):
            b.setdefault(k + 's', 0.0); b.setdefault(k + 'n', 0)
        return b

    @staticmethod
    def _key(pkt):
        # acelasi mesaj venit pe cai diferite (repetoare) are acelasi tip + payload
        return hashlib.sha256(bytes([pkt['type_id']]) + pkt['payload']).hexdigest()[:16]

    def _gc_seen(self, now):
        if len(self.seen) > 5000:
            for k in [k for k, v in self.seen.items() if now - v['t'] > 3600]:
                del self.seen[k]
        if len(self.dm_seen) > 500:
            for k in [k for k, t in self.dm_seen.items() if now - t > 3600]:
                del self.dm_seen[k]

    def _peer(self, pubhex):
        ch = self.peer_ch.get(pubhex)
        if ch is None:
            try:
                ch = Channel(pubhex[:8], secret=self.ident.shared(bytes.fromhex(pubhex)))
            except ValueError:          # cheie invalida / punct de ordin mic
                return None
            self.peer_ch[pubhex] = ch
        return ch

    def _airtime(self, size):
        c = self.conf
        return airtime_s(size, c['sf'], c['bw_khz'], int(c['cr'].split('/')[1]), c['preamble'])

    # ------------------------------------------------ receptie
    def on_rx(self, raw, meta):
        now = time.time()
        try:
            pkt = parse_packet(raw)
        except Exception:
            return
        key = self._key(pkt)
        rssi, snr = meta.get('rssi'), meta.get('lsnr')
        with self.lock:
            self.stats['rx'] += 1
            b = self._bucket(now)
            self._gc_seen(now)
            prev = self.seen.get(key)
            # concentratorul isi aude propria emisie (~-18 dBm): nu intra in statistici
            echo = now - self.tx_raw.get(hashlib.sha256(raw).digest()[:8], 0) < 15
            if echo:
                self.stats['rx'] -= 1
                self.traffic.appendleft({'t': now, 'type': pkt['type'], 'route': pkt['route'], 'hops': pkt['hops'],
                                         'len': len(raw), 'rssi': rssi, 'snr': snr, 'dup': True, 'own': True, 'echo': True})
                return
            if rssi is not None and snr is not None:
                b['rs'] += rssi; b['ss'] += snr; b['ns'] += 1
                b['rmin'] = rssi if b['rmin'] is None else min(b['rmin'], rssi)
                b['rmax'] = rssi if b['rmax'] is None else max(b['rmax'], rssi)
            tr = {'t': now, 'type': pkt['type'], 'route': pkt['route'], 'hops': pkt['hops'],
                  'len': len(raw), 'rssi': rssi, 'snr': snr, 'dup': bool(prev), 'own': bool(prev and prev.get('own'))}
            self.traffic.appendleft(tr)
            if prev:
                b['dup'] += 1
                mid = prev.get('mid')
                if mid and not prev.get('own'):
                    m = self._find(mid)
                    if m:
                        m['copies'] = m.get('copies', 1) + 1
                        m['min_hops'] = min(m.get('min_hops', 99), pkt['hops'])
                        self._bump(m)
                return
            b['rx'] += 1
            entry = {'t': now}
            self.seen[key] = entry
            for_us = False
            t = pkt['type_id']
            if t == 5:
                self._rx_group(pkt, entry, now, rssi, snr)
            elif t == 4:
                self._rx_advert(pkt, now, rssi, snr)
            elif t == 2:
                for_us = self._rx_dm(pkt, entry, now, rssi, snr)
            elif t == 3:
                for_us = self._ack(pkt['payload'][:4])
            elif t == 8:
                for_us = self._rx_path(pkt)
            if for_us:
                tr['for_us'] = True
            elif self.features['repeat']:
                tr['fwd'] = self._forward(raw)

    def _rx_group(self, pkt, entry, now, rssi, snr):
        p = pkt['payload']
        for ch in self.channels:
            if p and p[0] == ch.hash:
                plain = ch.decrypt(p[1:])
                if plain is None or len(plain) < 5:
                    continue
                ts = struct.unpack('<I', plain[:4])[0]
                text = plain[5:].split(b'\x00')[0].decode('utf-8', 'replace')
                sender, _, body = text.partition(': ')
                if not body:
                    sender, body = '?', text
                m = self._add_message({'t': now, 'sent_t': ts, 'channel': ch.name, 'from': sender,
                                       'text': body, 'rssi': rssi, 'snr': snr,
                                       'hops': pkt['hops'], 'min_hops': pkt['hops'], 'copies': 1, 'own': False})
                entry['mid'] = m['id']
                break

    def _rx_advert(self, pkt, now, rssi, snr):
        adv = parse_advert(pkt['payload'])
        if not adv or adv['pubkey'] == self.me_hex or not adv['verified']:
            return
        pk = adv['pubkey']
        n = self.nodes.get(pk, {})
        if adv['adv_time'] < n.get('adv_time', 0):
            return                      # anunt vechi reluat
        n.update(adv)
        n.update({'last': now, 'rssi': rssi, 'snr': snr, 'hops': pkt['hops'], 'count': n.get('count', 0) + 1})
        self.nodes[pk] = n
        self._save_nodes()

    def _rx_dm(self, pkt, entry, now, rssi, snr):
        p = pkt['payload']
        if len(p) < 4 or p[0] != self.ident.pub[0]:
            return False
        src = '%02x' % p[1]
        for pk, node in self.nodes.items():
            if not pk.startswith(src):
                continue
            ch = self._peer(pk)
            plain = ch.decrypt(p[2:]) if ch else None
            if plain is None or len(plain) < 5:
                continue
            ts = struct.unpack('<I', plain[:4])[0]
            flags = plain[4]
            raw_text = plain[5:].split(b'\x00')[0]
            ack = hashlib.sha256(plain[:5] + raw_text + bytes.fromhex(pk)).digest()[:4]
            self._queue(bytes([0x0D, 0x00]) + ack, 'ack', delay=0.4 + random.random() * 0.4)
            ttype = flags >> 2
            if ttype == 1:              # comanda CLI (pentru repetoare), nu e mesaj
                return True
            if ttype == 2:              # text semnat: 4 octeti prefix cheie expeditor
                raw_text = raw_text[4:]
            text = raw_text.decode('utf-8', 'replace')
            k = (pk, ts, text)
            if k in self.dm_seen:       # retrimitere a aceluiasi mesaj (ACK-ul nostru s-a pierdut)
                return True
            self.dm_seen[k] = now
            m = self._add_message({'t': now, 'sent_t': ts, 'dm': pk, 'peer': node.get('name') or pk[:8],
                                   'from': node.get('name') or pk[:8], 'text': text, 'rssi': rssi, 'snr': snr,
                                   'hops': pkt['hops'], 'min_hops': pkt['hops'], 'copies': 1, 'own': False})
            entry['mid'] = m['id']
            return True
        return False

    def _rx_path(self, pkt):
        p = pkt['payload']
        if len(p) < 4 or p[0] != self.ident.pub[0]:
            return False
        src = '%02x' % p[1]
        for pk, node in self.nodes.items():
            if not pk.startswith(src):
                continue
            ch = self._peer(pk)
            plain = ch.decrypt(p[2:]) if ch else None
            if not plain:
                continue
            pl = plain[0]
            hs, n = (pl >> 6) + 1, pl & 0x3F
            j = 1 + n * hs
            node['out_path'] = plain[1:j].hex()
            if len(plain) >= j + 5 and plain[j] == 3:
                self._ack(plain[j + 1:j + 5])
            return True
        return False

    def _ack(self, ack):
        mid = self.pending_acks.pop(bytes(ack), None)
        if mid is None:
            return False
        for a in [a for a, v in self.pending_acks.items() if v == mid]:
            del self.pending_acks[a]
        m = self._find(mid)
        if m and m.get('status') != 'livrat':
            self._update_message(m, status='livrat', acked_t=time.time())
        return True

    def _forward(self, raw):
        """Retransmite un pachet MeshCore ca un repetor. Intoarce motivul daca nu il retransmite."""
        rt = raw[0] & 3
        if (raw[0] >> 2) & 15 == 9:
            return 'TRACE'
        i = 1 + (4 if rt in (0, 3) else 0)
        if i >= len(raw):
            return 'scurt'
        pl = raw[i]
        hs, n = (pl >> 6) + 1, pl & 0x3F
        if hs > 3 or i + 1 + n * hs > len(raw):
            return 'cale invalida'
        path, body = raw[i + 1:i + 1 + n * hs], raw[i + 1 + n * hs:]
        me = self.ident.pub[:hs]
        if rt in (0, 1):
            if n + 1 > self.features['repeat_max_hops'] or (n + 1) * hs > 64:
                return 'prea multe hop-uri'
            if any(path[k * hs:(k + 1) * hs] == me for k in range(n)):
                return 'deja trecut pe aici'
            new = raw[:i] + bytes([(pl & 0xC0) | (n + 1)]) + path + me + body
            delay = random.randint(0, 5) * self._airtime(len(new)) * 0.52
        else:
            if n == 0 or path[:hs] != me:
                return 'nu e pentru noi'
            new = raw[:i] + bytes([(pl & 0xC0) | (n - 1)]) + path[hs:] + body
            delay = random.randint(0, 2) * self._airtime(len(new)) * 0.2
        self._queue(new, 'fwd', delay)
        return True

    # ------------------------------------------------ emisie
    def _queue(self, pkt, kind, delay=0.0, mid=None):
        with self.txcond:
            self.txseq += 1
            heapq.heappush(self.txq, (time.time() + delay, self.txseq, {'pkt': pkt, 'kind': kind, 'mid': mid}))
            self.txcond.notify()

    def tx_worker(self):
        while True:
            with self.txcond:
                while True:
                    now = time.time()
                    if self.txq and self.txq[0][0] <= now:
                        break
                    self.txcond.wait(None if not self.txq else self.txq[0][0] - now)
                _, _, item = heapq.heappop(self.txq)
            wait = self.busy_until - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                self._do_tx(item)
            except Exception as e:
                print('eroare tx:', e, file=sys.stderr)

    def _do_tx(self, item):
        pkt, kind = item['pkt'], item['kind']
        c = self.conf
        at = self._airtime(len(pkt))
        now = time.time()
        with self.lock:
            b = self._bucket(now)
            ok = self.down_addr is not None and self.duty_used(now) + at <= 3600 * c['duty_cycle_pct'] / 100
            if not ok:
                if kind == 'fwd':
                    self.stats['fwd_drop'] += 1; b['drop'] += 1
                if item['mid']:
                    m = self._find(item['mid'])
                    if m and m.get('status') != 'livrat':
                        self._update_message(m, status='eșuat')
                print(f'tx {kind} renuntat (forwarder sau limita de emisie)', file=sys.stderr)
                return
            self.tx_log.append((now, at))
            b['air'] += at
            if kind == 'fwd':
                self.stats['fwd'] += 1; b['fwd'] += 1
            else:
                self.stats['tx'] += 1; b['tx'] += 1
                self.seen[self._key(parse_packet(pkt))] = {'t': now, 'own': True}
            addr = self.down_addr
            self.tx_raw[hashlib.sha256(pkt).digest()[:8]] = now
            if len(self.tx_raw) > 200:
                for k in [k for k, t in self.tx_raw.items() if now - t > 60]:
                    del self.tx_raw[k]
            self.tok = (self.tok + 1) & 0xFFFF
            tok = self.tok
        self.busy_until = now + at + 0.15
        txpk = {'imme': True, 'freq': c['freq_mhz'], 'rfch': 0, 'powe': c['tx_power'], 'modu': 'LORA',
                'datr': f"SF{c['sf']}BW{c['bw_khz']}", 'codr': c['cr'], 'ipol': False, 'prea': c['preamble'],
                'size': len(pkt), 'data': base64.b64encode(pkt).decode()}
        self.down_sock.sendto(b'\x02' + struct.pack('>H', tok) + b'\x03' + json.dumps({'txpk': txpk}).encode(), addr)

    def _precheck(self, size, now, user=True):
        c = self.conf
        if self.down_addr is None:
            raise RuntimeError('packet forwarder-ul nu e conectat inca')
        if user and now - self.last_user_tx < 2:
            raise RuntimeError('prea repede, asteapta 2 secunde')
        if self.duty_used(now) + self._airtime(size) > 3600 * c['duty_cycle_pct'] / 100:
            raise RuntimeError('limita de timp de emisie pe ora a fost atinsa')
        if user:
            self.last_user_tx = now

    RADIO_KEYS = ('freq_mhz', 'bw_khz', 'sf', 'cr')

    def update_settings(self, req):
        cur = {k: self.conf[k] for k in ('node_name', 'freq_mhz', 'bw_khz', 'sf', 'cr', 'tx_power')}
        clean, err = validate({**cur, **req})
        if err:
            raise ValueError(err)
        radio_changed = any(clean[k] != self.conf[k] for k in self.RADIO_KEYS)
        tmp = os.path.join(STATE, 'settings.json.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in clean.items() if k != 'duty_cycle_pct'}, f)
        os.replace(tmp, os.path.join(STATE, 'settings.json'))
        with self.lock:
            self.conf.update(clean)
            if radio_changed:
                self.down_addr = None          # forwarder-ul reporneste
        if radio_changed:                      # declanseaza meshcore-radio.path (root) -> restart forwarder
            with open(os.path.join(STATE, 'radio.json'), 'w', encoding='utf-8') as f:
                json.dump({'t': time.time()}, f)
        return clean, radio_changed

    def update_features(self, req):
        clean, err = validate_features({**self.features, **req})
        if err:
            raise ValueError(err)
        if clean['env_channel'] not in [c.name for c in self.channels]:
            raise ValueError('canal necunoscut pentru datele senzorilor')
        _write_json('features.json', clean)
        with self.lock:
            self.features = clean
        return clean

    def duty_used(self, now):
        while self.tx_log and now - self.tx_log[0][0] > 3600:
            self.tx_log.popleft()
        return sum(a for _, a in self.tx_log)

    def send_text(self, channel_name, text, user=True):
        text = text.strip()
        if not text:
            raise ValueError('mesaj gol')
        ch = next((c for c in self.channels if c.name == channel_name), None)
        if ch is None:
            raise ValueError('canal necunoscut')
        name = self.conf['node_name']
        body = f'{name}: {text}'.encode('utf-8')
        if len(body) > MAX_TEXT:
            raise ValueError(f'mesaj prea lung ({len(body)} > {MAX_TEXT} octeti)')
        now = time.time()
        plain = struct.pack('<I', int(now)) + b'\x00' + body
        pkt = bytes([0x15, 0x00, ch.hash]) + ch.encrypt(plain)
        with self.lock:
            self._precheck(len(pkt), now, user)
            m = self._add_message({'t': now, 'sent_t': int(now), 'channel': ch.name, 'from': name, 'text': text,
                                   'own': True, 'airtime_ms': round(self._airtime(len(pkt)) * 1000),
                                   **({} if user else {'auto': True})})
        self._queue(pkt, 'own')
        return m

    def send_dm(self, pubhex, text):
        text = text.strip()
        if not text:
            raise ValueError('mesaj gol')
        tb = text.encode('utf-8')
        if len(tb) > MAX_DM:
            raise ValueError(f'mesaj prea lung ({len(tb)} > {MAX_DM} octeti)')
        now = time.time()
        with self.lock:
            node = self.nodes.get(pubhex)
            if node is None:
                raise ValueError('nod necunoscut (trebuie sa-i fi primit anuntul)')
            if self._peer(pubhex) is None:
                raise ValueError('cheia nodului nu e valida')
            self._precheck(len(tb) + 40, now)
            m = self._add_message({'t': now, 'sent_t': int(now), 'dm': pubhex, 'peer': node.get('name') or pubhex[:8],
                                   'from': self.conf['node_name'], 'text': text, 'own': True, 'status': 'trimis',
                                   'attempt': 1})
        self._dm_attempt(m['id'], pubhex, tb, int(now), 0)
        return m

    def _dm_attempt(self, mid, pubhex, tb, ts, attempt):
        plain = struct.pack('<I', ts) + bytes([attempt & 3]) + tb
        ack = hashlib.sha256(plain + self.ident.pub).digest()[:4]
        peer = bytes.fromhex(pubhex)
        with self.lock:
            ch = self._peer(pubhex)
            self.pending_acks[ack] = mid
        pkt = bytes([0x09, 0x00, peer[0], self.ident.pub[0]]) + ch.encrypt(plain)
        self._queue(pkt, 'dm', mid=mid)
        t = threading.Timer(DM_TIMEOUT, self._dm_retry, (mid, pubhex, tb, ts, attempt))
        t.daemon = True
        t.start()

    def _dm_retry(self, mid, pubhex, tb, ts, attempt):
        with self.lock:
            m = self._find(mid)
            if m is None or m.get('status') in ('livrat', 'eșuat'):
                return
            if attempt + 1 >= DM_ATTEMPTS:
                self._update_message(m, status='neconfirmat')
                for a in [a for a, v in self.pending_acks.items() if v == mid]:
                    del self.pending_acks[a]
                return
            self._update_message(m, status='retrimis', attempt=attempt + 2)
        self._dm_attempt(mid, pubhex, tb, ts, attempt + 1)

    def make_advert(self):
        f = self.features
        flags, extra = 0x01 | 0x80, b''
        if f['lat'] is not None:
            flags |= 0x10
            extra = struct.pack('<ii', round(f['lat'] * 1e6), round(f['lon'] * 1e6))
        appdata = bytes([flags]) + extra + self.conf['node_name'].encode('utf-8')
        ts = max(int(time.time()), self.last_advert_ts + 1)
        tsb = struct.pack('<I', ts)
        sig = self.ident.sign(self.ident.pub + tsb + appdata)
        return bytes([0x11, 0x00]) + self.ident.pub + tsb + sig + appdata, ts

    def send_advert(self, manual=False):
        now = time.time()
        with self.lock:
            if self.down_addr is None:
                raise RuntimeError('packet forwarder-ul nu e conectat inca')
            if manual and now - self.last_advert < 60:
                raise RuntimeError('ai trimis un anunt acum mai putin de un minut')
            pkt, ts = self.make_advert()
            if self.duty_used(now) + self._airtime(len(pkt)) > 3600 * self.conf['duty_cycle_pct'] / 100:
                raise RuntimeError('limita de timp de emisie pe ora a fost atinsa')
            self.last_advert, self.last_advert_ts = now, ts
        _write_json('advert.json', {'t': now, 'ts': ts})
        self._queue(pkt, 'advert')

    def advert_loop(self):
        time.sleep(20)
        while True:
            try:
                h = self.features['advert_hours']
                age = time.time() - self.last_advert
                if self.down_addr is not None and h and age >= h * 3600:
                    self.send_advert()
            except Exception as e:
                print('anunt automat:', e, file=sys.stderr)
            time.sleep(60)

    def env_text(self):
        e = self.env
        parts = []
        if e.get('temp') is not None:
            parts.append(f"{e['temp']:.1f} °C")
        if e.get('hum') is not None:
            parts.append(f"{e['hum']:.0f} %")
        p = e.get('pres_sea') if e.get('pres_sea') is not None else e.get('pres')
        if p is not None:
            parts.append(f"{p:.1f} hPa")
        if not parts or time.time() - e.get('t', 0) > 300:
            raise RuntimeError('nu exista citiri recente de la senzori')
        return 'Senzori: ' + ' · '.join(parts)

    def send_env(self, user=True):
        m = self.send_text(self.features['env_channel'], self.env_text(), user=user)
        self.last_env_tx = time.time()
        _write_json('envtx.json', {'t': self.last_env_tx})
        return m

    def env_loop(self):
        if not self.sensors:
            return
        while True:
            try:
                r = self.sensors.read_all()
                now = time.time()
                a, bm = r.get('aht21'), r.get('bmp180')
                env = {'t': now, 'errors': dict(self.sensors.errors)}
                if a:
                    env['aht21'] = a
                if bm:
                    env['bmp180'] = bm
                temp = a['temp'] if a else (bm['temp'] if bm else None)
                hum = a['hum'] if a else None
                pres = round(bm['pres'] + self.features.get('pres_offset', 0.0), 2) if bm else None
                alt = self.features.get('altitude_m')
                env.update({'temp': temp, 'hum': hum, 'pres': pres,
                            'pres_sea': sea_level(pres, alt) if pres is not None and alt is not None else None})
                with self.lock:
                    self.env = env
                    b = self._bucket(now)
                    for k, v in (('et', temp), ('eh', hum), ('ep', env['pres_sea'] or pres)):
                        if v is not None:
                            b[k + 's'] += v; b[k + 'n'] += 1
            except Exception as e:
                print('senzori:', e, file=sys.stderr)
            try:
                iv = self.features.get('env_tx_min', 0) * 60
                if iv and self.down_addr is not None and time.time() - self.last_env_tx >= iv - 30:
                    self.send_env(user=False)
            except Exception as e:
                print('trimitere date senzori:', e, file=sys.stderr)
            time.sleep(ENV_PERIOD)

    def stats_loop(self):
        while True:
            time.sleep(60)
            try:
                self.save_stats()
            except Exception as e:
                print('salvare statistici:', e, file=sys.stderr)

    def stats_view(self):
        now = time.time()
        with self.lock:
            cut = now - 86400
            bk = sorted((k, dict(v)) for k, v in self.buckets.items() if k >= cut - BUCKET)
            nodes24 = sum(1 for n in self.nodes.values() if now - n.get('last', 0) < 86400)
            used = self.duty_used(now)
            st = dict(self.stats)
        tot = {k: sum(v[k] for _, v in bk) for k in ('rx', 'dup', 'tx', 'fwd', 'drop')}
        return {'now': now, 'bucket_s': BUCKET,
                'buckets': [{'t': k, 'rx': v['rx'], 'dup': v['dup'], 'tx': v['tx'], 'fwd': v['fwd'], 'drop': v['drop'],
                             'rssi': round(v['rs'] / v['ns'], 1) if v['ns'] else None,
                             'snr': round(v['ss'] / v['ns'], 1) if v['ns'] else None,
                             'rmin': v['rmin'], 'rmax': v['rmax'],
                             'temp': round(v['ets'] / v['etn'], 2) if v.get('etn') else None,
                             'hum': round(v['ehs'] / v['ehn'], 1) if v.get('ehn') else None,
                             'pres': round(v['eps'] / v['epn'], 1) if v.get('epn') else None} for k, v in bk],
                'env': self.env, 'pres_is_sea': self.features.get('altitude_m') is not None,
                'totals_24h': tot, 'nodes_24h': nodes24, 'nodes_total': len(self.nodes),
                'duty_used_s': round(used, 1), 'duty_max_s': 3600 * self.conf['duty_cycle_pct'] / 100,
                'uptime_s': round(now - st['started']), 'repeat': self.features['repeat']}


# ---------------------------------------------------------------- UDP Semtech
def udp_up(hub):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 1700))
    while True:
        d, a = s.recvfrom(65535)
        if len(d) < 12 or d[0] != 2 or d[3] != 0:
            continue
        s.sendto(d[:3] + b'\x01', a)  # PUSH_ACK
        hub.stats['fwd_seen'] = time.time()
        try:
            j = json.loads(d[12:])
        except ValueError:
            continue
        if 'stat' in j:
            hub.stats['temp'] = j['stat'].get('temp')
        for r in j.get('rxpk', []):
            if r.get('stat') != 1:
                continue
            try:
                hub.on_rx(base64.b64decode(r['data']), r)
            except Exception as e:
                print('eroare rx:', e, file=sys.stderr)


def udp_down(hub):
    s = hub.down_sock
    while True:
        d, a = s.recvfrom(65535)
        if len(d) < 4 or d[0] != 2:
            continue
        if d[3] == 2:            # PULL_DATA
            s.sendto(d[:3] + b'\x04', a)
            with hub.lock:
                hub.down_addr = a
            hub.stats['fwd_seen'] = time.time()
        elif d[3] == 5:          # TX_ACK
            if len(d) > 12:
                try:
                    err = json.loads(d[12:]).get('txpk_ack', {}).get('error')
                    if err and err != 'NONE':
                        print('TX_ACK eroare:', err, file=sys.stderr)
                except ValueError:
                    pass


# ---------------------------------------------------------------- HTTP
POST_PATHS = ('/api/send', '/api/settings', '/api/network', '/api/network/confirm', '/api/features', '/api/advert',
              '/api/envsend')


def make_handler(hub, page):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            path, _, qs = self.path.partition('?')
            if path == '/':
                b = page
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            elif path == '/api/state':
                q = dict(p.split('=', 1) for p in qs.split('&') if '=' in p)
                try:
                    since = int(q.get('since', 0) or 0)
                    rev = int(q.get('rev', 0) or 0)
                except ValueError:
                    since = rev = 0
                now = time.time()
                with hub.lock:
                    msgs = [m for m in hub.messages if m['id'] > since or m.get('rev', 0) > rev]
                    nodes = sorted(hub.nodes.values(), key=lambda n: -n.get('last', 0))
                    traffic = list(hub.traffic)[:60]
                    used = hub.duty_used(now)
                    st = dict(hub.stats)
                    cur_rev = hub.rev
                st['fwd_ok'] = bool(st['fwd_seen'] and now - st['fwd_seen'] < 40)
                st['duty_used_s'] = round(used, 1)
                st['duty_max_s'] = 3600 * hub.conf['duty_cycle_pct'] / 100
                self._json({'messages': msgs, 'rev': cur_rev, 'nodes': nodes, 'traffic': traffic, 'stats': st, 'now': now,
                            'channels': [c.name for c in hub.channels], 'node_name': hub.conf['node_name'],
                            'me': {'pubkey': hub.me_hex, 'last_advert': hub.last_advert},
                            'repeat': hub.features['repeat'], 'env': hub.env,
                            'radio': f"{hub.conf['freq_mhz']} MHz · SF{hub.conf['sf']} · BW{hub.conf['bw_khz']} · CR{hub.conf['cr']}"})
            elif path == '/api/stats':
                self._json(hub.stats_view())
            elif path == '/api/network':
                self._json(network_info())
            elif path == '/api/settings':
                c = hub.conf
                self._json({'settings': {k: c[k] for k in ('node_name', 'freq_mhz', 'bw_khz', 'sf', 'cr', 'tx_power', 'duty_cycle_pct')},
                            'features': hub.features, 'advert_hours': ADVERT_HOURS, 'env_tx_min': ENV_TX_MIN,
                            'channels': [c.name for c in hub.channels], 'last_env_tx': hub.last_env_tx,
                            'me': {'pubkey': hub.me_hex, 'last_advert': hub.last_advert},
                            'bands': [{'lo': b[0], 'hi': b[1], 'pmax': min(b[2], POWER_MAX), 'duty': b[3]} for b in BANDS],
                            'bws': BWS, 'sfs': SFS, 'crs': CRS, 'pmin': POWER_MIN})
            else:
                self._json({'error': 'not found'}, 404)

        def do_POST(self):
            if self.path not in POST_PATHS:
                return self._json({'error': 'not found'}, 404)
            try:
                n = int(self.headers.get('Content-Length', 0))
                if n > 4096:
                    raise ValueError('cerere prea mare')
                req = json.loads(self.rfile.read(n) or b'{}')
                if not isinstance(req, dict):
                    raise ValueError('cerere invalida')
                if self.path == '/api/network':
                    st = _read_json('network-status.json') or {}
                    if st.get('state') == 'pending' and st.get('deadline', 0) > time.time():
                        raise ValueError('o schimbare de retea asteapta deja confirmarea')
                    n, err = validate_net(req)
                    if err:
                        raise ValueError(err)
                    rid = uuid.uuid4().hex[:12]
                    _write_json('network-request.json', {'id': rid, 'net': n})
                    return self._json({'ok': True, 'id': rid, 'net': n})
                if self.path == '/api/network/confirm':
                    st = _read_json('network-status.json') or {}
                    if st.get('state') != 'pending' or st.get('id') != req.get('id'):
                        raise ValueError('nicio schimbare de confirmat')
                    _write_json('network-confirm.json', {'id': st['id']})
                    return self._json({'ok': True})
                if self.path == '/api/settings':
                    clean, restarted = hub.update_settings(req)
                    return self._json({'ok': True, 'settings': clean, 'radio_restart': restarted})
                if self.path == '/api/features':
                    return self._json({'ok': True, 'features': hub.update_features(req)})
                if self.path == '/api/envsend':
                    return self._json({'ok': True, 'message': hub.send_env()})
                if self.path == '/api/advert':
                    hub.send_advert(manual=True)
                    return self._json({'ok': True})
                if req.get('dm'):
                    m = hub.send_dm(str(req['dm']).lower(), str(req.get('text', '')))
                else:
                    m = hub.send_text(req.get('channel', 'Public'), str(req.get('text', '')))
                self._json({'ok': True, 'message': m})
            except (ValueError, RuntimeError) as e:
                self._json({'ok': False, 'error': str(e)}, 400)
    return H


def main():
    conf = load_conf()
    hub = Hub(conf)
    hub.down_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    hub.down_sock.bind(('127.0.0.1', 1701))
    for fn in (udp_up, udp_down):
        threading.Thread(target=fn, args=(hub,), daemon=True).start()
    for fn in (hub.tx_worker, hub.advert_loop, hub.stats_loop, hub.env_loop):
        threading.Thread(target=fn, daemon=True).start()
    with open(os.path.join(HERE, 'meshcore_chat.html'), 'rb') as f:
        page = f.read()
    srv = ThreadingHTTPServer(('0.0.0.0', conf['http_port']), make_handler(hub, page))
    print(f"MeshCore pe http://0.0.0.0:{conf['http_port']}  ({conf['freq_mhz']} MHz SF{conf['sf']} BW{conf['bw_khz']})"
          f"  cheie {hub.me_hex[:16]}…  repetor={'da' if hub.features['repeat'] else 'nu'}", flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
