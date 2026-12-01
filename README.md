# HT-M2808 → nod MeshCore

**Română** · [English](README.en.md)

Heltec Indoor Hotspot Rev 1.2 (HT-M2808, fost miner Helium) refolosit ca nod MeshCore:
modul RP3328-C (Rockchip RK3328) cu Armbian, concentrator LoRa SX1303 pe SPI0.

## Ce face
- **Chat MeshCore** pe canale de grup (Public + canal privat) printr-o pagină web pe portul 8081.
- **Mesaje directe** criptate (identitate Ed25519 proprie, ECDH ca în MeshCore), cu ACK și retrimitere.
- **Repetor**: retransmite pachetele flood/direct, cu limita de timp de emisie (ERC 70-03).
- **Anunț (advert)** semnat, automat sau manual.
- **Statistici** pe 24 h: pachete, emisii, RSSI/SNR, temperatură, umiditate, presiune.
- **Senzori I2C** (AHT21 + BMP180) pe magistrala PMIC-ului; datele se pot trimite periodic pe un canal.
- Setări radio și de rețea din pagină (cu revenire automată dacă nu confirmi).

Limită: concentratorul SX1303 nu poate recepționa la BW 62,5 kHz (rețeaua RO), doar ≥125 kHz.

## Structură
| Cale | Ce e |
|---|---|
| `meshcore_concentrator/` | serviciul Python (`meshcore_chat.py`, `sensors.py`, pagina web), unități systemd, scripturi |
| `meshcore_concentrator/meshcore_chat.example.json` | model de configurare — copiază în `meshcore_chat.json` și pune cheia canalului privat |
| `armbian/*.dts` | overlay-uri device tree pentru Armbian (USB 5 V, LED-uri, SPI, LPO WiFi) |
| `backup_m2808/HARDWARE.md` | hardware-ul plăcii, extras din DTB-ul original Heltec |
| `PASI_BACKUP_ARMBIAN.md` | pașii de backup și instalare Armbian |
| `*.jpg`, `*_adnotat.png` | poze ale plăcii (pini SDIO, cipul I2C unde se leagă senzorii) |

## Instalare pe placă (rezumat)
1. Fișierele din `meshcore_concentrator/` în `/opt/meshcore-chat/`, `meshcore_chat.json` completat.
2. Unitățile `*.service` / `*.path` în `/etc/systemd/system/`; drop-in-ul `meshcore-chat-i2c.conf`
   în `/etc/systemd/system/meshcore-chat.service.d/i2c.conf`; `60-i2c-group.rules` în `/etc/udev/rules.d/`.
3. `systemctl enable --now meshcore-fwd meshcore-chat meshcore-radio.path meshcore-net.path`.

Dependențe: `python3-cryptography`, packet forwarder-ul `sx1302_hal` (patchuit pentru lipsa senzorului de temperatură).

Nu sunt incluse: cheile canalelor, imaginile Armbian/eMMC, firmware-ul original Heltec, datasheet-urile și uneltele terțe.

## Licență
MIT — vezi [LICENSE](LICENSE).
