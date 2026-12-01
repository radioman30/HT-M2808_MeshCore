"""Validarea setarilor de retea trimise din pagina web (folosit si de helper-ul root)."""
import ipaddress

MODES = ('dhcp', 'static', 'static+dhcp')


def validate_net(s):
    """Intoarce (setari_curatate, eroare)."""
    if not isinstance(s, dict):
        return None, 'cerere invalida'
    mode = s.get('mode')
    if mode not in MODES:
        return None, 'mod invalid'
    if mode == 'dhcp':
        return {'mode': 'dhcp'}, None
    try:
        addr = ipaddress.IPv4Address(str(s.get('address', '')).strip())
        prefix = int(s.get('prefix', 24))
    except (ValueError, TypeError):
        return None, 'adresa IP invalida'
    if not 8 <= prefix <= 30:
        return None, 'masca trebuie sa fie intre /8 si /30'
    net = ipaddress.IPv4Network(f'{addr}/{prefix}', strict=False)
    if addr.is_multicast or addr.is_loopback or addr.is_unspecified or addr in (net.network_address, net.broadcast_address):
        return None, 'adresa IP nu poate fi folosita'
    gw = str(s.get('gateway', '') or '').strip()
    if gw:
        try:
            gw = ipaddress.IPv4Address(gw)
        except ValueError:
            return None, 'gateway invalid'
        if gw not in net or gw == addr:
            return None, f'gateway-ul trebuie sa fie in reteaua {net} si diferit de adresa placii'
        gw = str(gw)
    elif mode == 'static':
        return None, 'in modul static e nevoie de gateway'
    dns = []
    for d in s.get('dns', []) or []:
        d = str(d).strip()
        if not d:
            continue
        try:
            dns.append(str(ipaddress.IPv4Address(d)))
        except ValueError:
            return None, f'server DNS invalid: {d}'
    if len(dns) > 3:
        return None, 'maxim 3 servere DNS'
    return {'mode': mode, 'address': str(addr), 'prefix': prefix, 'gateway': gw or '', 'dns': dns}, None
