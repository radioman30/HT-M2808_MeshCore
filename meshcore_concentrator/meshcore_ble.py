#!/usr/bin/env python3
"""Companion BLE MeshCore pe HT-M2808: aplicatia MeshCore de pe telefon vede placa ca pe un radio companion.

Pod intre BLE (serviciul Nordic UART, ca firmware-ul companion_radio) si API-ul local al meshcore_chat
(http://127.0.0.1:8081). Fiecare scriere BLE = o comanda; fiecare notificare = un raspuns / push.
Protocol: MeshCore examples/companion_radio/MyMesh.cpp (cadre little-endian).
"""
import base64, json, socket, struct, sys, time, urllib.request, zlib
from collections import deque

import dbus, dbus.exceptions, dbus.mainloop.glib, dbus.service
from gi.repository import GLib

API = 'http://127.0.0.1:8081'
CONF = '/opt/meshcore-chat/meshcore_chat.json'
BLE_PREFIX = 'MeshCore-'
NUS = '6e400001-b5a3-f393-e0a9-e50e24dcca9e'
NUS_RX = '6e400002-b5a3-f393-e0a9-e50e24dcca9e'   # telefon -> placa (write)
NUS_TX = '6e400003-b5a3-f393-e0a9-e50e24dcca9e'   # placa -> telefon (notify)
TCP_PORT = 5000                               # conectarea prin WiFi a aplicatiei (ca firmware-ul companion WiFi)

FW_VER = 10
MAX_CHANNELS = 8
MAX_CONTACTS = 100
POWER_MAX = 27
KIND = {'chat': 1, 'repetor': 2, 'room': 3, 'senzor': 4}

# coduri (MyMesh.cpp)
CMD = dict(APP_START=1, SEND_TXT_MSG=2, SEND_CHANNEL_TXT_MSG=3, GET_CONTACTS=4, GET_DEVICE_TIME=5,
           SET_DEVICE_TIME=6, SEND_SELF_ADVERT=7, SET_ADVERT_NAME=8, ADD_UPDATE_CONTACT=9, SYNC_NEXT_MESSAGE=10,
           SET_RADIO_PARAMS=11, SET_RADIO_TX_POWER=12, RESET_PATH=13, SET_ADVERT_LATLON=14, REMOVE_CONTACT=15,
           GET_BATT_AND_STORAGE=20, SET_TUNING_PARAMS=21, DEVICE_QUERY=22, GET_CONTACT_BY_KEY=30, GET_CHANNEL=31,
           SET_CHANNEL=32, SET_OTHER_PARAMS=38, GET_TUNING_PARAMS=43, GET_STATS=56, GET_AUTOADD_CONFIG=59,
           SET_AUTOADD_CONFIG=58, SET_FLOOD_SCOPE_KEY=54, SET_DEFAULT_FLOOD_SCOPE=63)
R_OK, R_ERR, R_CONTACTS_START, R_CONTACT, R_END_CONTACTS, R_SELF_INFO, R_SENT = 0, 1, 2, 3, 4, 5, 6
R_CURR_TIME, R_NO_MORE, R_BATT, R_DEVICE_INFO = 9, 10, 12, 13
R_CONTACT_MSG_V3, R_CHANNEL_MSG_V3, R_CHANNEL_INFO, R_TUNING, R_STATS, R_AUTOADD = 16, 17, 18, 23, 24, 25
R_CONTACT_MSG, R_CHANNEL_MSG = 7, 8
P_ADVERT, P_SEND_CONFIRMED, P_MSG_WAITING = 0x80, 0x82, 0x83
E_UNSUPPORTED, E_NOT_FOUND, E_TABLE_FULL, E_BAD_STATE, E_ILLEGAL = 1, 2, 3, 4, 6


def log(*a):
    print(*a, flush=True)


def api(path, body=None, timeout=5):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except ValueError:
            return {'ok': False, 'error': str(e)}


def zstr(s, n):
    b = s.encode('utf-8')[:n - 1]
    return b + bytes(n - len(b))


def load_channels():
    with open(CONF, encoding='utf-8') as f:
        return [(c['name'], base64.b64decode(c['psk'])[:16]) for c in json.load(f)['channels']]


