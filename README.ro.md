# HT-M2808 → nod MeshCore

[English](README.md) · **Română**

Heltec Indoor Hotspot Rev 1.2 (HT-M2808, fost miner Helium) refolosit ca nod MeshCore:
modul RP3328-C (Rockchip RK3328) cu Armbian, concentrator LoRa SX1303 pe SPI0.

| Față: modulul RP3328-C și AP6256 | Spate: LED-uri, Ethernet, conector UART |
|---|---|
| <img src="docs/img/board_top.jpg" width="400" alt="HT-M2808, fața cu modulul RP3328-C"> | <img src="docs/img/board_back.jpg" width="400" alt="HT-M2808, spatele cu LED-uri și Ethernet"> |

## Ce face
- **Chat MeshCore** pe canale de grup (Public + canal privat) printr-o pagină web pe portul 8081.
- **Mesaje directe** criptate (identitate Ed25519 proprie, ECDH ca în MeshCore), cu ACK și retrimitere.
- **Repetor**: retransmite pachetele flood/direct, cu limita de timp de emisie (ERC 70-03).
- **Anunț (advert)** semnat, automat sau manual.
- **Statistici** pe 24 h: pachete, emisii, RSSI/SNR, temperatură, umiditate, presiune.
- **Senzori I2C** (AHT21 + BMP180) pe magistrala PMIC-ului; datele se pot trimite periodic pe un canal.
- Setări radio și de rețea din pagină (cu revenire automată dacă nu confirmi).

### Pagina web
Fila Statistici (pachete, emisii, semnal, temperatură, umiditate, presiune):

<img src="docs/img/web_statistics.jpg" width="800" alt="Fila Statistici din pagina web">

Limită: concentratorul SX1303 nu poate recepționa la BW 62,5 kHz (rețeaua RO), doar ≥125 kHz.

## Note hardware
- **WiFi-ul intern (AP6256) nu poate funcționa**: linia de ceas SDIO e legată la masă pe modulul RP3328-C.
- **Senzorii I2C** se leagă pe `/dev/i2c-1`, la amprenta cipului ATECC608: pin 8 VCC, 4 GND, 5 SDA, 6 SCL (verifică întâi cu multimetrul).

| Unde se leagă senzorii I2C (amprenta ATECC608) | Ceasul SDIO (pinul 69 al modulului) lângă AP6256 |
|---|---|
| <img src="docs/img/i2c_sensor_pins.jpg" width="400" alt="ATECC608 SOIC-8 cu numerele pinilor I2C"> | <img src="docs/img/sdio_clk_pin69.jpg" width="400" alt="Pinul 69 al RP3328-C și cele 6 rezistențe SDIO"> |

<img src="docs/img/module_ap6256.jpg" width="400" alt="Marginea modulului RP3328-C și modulul WiFi AP6256">

## Structură
| Cale | Ce e |
|---|---|
| `meshcore_concentrator/` | serviciul Python (`meshcore_chat.py`, `sensors.py`, pagina web), unități systemd, scripturi |
| `meshcore_concentrator/meshcore_chat.example.json` | model de configurare — copiază în `meshcore_chat.json` și pune cheia canalului privat |
| `armbian/*.dts` | overlay-uri device tree pentru Armbian (USB 5 V, LED-uri, SPI, LPO WiFi) |
| `backup_m2808/HARDWARE.md` | hardware-ul plăcii, extras din DTB-ul original Heltec |
| `PASI_BACKUP_ARMBIAN.md` | pașii de backup și instalare Armbian |
| `docs/img/` | pozele micșorate folosite în README |
| `*.jpg`, `*_adnotat.png` | pozele plăcii la rezoluție mare (pini SDIO, cipul I2C unde se leagă senzorii) |

## Instalare pe placă (rezumat)
1. Fișierele din `meshcore_concentrator/` în `/opt/meshcore-chat/`, `meshcore_chat.json` completat.
2. Unitățile `*.service` / `*.path` în `/etc/systemd/system/`; drop-in-ul `meshcore-chat-i2c.conf`
   în `/etc/systemd/system/meshcore-chat.service.d/i2c.conf`; `60-i2c-group.rules` în `/etc/udev/rules.d/`.
3. `systemctl enable --now meshcore-fwd meshcore-chat meshcore-radio.path meshcore-net.path`.

Dependențe: `python3-cryptography`, packet forwarder-ul `sx1302_hal` (patchuit pentru lipsa senzorului de temperatură).

Nu sunt incluse: cheile canalelor, imaginile Armbian/eMMC, firmware-ul original Heltec, datasheet-urile și uneltele terțe.

## Licență
MIT — vezi [LICENSE](LICENSE).
