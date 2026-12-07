#!/bin/sh
# Bootloader-ul lasa rutarea GMAC M1 (GRF_COM_IOMUX bit2+bit10) care fura SDIO + GPIO1_C5 -> o stergem
python3 /usr/local/sbin/m2808-reg.py ff100050 04040000
# controlerul SDIO a esuat la boot (pini furati) -> reconectare, pwrseq ridica C5 => WiFi + BT pornite
echo ff510000.mmc > /sys/bus/platform/drivers/dwmmc_rockchip/unbind 2>/dev/null
sleep 1
echo ff510000.mmc > /sys/bus/platform/drivers/dwmmc_rockchip/bind
# Bluetooth-ul (hci_uart_bcm) a incercat la boot cand cipul era nealimentat -> il reconectam
sleep 2
if [ -e /sys/bus/serial/devices/serial0-0 ]; then
  echo serial0-0 > /sys/bus/serial/drivers/hci_uart_bcm/unbind 2>/dev/null
  sleep 1
  echo serial0-0 > /sys/bus/serial/drivers/hci_uart_bcm/bind
fi