# ------------------------------------------------------------------ protocol companion
class Companion:
    def __init__(self):
        self.sinks = {}                    # transport ('ble' / 'tcp') -> functie de trimis cadre
        self.app_ver = 3
        self.queue = deque(maxlen=64)      # mesaje primite, pt CMD_SYNC_NEXT_MESSAGE
        self.acks = {}                     # id mesaj hub -> ack (4 octeti) dat aplicatiei
        self.sent_keys = {}                # (prefix, ts, text) -> ack, pt reincercarile aplicatiei
        self.sent_t = {}                   # id mesaj -> timp trimitere (ms)
        self.nodes = {}                    # pubkey hex -> nod (din hub)
        self.node_adv = {}                 # pubkey hex -> adv_time vazut
        self.state = {}
        self.channels = load_channels()
        self.last_id = self.last_rev = None
        self.t0 = time.time()

    # ---------------- sondare hub
    def poll(self):
        try:
            if self.last_id is None:              # pornire: nu retrimitem istoricul
                st = api('/api/state?since=0&rev=0', timeout=15)
                self.last_id = max([0] + [m['id'] for m in st.get('messages', [])])
                self.last_rev = st['rev']
            st = api(f'/api/state?since={self.last_id}&rev={self.last_rev}')
        except Exception as e:
            log('hub indisponibil:', e)
            return True
        self.state = st
        first = not self.node_adv
        for n in st.get('nodes', []):
            pk, adv = n['pubkey'], n.get('adv_time')
            if not first and self.node_adv.get(pk) != adv:   # nod nou sau anunt nou -> aplicatia reciteste
                self.push(bytes([P_ADVERT]) + bytes.fromhex(pk))
            self.node_adv[pk] = adv
            self.nodes[pk] = n
        for m in sorted(st.get('messages', []), key=lambda m: m['id']):
            new = m['id'] > self.last_id
            if new and not m.get('own'):
                self.incoming(m)
            if m.get('own') and m.get('status') == 'livrat' and m['id'] in self.acks:
                ack = self.acks.pop(m['id'])
                trip = int(time.time() * 1000 - self.sent_t.pop(m['id'], time.time() * 1000))
                self.push(bytes([P_SEND_CONFIRMED]) + ack + struct.pack('<I', max(trip, 0)))
        self.last_id = max([self.last_id] + [m['id'] for m in st.get('messages', [])])
        self.last_rev = st.get('rev', self.last_rev)
        return True

    def incoming(self, m):
        v3 = self.app_ver >= 3
        snr = int(round((m.get('snr') or 0) * 4)) & 0xFF
        hdr = bytes([R_CHANNEL_MSG_V3 if 'channel' in m else R_CONTACT_MSG_V3, snr, 0, 0]) if v3 else None
        ts = struct.pack('<I', int(m.get('sent_t') or m['t']))
        hops = min(int(m.get('hops') or 0), 63)
        if 'channel' in m:
            idx = next((i for i, c in enumerate(self.channels) if c[0] == m['channel']), None)
            if idx is None:
                return
            text = f"{m.get('from', '?')}: {m['text']}".encode('utf-8')
            f = (hdr or bytes([R_CHANNEL_MSG])) + bytes([idx, hops, 0]) + ts + text
        elif 'dm' in m:
            f = (hdr or bytes([R_CONTACT_MSG])) + bytes.fromhex(m['dm'])[:6] + bytes([hops, 0]) + ts + m['text'].encode('utf-8')
        else:
            return
        self.queue.append(f[:176])
        self.push(bytes([P_MSG_WAITING]))

    @property
    def connected(self):
        return bool(self.sinks)

    def push(self, frame):
        for send in list(self.sinks.values()):
            send(frame)

    # ---------------- cadre
    def contact_frame(self, code, n):
        pk = bytes.fromhex(n['pubkey'])
        lat = int(round((n.get('lat') or 0) * 1e6))
        lon = int(round((n.get('lon') or 0) * 1e6))
        return (bytes([code]) + pk + bytes([KIND.get(n.get('kind'), 1), 0, 0xFF]) + bytes(64) +
                zstr(n.get('name') or n['pubkey'][:8], 32) +
                struct.pack('<IiiI', int(n.get('adv_time', 0)), lat, lon, int(n.get('last', 0))))

    def find_prefix(self, prefix):
        h = prefix.hex()
        return next((pk for pk in self.nodes if pk.startswith(h)), None)

    def settings(self):
        return api('/api/settings')

    def handle(self, f, out):
        if not f:
            return
        c = f[0]
        ok = lambda: out(bytes([R_OK]))
        err = lambda e: out(bytes([R_ERR, e]))
        try:
            if c == CMD['DEVICE_QUERY']:
                self.app_ver = f[1] if len(f) > 1 else 1
                out(bytes([R_DEVICE_INFO, FW_VER, MAX_CONTACTS // 2, MAX_CHANNELS]) + struct.pack('<I', 0) +
                    zstr('07 Dec 2026', 12) + zstr('Heltec HT-M2808 (SX1303)', 40) + zstr('m2808-ble 1.0', 20) +
                    bytes([1 if self.settings().get('features', {}).get('repeat') else 0, 0]))
            elif c == CMD['APP_START']:
                s = self.settings()
                st, ft = s['settings'], s['features']
                lat = int(round((ft.get('lat') or 0) * 1e6)); lon = int(round((ft.get('lon') or 0) * 1e6))
                out(bytes([R_SELF_INFO, 1, st['tx_power'], POWER_MAX]) + bytes.fromhex(s['me']['pubkey']) +
                    struct.pack('<ii', lat, lon) + bytes([0, 1 if ft.get('lat') is not None else 0, 0, 0]) +
                    struct.pack('<II', int(round(st['freq_mhz'] * 1000)), int(round(st['bw_khz'] * 1000))) +
                    bytes([st['sf'], int(st['cr'].split('/')[1])]) + st['node_name'].encode('utf-8'))
            elif c == CMD['GET_CONTACTS']:
                since = struct.unpack('<I', f[1:5])[0] if len(f) >= 5 else 0
                self.poll()
                nodes = list(self.nodes.values())
                out(bytes([R_CONTACTS_START]) + struct.pack('<I', len(nodes)))
                most = 0
                for n in nodes:
                    if int(n.get('last', 0)) > since:
                        out(self.contact_frame(R_CONTACT, n))
                        most = max(most, int(n.get('last', 0)))
                out(bytes([R_END_CONTACTS]) + struct.pack('<I', most))
            elif c == CMD['GET_CONTACT_BY_KEY']:
                n = self.nodes.get(f[1:33].hex())
                out(self.contact_frame(R_CONTACT, n)) if n else err(E_NOT_FOUND)
            elif c == CMD['SYNC_NEXT_MESSAGE']:
                out(self.queue.popleft() if self.queue else bytes([R_NO_MORE]))
            elif c == CMD['SEND_TXT_MSG'] and len(f) >= 14:
                ttype, attempt = f[1], f[2]
                ts = struct.unpack('<I', f[3:7])[0]
                prefix, text = f[7:13], f[13:].split(b'\x00')[0].decode('utf-8', 'replace')
                pk = self.find_prefix(prefix)
                if pk is None:
                    return err(E_NOT_FOUND)
                if ttype != 0:
                    return err(E_UNSUPPORTED)
                key = (prefix, ts, text)
                ack = self.sent_keys.get(key)
                if ack is None:           # hub-ul retrimite singur de 3 ori; reincercarile aplicatiei nu dubleaza
                    r = self.post_retry('/api/send', {'dm': pk, 'text': text})
                    if not r.get('ok'):
                        log('DM esuat:', r.get('error'))
                        return err(E_TABLE_FULL)
                    mid = r['message']['id']
                    ack = struct.pack('<I', zlib.crc32(b'mid%d' % mid) or 1)
                    self.acks[mid] = ack
                    self.sent_t[mid] = time.time() * 1000
                    self.sent_keys[key] = ack
                out(bytes([R_SENT, 1]) + ack + struct.pack('<I', 30000))
            elif c == CMD['SEND_CHANNEL_TXT_MSG'] and len(f) >= 7:
                idx = f[2]
                if f[1] != 0 or idx >= len(self.channels):
                    return err(E_NOT_FOUND if f[1] == 0 else E_UNSUPPORTED)
                text = f[7:].split(b'\x00')[0].decode('utf-8', 'replace')
                r = self.post_retry('/api/send', {'channel': self.channels[idx][0], 'text': text})
                ok() if r.get('ok') else (log('canal esuat:', r.get('error')), err(E_NOT_FOUND))
            elif c == CMD['GET_CHANNEL'] and len(f) >= 2:
                idx = f[1]
                if idx >= MAX_CHANNELS:
                    return err(E_NOT_FOUND)
                name, psk = self.channels[idx] if idx < len(self.channels) else ('', bytes(16))
                out(bytes([R_CHANNEL_INFO, idx]) + zstr(name, 32) + psk + bytes(16 - len(psk)))
            elif c == CMD['GET_DEVICE_TIME']:
                out(bytes([R_CURR_TIME]) + struct.pack('<I', int(time.time())))
            elif c == CMD['SET_DEVICE_TIME']:
                ok()                       # ceasul placii vine din NTP
            elif c == CMD['SEND_SELF_ADVERT']:
                r = api('/api/advert', {})
                ok() if r.get('ok') else (log('anunt:', r.get('error')), err(E_TABLE_FULL))
            elif c == CMD['SET_ADVERT_NAME'] and len(f) >= 2:
                r = api('/api/settings', {'node_name': f[1:].split(b'\x00')[0].decode('utf-8', 'replace')})
                ok() if r.get('ok') else err(E_ILLEGAL)
            elif c == CMD['SET_ADVERT_LATLON'] and len(f) >= 9:
                lat, lon = struct.unpack('<ii', f[1:9])
                r = api('/api/features', {'lat': lat / 1e6, 'lon': lon / 1e6} if lat or lon else {'lat': None, 'lon': None})
                ok() if r.get('ok') else err(E_ILLEGAL)
            elif c == CMD['SET_RADIO_PARAMS'] and len(f) >= 11:
                freq, bw = struct.unpack('<II', f[1:9])
                r = api('/api/settings', {'freq_mhz': freq / 1000, 'bw_khz': bw / 1000, 'sf': f[9], 'cr': f'4/{f[10]}'})
                ok() if r.get('ok') else (log('radio:', r.get('error')), err(E_ILLEGAL))
            elif c == CMD['SET_RADIO_TX_POWER'] and len(f) >= 2:
                r = api('/api/settings', {'tx_power': struct.unpack('<b', f[1:2])[0]})
                ok() if r.get('ok') else err(E_ILLEGAL)
            elif c == CMD['GET_BATT_AND_STORAGE']:
                out(bytes([R_BATT]) + struct.pack('<HII', 0, 0, 0))     # alimentata de la retea
            elif c == CMD['GET_TUNING_PARAMS']:
                out(bytes([R_TUNING]) + struct.pack('<II', 0, 1000))
            elif c == CMD['GET_AUTOADD_CONFIG']:
                out(bytes([R_AUTOADD, 0, 0]))
            elif c == CMD['GET_STATS'] and len(f) >= 2:
                st = self.state.get('stats', {})
                if f[1] == 0:
                    out(bytes([R_STATS, 0]) + struct.pack('<HIHB', 0, int(time.time() - self.t0), 0, 0))
                elif f[1] == 1:
                    tr = (self.state.get('traffic') or [{}])[0]
                    out(bytes([R_STATS, 1]) + struct.pack('<hbbII', -120, int(tr.get('rssi') or 0),
                                                         int((tr.get('snr') or 0) * 4), int(st.get('duty_used_s', 0)), 0))
                elif f[1] == 2:
                    out(bytes([R_STATS, 2]) + struct.pack('<7I', st.get('rx', 0), st.get('tx', 0), 0, 0, 0, 0, 0))
                else:
                    err(E_ILLEGAL)
            elif c in (CMD['ADD_UPDATE_CONTACT'], CMD['RESET_PATH'], CMD['SET_OTHER_PARAMS'],
                       CMD['SET_TUNING_PARAMS'], CMD['SET_AUTOADD_CONFIG'], CMD['SET_FLOOD_SCOPE_KEY'],
                       CMD['SET_DEFAULT_FLOOD_SCOPE']):   # fara regiuni: totul nescopat
                ok()                       # contactele vin din anunturi; nimic de salvat
            else:
                log('comanda nesuportata:', c, f[:12].hex())
                err(E_UNSUPPORTED)
        except Exception as e:
            log('eroare la comanda', c, ':', repr(e))
            err(E_BAD_STATE)

    def post_retry(self, path, body):
        r = api(path, body)
        if not r.get('ok') and 'prea repede' in (r.get('error') or ''):
            time.sleep(2.1)               # hub-ul permite un mesaj la 2 s
            r = api(path, body)
        return r


# ------------------------------------------------------------------ BLE (BlueZ D-Bus)
BLUEZ = 'org.bluez'
GATT_MGR, ADV_MGR = 'org.bluez.GattManager1', 'org.bluez.LEAdvertisingManager1'
DBUS_OM, DBUS_PROP = 'org.freedesktop.DBus.ObjectManager', 'org.freedesktop.DBus.Properties'
GATT_SVC, GATT_CHR = 'org.bluez.GattService1', 'org.bluez.GattCharacteristic1'


class InvalidArgs(dbus.exceptions.DBusException):
    _dbus_error_name = 'org.freedesktop.DBus.Error.InvalidArgs'


class App(dbus.service.Object):
    def __init__(self, bus):
        self.path = '/org/m2808/ble'
        self.services = []
        dbus.service.Object.__init__(self, bus, self.path)

    @dbus.service.method(DBUS_OM, out_signature='a{oa{sa{sv}}}')
    def GetManagedObjects(self):
        r = {}
        for s in self.services:
            r[s.path] = s.props()
            for ch in s.chars:
                r[ch.path] = ch.props()
        return r


class Service(dbus.service.Object):
    def __init__(self, bus, path, uuid):
        self.path, self.uuid, self.chars = path, uuid, []
        dbus.service.Object.__init__(self, bus, path)

    def props(self):
        return {GATT_SVC: {'UUID': dbus.String(self.uuid), 'Primary': dbus.Boolean(True),
                           'Characteristics': dbus.Array([c.path for c in self.chars], signature='o')}}

    @dbus.service.method(DBUS_PROP, in_signature='s', out_signature='a{sv}')
    def GetAll(self, iface):
        return self.props()[GATT_SVC]


class Char(dbus.service.Object):
    def __init__(self, bus, path, uuid, flags, svc):
        self.path, self.uuid, self.flags, self.svc = path, uuid, flags, svc
        self.notifying = False
        self.value = []
        dbus.service.Object.__init__(self, bus, path)

    def props(self):
        return {GATT_CHR: {'Service': dbus.ObjectPath(self.svc.path), 'UUID': dbus.String(self.uuid),
                           'Flags': dbus.Array(self.flags, signature='s')}}

    @dbus.service.method(DBUS_PROP, in_signature='s', out_signature='a{sv}')
    def GetAll(self, iface):
        return self.props()[GATT_CHR]

    @dbus.service.signal(DBUS_PROP, signature='sa{sv}as')
    def PropertiesChanged(self, iface, changed, invalidated):
        pass


class RxChar(Char):
    def __init__(self, bus, path, svc, comp):
        Char.__init__(self, bus, path, NUS_RX, ['write', 'write-without-response'], svc)
        self.comp = comp

    @dbus.service.method(GATT_CHR, in_signature='aya{sv}')
    def WriteValue(self, value, options):
        self.comp.handle(bytes(value), self.tx.notify)


class TxChar(Char):
    def __init__(self, bus, path, svc, comp):
        Char.__init__(self, bus, path, NUS_TX, ['read', 'notify'], svc)
        self.comp = comp

    @dbus.service.method(GATT_CHR, in_signature='a{sv}', out_signature='ay')
    def ReadValue(self, options):
        return dbus.Array(self.value, signature='y')

    @dbus.service.method(GATT_CHR)
    def StartNotify(self):
        self.notifying = True
        self.comp.sinks['ble'] = self.notify
        log('telefon conectat prin BLE')

    @dbus.service.method(GATT_CHR)
    def StopNotify(self):
        self.notifying = False
        self.comp.sinks.pop('ble', None)
        log('telefon deconectat (BLE)')

    def notify(self, frame):
        self.value = [dbus.Byte(b) for b in frame]
        if self.notifying:
            self.PropertiesChanged(GATT_CHR, {'Value': dbus.Array(self.value, signature='y')}, [])


class TcpServer:
    """Aplicatia prin WiFi: TCP, cadre '<' + lungime LE16 + date (de la aplicatie), '>' + lungime + date (spre ea)."""
    def __init__(self, comp, port):
        self.comp, self.cli, self.buf = comp, None, b''
        self.srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        self.srv.bind(('::', port))
        self.srv.listen(2)
        GLib.io_add_watch(self.srv.fileno(), GLib.IO_IN, self.accept)
        log('TCP pe portul', port)

    def accept(self, fd, cond):
        cli, addr = self.srv.accept()
        if self.cli:
            self.close('inlocuit de o conexiune noua')
        self.cli, self.buf = cli, b''
        cli.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.comp.sinks['tcp'] = self.write
        self.watch = GLib.io_add_watch(cli.fileno(), GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.read)
        log('telefon conectat prin WiFi de la', addr[0])
        return True

    def close(self, why):
        if self.cli:
            GLib.source_remove(self.watch)
            self.cli.close()
            self.cli = None
            self.comp.sinks.pop('tcp', None)
            log('WiFi deconectat:', why)

    def write(self, frame):
        try:
            self.cli.sendall(b'>' + struct.pack('<H', len(frame)) + frame)
        except (OSError, AttributeError) as e:
            self.close(e)

    def read(self, fd, cond):
        try:
            data = self.cli.recv(4096)
        except OSError:
            data = b''
        if not data:
            self.close('inchis de telefon')
            return False
        self.buf += data
        while len(self.buf) >= 3:
            if self.buf[0:1] != b'<':
                self.buf = self.buf[1:]          # resincronizare
                continue
            n = struct.unpack('<H', self.buf[1:3])[0]
            if len(self.buf) < 3 + n:
                break
            frame, self.buf = self.buf[3:3 + n], self.buf[3 + n:]
            self.comp.handle(frame[:176], self.write)
        return True


class Advert(dbus.service.Object):
    IFACE = 'org.bluez.LEAdvertisement1'

    def __init__(self, bus, name):
        self.path, self.name = '/org/m2808/adv0', name
        dbus.service.Object.__init__(self, bus, self.path)

    @dbus.service.method(DBUS_PROP, in_signature='s', out_signature='a{sv}')
    def GetAll(self, iface):
        return {'Type': 'peripheral', 'ServiceUUIDs': dbus.Array([NUS], signature='s'),
                'LocalName': dbus.String(self.name), 'Includes': dbus.Array(['tx-power'], signature='s')}

    @dbus.service.method(IFACE)
    def Release(self):
        log('anunt BLE eliberat')


class Agent(dbus.service.Object):
    """Asociere fara PIN (NoInputNoOutput), daca telefonul cere bonding."""
    IFACE = 'org.bluez.Agent1'

    @dbus.service.method(IFACE, in_signature='', out_signature='')
    def Release(self): pass

    @dbus.service.method(IFACE, in_signature='os', out_signature='')
    def AuthorizeService(self, dev, uuid): pass

    @dbus.service.method(IFACE, in_signature='ou', out_signature='')
    def RequestConfirmation(self, dev, passkey): pass

    @dbus.service.method(IFACE, in_signature='o', out_signature='')
    def RequestAuthorization(self, dev): pass

    @dbus.service.method(IFACE, in_signature='', out_signature='')
    def Cancel(self): pass


def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    adapter = None
    try:
        om = dbus.Interface(bus.get_object(BLUEZ, '/'), DBUS_OM)
        adapter = next((p for p, i in om.GetManagedObjects().items() if GATT_MGR in i), None)
    except dbus.exceptions.DBusException as e:
        log('BlueZ indisponibil:', e)

    comp = Companion()
    loop = GLib.MainLoop()
    TcpServer(comp, TCP_PORT)
    comp.poll()
    GLib.timeout_add(1000, comp.poll)
    if adapter is None:                       # fara Bluetooth (ex. AP6256 defect): doar prin retea
        log('niciun adaptor Bluetooth -> doar TCP')
        loop.run()
        sys.exit(1)
    props = dbus.Interface(bus.get_object(BLUEZ, adapter), DBUS_PROP)
    props.Set('org.bluez.Adapter1', 'Powered', dbus.Boolean(True))

    node = None
    for _ in range(30):                       # asteptam hub-ul (pornire)
        try:
            node = api('/api/settings')['settings']['node_name']
            break
        except Exception:
            time.sleep(2)
    name = BLE_PREFIX + (node or 'HT-M2808')
    props.Set('org.bluez.Adapter1', 'Alias', dbus.String(name))

    app = App(bus)
    svc = Service(bus, app.path + '/svc0', NUS)
    rx, tx = RxChar(bus, svc.path + '/rx', svc, comp), TxChar(bus, svc.path + '/tx', svc, comp)
    svc.chars = [rx, tx]
    rx.tx = tx
    app.services = [svc]

    agent = Agent(bus, '/org/m2808/agent')
    am = dbus.Interface(bus.get_object(BLUEZ, '/org/bluez'), 'org.bluez.AgentManager1')
    am.RegisterAgent(agent, 'NoInputNoOutput')
    am.RequestDefaultAgent(agent)

    fail = lambda e: (log('eroare BlueZ:', e), loop.quit())
    dbus.Interface(bus.get_object(BLUEZ, adapter), GATT_MGR).RegisterApplication(
        app.path, {}, reply_handler=lambda: log('GATT inregistrat'), error_handler=fail)
    adv = Advert(bus, name)
    dbus.Interface(bus.get_object(BLUEZ, adapter), ADV_MGR).RegisterAdvertisement(
        adv.path, {}, reply_handler=lambda: log('anunt BLE pornit:', name), error_handler=fail)

    loop.run()
    sys.exit(1)                               # systemd reporneste


if __name__ == '__main__':
    main()
