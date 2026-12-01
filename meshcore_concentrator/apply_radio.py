#!/usr/bin/env python3
"""Ruleaza ca root inainte de pornirea lora_pkt_fwd: construieste meshcore_rx.json
din sablonul global_conf.json si din setarile radio salvate de pagina web."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from radio_rules import validate

TEMPLATE = '/opt/lorawan-gw/global_conf.json'
OUT = '/opt/lorawan-gw/meshcore_rx.json'
SAVED = '/var/lib/private/meshcore-chat/settings.json'
DEFAULTS = {'node_name': 'HT-M2808', 'freq_mhz': 869.525, 'bw_khz': 125, 'sf': 8, 'cr': '4/8', 'tx_power': 14}


def main():
    s = dict(DEFAULTS)
    try:
        with open(SAVED, encoding='utf-8') as f:
            s.update(json.load(f))
    except (FileNotFoundError, ValueError):
        pass
    clean, err = validate(s)
    if err:
        print('setari invalide, folosesc valorile implicite:', err, file=sys.stderr)
        clean, _ = validate(DEFAULTS)
    txt = re.sub(r'/\*.*?\*/', '', open(TEMPLATE).read(), flags=re.S)
    c = json.loads(txt)
    sx = c['SX130x_conf']
    sx['lorawan_public'] = False                      # sync word privat 0x12 (MeshCore)
    f_hz = int(round(clean['freq_mhz'] * 1e6))
    if_hz = 250000
    sx['radio_1']['freq'] = f_hz - if_hz
    sx['radio_0']['freq'] = f_hz - if_hz - 1000000   # radio_0 doar pt emisie (tx_enable)
    for k in list(sx):
        if k.startswith('chan_multiSF_'):
            sx[k] = {'enable': False, 'radio': 0, 'if': 0}
    std = sx.get('chan_Lora_std', {})
    if clean['bw_khz'] == 125:                        # canalele multi-SF prind orice SF la 125 kHz
        sx['chan_multiSF_0'] = {'enable': True, 'radio': 1, 'if': if_hz}
        std['enable'] = False
    else:                                             # 250/500 kHz doar pe canalul LoRa standard
        std.update({'enable': True, 'radio': 1, 'if': if_hz, 'bandwidth': clean['bw_khz'] * 1000,
                    'spread_factor': clean['sf'], 'implicit_hdr': False})
    sx['chan_Lora_std'] = std
    if 'chan_FSK' in sx:
        sx['chan_FSK']['enable'] = False
    g = c['gateway_conf']
    g.update({'server_address': '127.0.0.1', 'serv_port_up': 1700, 'serv_port_down': 1701,
              'forward_crc_error': False, 'forward_crc_disabled': True})
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, OUT)
    print(f"meshcore_rx.json: {clean['freq_mhz']} MHz BW{clean['bw_khz']} SF{clean['sf']}")


if __name__ == '__main__':
    main()
