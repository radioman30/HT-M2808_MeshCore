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
- **Aplicația de telefon**: aplicația oficială MeshCore se conectează la placă prin Bluetooth LE sau WiFi (TCP), ca radio companion.

### Pagina web
Fila Chat între cele două plăci: mesaje pe canal, un mesaj direct cu confirmare de livrare (*livrat ✓*)
și datele senzorilor trimise periodic pe canalul privat:

<img src="docs/img/web_chat.jpg" width="420" alt="Fila Chat din pagina web">

Fila Statistici (pachete, emisii, semnal, temperatură, umiditate, presiune):

<img src="docs/img/web_statistics.jpg" width="800" alt="Fila Statistici din pagina web">

Fila Setări: parametrii radio (verificați cu limitele benzii EU 868 MHz), repetorul, anunțul, opțiunile senzorilor
(altitudine, corecție de presiune, mesaje periodice cu datele senzorilor). Mai jos există și secțiunea Ethernet
(IP static / DHCP, cu revenire automată), care nu apare în captură:

<img src="docs/img/web_settings.jpg" width="420" alt="Fila Setări din pagina web">

Limită: concentratorul SX1303 nu poate recepționa la BW 62,5 kHz (rețeaua RO), doar ≥125 kHz.

## Note hardware
- **WiFi-ul și Bluetooth-ul intern (AP6256)** au nevoie de o reparație la pornire: vezi secțiunea despre WiFi și Bluetooth de mai jos.
- **Senzorii I2C** se leagă pe `/dev/i2c-1`, la amprenta cipului ATECC608: pin 8 VCC, 4 GND, 5 SDA, 6 SCL (verifică întâi cu multimetrul).

| Unde se leagă senzorii I2C (amprenta ATECC608) | Ceasul SDIO (pinul 69 al modulului) lângă AP6256 |
|---|---|
| <img src="docs/img/i2c_sensor_pins.jpg" width="400" alt="ATECC608 SOIC-8 cu numerele pinilor I2C"> | <img src="docs/img/sdio_clk_pin69.jpg" width="400" alt="Pinul 69 al RP3328-C și cele 6 rezistențe SDIO"> |

<img src="docs/img/module_ap6256.jpg" width="400" alt="Marginea modulului RP3328-C și modulul WiFi AP6256">

## WiFi și Bluetooth intern (AP6256)
WiFi-ul și Bluetooth-ul **merg**, datorită notelor lui **Emre Şensoy**, care a găsit cauza reală. Notele lui
originale (în turcă) sunt în [`docs/HT-M2808-wifi-bt-notlar_EmreSensoy.md`](docs/HT-M2808-wifi-bt-notlar_EmreSensoy.md),
publicate cu acordul lui.
Concluzia noastră de dinainte (ceasul SDIO legat la masă) era greșită.

De ce nu mergea:
1. **Bootloader-ul lasă pornită rutarea pinilor GMAC M1.** În GRF_COM_IOMUX (0xFF100050), bitul 2 (gmac-m1) și
   bitul 10 (gmac-m1-optimized) sunt setați. Rutarea asta ocupă GPIO1_C5 și liniile SDIO, care rămân jos chiar dacă
   le comanzi în HIGH. Exact asta măsuraserăm. Ethernet-ul folosește PHY-ul intern, deci rutarea nu e necesară.
2. **Pinul de pornire e GPIO1_C5**, nu GPIO1_C2. Comandă atât WL_REG_ON, cât și BT_REG_ON.
3. Ceasul LPO de 32,768 kHz vine din GPIO1_D4 (CLK32KOUT_M1).
4. Bluetooth-ul e pe UART0 (BCM4345C5) și era dezactivat în device tree.

Reparația:
- `armbian/heltec-m2808.dts` (v13): pornire pe C5, ceasul LPO, UART0 cu nodul de Bluetooth.
- `armbian/heltec-wifi-fix.service` rulează la pornire `heltec-wifi-fix.sh`, care:
  - scrie `0x04040000` la 0xFF100050 cu `m2808-reg.py` (șterge cei doi biți);
  - reconectează controlerul SDIO `ff510000.mmc`;
  - reconectează Bluetooth-ul `serial0-0` la `hci_uart_bcm`. Bluetooth-ul pornește înaintea reparației, cât cipul
    încă nu e alimentat, și eșuează cu `Reset failed (-110)`.
