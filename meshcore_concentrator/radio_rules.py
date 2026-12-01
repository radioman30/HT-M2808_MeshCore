"""Reguli radio EU868 (ERC/REC 70-03, banda h1.4-h1.7, dispozitive nespecifice SRD)
si limitele concentratorului SX1303. Folosit si de pagina web, si de helper-ul root."""

# (start MHz, stop MHz, putere max dBm ERP, ciclu de emisie %)
BANDS = [
    (863.0, 865.0, 14, 0.1),
    (865.0, 868.0, 14, 1.0),
    (868.0, 868.6, 14, 1.0),
    (868.7, 869.2, 14, 0.1),
    (869.4, 869.65, 27, 10.0),
    (869.7, 870.0, 14, 1.0),
]
BWS = (125, 250, 500)
SFS = (7, 8, 9, 10, 11, 12)
CRS = ('4/5', '4/6', '4/7', '4/8')
POWER_MIN, POWER_MAX = 12, 27          # tabelul tx_gain_lut al concentratorului
NAME_MAX = 24


def band_for(freq_mhz, bw_khz):
    lo, hi = freq_mhz - bw_khz / 2000, freq_mhz + bw_khz / 2000
    for b in BANDS:
        if lo >= b[0] - 1e-9 and hi <= b[1] + 1e-9:
            return b
    return None


def validate(s):
    """Primeste un dict cu setari, intoarce (setari_curatate, eroare)."""
    try:
        name = str(s['node_name']).strip()
        freq = round(float(s['freq_mhz']), 4)
        bw = int(s['bw_khz'])
        sf = int(s['sf'])
        cr = str(s['cr'])
        pw = int(s['tx_power'])
    except (KeyError, TypeError, ValueError):
        return None, 'valori lipsa sau invalide'
    if not name or len(name.encode('utf-8')) > NAME_MAX or ':' in name or any(ord(c) < 32 for c in name):
        return None, f'nume invalid (1-{NAME_MAX} octeti, fara ":")'
    if bw not in BWS:
        return None, 'latime de banda invalida (125/250/500 kHz)'
    if sf not in SFS:
        return None, 'SF invalid (7-12)'
    if cr not in CRS:
        return None, 'CR invalid'
    b = band_for(freq, bw)
    if b is None:
        return None, (f'{freq} MHz cu {bw} kHz iese din benzile permise. '
                      'Benzi: ' + ', '.join(f'{x[0]}-{x[1]}' for x in BANDS))
    pmax = min(b[2], POWER_MAX)
    if not POWER_MIN <= pw <= pmax:
        return None, f'puterea trebuie sa fie intre {POWER_MIN} si {pmax} dBm in banda {b[0]}-{b[1]} MHz'
    return {'node_name': name, 'freq_mhz': freq, 'bw_khz': bw, 'sf': sf, 'cr': cr,
            'tx_power': pw, 'duty_cycle_pct': b[3]}, None
