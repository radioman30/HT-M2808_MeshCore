# Heltec Indoor Hotspot Rev 1.2 (HT-M2808, RK3328) — backup + Armbian

## Ce știm din log-ul de boot (29.11.2026)
- SoC RK3328, DDR4 2 GB (DDR blob v1.16, MiniLoader Boot1 v2.50)
- eMMC 29662 MB = **60 747 776 sectoare** de 512 B; slot SD prezent în firmware („NOT PRESENT” = fără card)
- Consolă: COM41, **1500000** pentru loader/ATF, **115200** pentru kernel (ttyFIQ0)
- OS: Debian 9 + Docker (miner Helium), servere de update Heltec moarte

Partiții GPT (în sectoare):
| Nume | Start | Mărime | MB |
|---|---|---|---|
| uboot | 0x4000 | 0x2000 | 4 |
| trust | 0x6000 | 0x2000 | 4 |
| misc | 0x8000 | 0x2000 | 4 |
| boot | 0xA000 | 0x10000 | 32 |
| recovery | 0x1A000 | 0x10000 | 32 |
| backup | 0x2A000 | 0x10000 | 32 |
| oem | 0x3A000 | 0x20000 | 64 |
| rootfs | 0x5A000 | 0x399569F | ~29 000 |

---

## Pasul 0 — Unelte pe PC
1. **DriverAssitant** de la Rockchip (v5.1x). Instalezi driverul Rockusb.
2. **RKDevTool** v2.9x (GUI) și/sau **rkdeveloptool** pentru Windows (linie de comandă).
3. **Loader-ul** pentru RK3328: `rk3328_loader_v1.16.250.bin` (sau un `RK3328MiniLoaderAll` echivalent) din repo-ul `rockchip-linux/rkbin`. E nevoie de el doar dacă placa intră în Maskrom.
4. Spațiu liber: ~30 GB pentru imaginea completă (se comprimă bine, majoritatea e goală).

## Pasul 1 — Placa în mod USB (Loader sau Maskrom)
Portul OTG al RK3328 e aproape sigur **USB-C**. Îl legi la PC. Placa se alimentează separat, de la jack-ul DC.

Încearcă în ordinea asta:
1. **Butonul de lângă header-ul UART:** ții apăsat, alimentezi placa, ții încă 3–5 s, apoi eliberezi.
   În RKDevTool trebuie să apară **„Found One LOADER Device”** sau **„MASKROM Device”**.
2. **Din consolă (COM41):** apeși Ctrl+C sau Space la pornire ca să oprești U-Boot (încearcă și pe 1500000, și pe 115200), apoi rulezi `rockusb 0 mmc 0` sau `download`.
3. **Maskrom forțat (ultima variantă):** faci scurt între **CLK-ul eMMC și GND** (sau un pad marcat „MASKROM” pe modulul RP3328-C, dacă există) cât alimentezi placa, apoi elimini scurtul. Pe pinii modulului e nevoie de poză de aproape și de pinout.

Verificare: `rkdeveloptool ld` → `DevNo=1 Vid=0x2207,Pid=0x320c,LocationID=... Loader` (sau `Maskrom`).
În Maskrom încarci întâi loader-ul: `rkdeveloptool db rk3328_loader_v1.16.250.bin`.

## Pasul 2 — BACKUP (obligatoriu, înainte de orice scriere)
```
rkdeveloptool rid                          # verificare comunicație
rkdeveloptool ppt                          # listează partițiile, trebuie să coincidă cu tabelul de sus
rkdeveloptool rl 0 0x5A000 m2808_boot_area.img       # ~180 MB: GPT + uboot..oem (rapid, cel mai important)
rkdeveloptool rl 0 60747776 m2808_emmc_full.img      # tot eMMC-ul, ~29 GB, 20-40 min
```
În RKDevTool, același lucru se face din **Advanced Function → Export Image**: start 0x0, count 0x39EF000 (= 60747776).

După backup:
- Faci un hash SHA256 pe ambele fișiere și le copiezi în `D:\Meshcore\backup_m2808\`.
- **Restaurare** (dacă e nevoie): `rkdeveloptool wl 0 m2808_emmc_full.img`, apoi `rkdeveloptool rd`.

## Pasul 3 — Extragem device tree-ul original (din backup, pe PC)
Arată exact cum sunt legate Ethernet-ul, WiFi-ul AP6256, SX1302-ul (SPI + reset/power) și LED-urile. Fără el, Armbian nu are drivere corecte pentru periferice.
- Din `m2808_boot_area.img` tai partiția `boot` (offset 0xA000 × 512, mărime 32 MB).
- Imaginea Rockchip conține fie kernel+`resource.img`, fie un FIT. Extragi DTB-ul cu `extract-dtb` sau cu unealta `resource_tool`.
- Decompilezi: `dtc -I dtb -O dts rk3328-heltec.dtb -o rk3328-heltec.dts`
- (Eu fac partea asta, odată ce backup-ul există.)

## Pasul 4 — Armbian
RK3328 + DDR4 → cea mai apropiată placă suportată e **Libre Computer Renegade (ROC-RK3328-CC)**, care are tot DDR4. A doua variantă e **Rock64**.
1. Descarci imaginea Armbian **Minimal/CLI (Bookworm sau Trixie)** pentru *Renegade*.
2. **Dacă slotul SD e montat fizic:** scrii imaginea pe un card microSD și pornești de pe card. eMMC-ul nu se atinge. Ăsta e testul fără risc.
3. **Dacă nu e slot SD:** `rkdeveloptool wl 0 Armbian_xxx_Renegade.img`, apoi `rkdeveloptool rd`.
4. Consola Armbian e pe **1500000** (ttyS2). Login la primul boot: `root` / `1234`, apoi creezi userul tău.
5. Probleme așteptate:
   - **DDR:** dacă nu pornește, folosești imaginea pentru Rock64 sau păstrezi `idbloader` original din backup.
   - **Ethernet:** PHY-ul poate fi diferit; reparăm cu un overlay generat din DTS-ul original.
   - **WiFi AP6256 (SDIO):** e nevoie de firmware brcm + overlay.

## Pasul 5 — MeshCore
- **Varianta A (simplă):** nod MeshCore SX1262 pe USB (Heltec V3/V4) + meshcore-cli / bridge MQTT pe Armbian.
- **Varianta B:** modul SX1262 pe SPI + **pyMC_Repeater**. Pinii îi luăm din DTS-ul original (SPI-ul folosit de SX1302).
- Setări RO: 869.618 MHz, BW 62,5 kHz, SF8, CR 4/8.