- Pe imaginea noastră (Armbian 26.11, kernel 6.18), domeniul I/O SDIO era deja la 1,8 V.

Pașii pe placă (Armbian cu `fdtfile=rockchip/rk3328-heltec.dtb`):
```sh
apt install bluez python3-dbus python3-gi            # bluez trebuie doar pentru Bluetooth
cp armbian/heltec-m2808.dts /boot/overlay-user/
dtc -@ -I dts -O dtb -o /boot/overlay-user/heltec-m2808.dtbo /boot/overlay-user/heltec-m2808.dts
grep -q '^user_overlays=.*heltec-m2808' /boot/armbianEnv.txt || echo 'user_overlays=heltec-m2808' >> /boot/armbianEnv.txt
cp armbian/heltec-wifi-fix.sh armbian/m2808-reg.py /usr/local/sbin/ && chmod +x /usr/local/sbin/heltec-wifi-fix.sh
cp armbian/heltec-wifi-fix.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable heltec-wifi-fix bluetooth && reboot
```
După repornire, `ip link` trebuie să arate `wlan0`, iar `bluetoothctl list` controlerul. Conectarea la o rețea
(Armbian minimal folosește netplan + systemd-networkd) se face din `armbian-config`, sau cu o secțiune `wifis:` pentru
`wlan0` într-un fișier din `/etc/netplan/`, urmată de `netplan apply`.
Dacă `armbianEnv.txt` are deja o linie `user_overlays=`, adaugă `heltec-m2808` pe linia aceea, nu încă o linie.

Rezultat pe placa 2: `wlan0` (BCM4345/9, SDIO 50 MHz) și `hci0` (BCM4345C5, BT 5.0) pornesc singure la fiecare boot.
Pe placa 1, AP6256 tot nu răspunde, deși pinul de pornire și ceasul LPO sunt în regulă. Placa aceea are piese lipsă
sub modul, deci pare o problemă hardware a exemplarului.

## Aplicația de telefon (MeshCore companion prin BLE / WiFi)
`meshcore_concentrator/meshcore_ble.py` face ca **aplicația oficială MeshCore** să folosească placa drept radio companion.
- **Protocol:** același ca firmware-ul `companion_radio`.
- **Bluetooth LE:** serviciul Nordic UART; dispozitivul se numește `MeshCore-<nume nod>`.
- **TCP pe portul 5000:** asta e conectarea prin WiFi din aplicație; cadre `<`/`>` + lungime pe 16 biți.
- **Cum merge:** e un pod către API-ul local al paginii web, deci serviciul de chat rămâne neschimbat.
- **Testat din aplicație:** contacte, canale, mesaje pe canal în ambele sensuri, mesaje directe cu confirmare de
  livrare, anunț, setări de nume/poziție/radio.
- **Nesuportat:** adăugare de contacte sau canale din aplicație, logare pe repetoare, telemetrie.
- **Fără Bluetooth:** dacă nu există adaptor Bluetooth, merge doar pe TCP.

Instalare: `apt install bluez python3-dbus python3-gi`, apoi copiezi `meshcore_ble.py` în `/opt/meshcore-chat/` și
activezi `meshcore-ble.service`.

## Structură
| Cale | Ce e |
|---|---|
| `meshcore_concentrator/` | serviciul Python (`meshcore_chat.py`, `sensors.py`, pagina web), unități systemd, scripturi |
| `meshcore_concentrator/meshcore_chat.example.json` | model de configurare — copiază în `meshcore_chat.json` și pune cheia canalului privat |
| `armbian/*.dts` | overlay-uri device tree pentru Armbian (USB 5 V, LED-uri, SPI, WiFi/BT AP6256) |
| `armbian/heltec-wifi-fix.*`, `m2808-reg.py` | reparația de la pornire pentru AP6256 (rutarea GMAC M1, reconectarea SDIO și BT) |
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
