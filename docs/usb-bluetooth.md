# USB Bluetooth adapters

Handtop has the driver and the firmware for the common USB Bluetooth adapters ("dongles"). Plug one in and it works next to the built-in Bluetooth; nothing has to be installed.

Why use one: the built-in chip does Bluetooth and Wi-Fi with the same radio, and its Bluetooth is version 4.2. An adapter has a radio of its own, and it is a way out if the built-in Bluetooth is broken.

**USB Wi-Fi is not supported yet.** Of an adapter with both, only the Bluetooth half works.

## Use

- **Which port:** on the RG35XX H the **left** USB-C port; the other models have one USB-C port, which doesn't charge while an adapter is plugged in. Adapters with a normal USB plug need a USB-C to USB-A adapter (OTG).
- **"Nothing happens":** turn the USB-C plug over and try again, then try another USB-C to USB-A adapter. Some are wired for one direction only.
- **Picking it:** plug the adapter in before opening Bluetooth Manager (tap the taskbar icon). Choose the device list by name in the **Adapter** menu. Check the name again after a restart or replug. The built-in one has the handheld's name ("RG35XX H"), a USB one "RG35XX H (USB)", a second one "RG35XX H (USB 2)". Each keeps its own pairings: pair your headphones again with the USB adapter. The toolbar switch controls Bluetooth on all adapters. If only some are on, opening Bluetooth Manager can switch them all off. Use the switch to turn them back on.
- **As a game controller:** External Controller has a list of the adapters in its Bluetooth card ([apps/external-controller.md](apps/external-controller.md#which-bluetooth-adapter)).

Which chip an adapter has: `lsusb` in Terminal shows its ID (`0bda:c820`) and usually the chip's maker. Sellers change the chip without changing the name, so the same product can have another one.

## Supported adapters

**Tested** means someone tried it on a handheld. For the others the kernel's own driver and the firmware they need are in Handtop, but nobody has reported on them yet: please do, with **Apps → Reporter** or an issue.

| Chip | Bluetooth | Examples | State |
|---|---|---|---|
| Realtek RTL8821CU (with Wi-Fi) | 4.2 | `0bda:c820` | **Tested** on the RG35XX H: headphones, both adapters at once, switched off and on, pulled out while searching |
| Realtek RTL8761B, RTL8761BU, RTL8761BUV | 5.0, 5.1 | `0bda:a729` ("Bluetooth 5.3 Radio"), TP-Link UB500 (v1, v2), ASUS USB-BT500, UGREEN 5.0, EDUP EP-B3536, StarTech USBA-BLUETOOTH-V5-C2, Plugable USB-BT5 | **Tested** on the RG35XX H (`0bda:a729`): searching, AirPods Pro with their buttons and microphone, reconnecting by themselves, Xbox controller for an iPhone, pulled out and plugged in again. The most common chip in cheap 5.x adapters |
| Realtek RTL8761CU | 5.4, 6.0 | ASUS USB-BT600 | Not tested; the kernel may not recognize every product with it yet |
| Realtek RTL8723A/B/D, RTL8761A, RTL8821A, RTL8822B/C, RTL8851B, RTL8852A/B/C, RTL8922A (most with Wi-Fi) | 4.0 to 5.4 | Combined Wi-Fi and Bluetooth adapters | Not tested |
| CSR8510 A10 | 4.0 | The classic small 4.0 adapters (`0a12:0001`) | Not tested. Needs no firmware |
| Copies of the CSR8510 | "5.0" | Unbranded ones with the same ID | Not tested. The driver works around their faults; some stay unreliable |
| Broadcom BCM20702 | 4.0 | ASUS USB-BT400, Plugable USB-BT4LE | Not tested. Works without its firmware file, which may not be passed on |
| Barrot (`33fa:0010`, `33fa:0012`), Actions ATS2851 (`10d7:b012`) | 5.x | Unbranded 5.3 and 5.4 adapters | Not tested. Reported as unreliable with Linux elsewhere |

**Left out:** the firmware for Intel's and MediaTek's chips (cards for laptops, and Wi-Fi adapters).

## How it works

- `build/06i-usb-bluetooth.sh` builds `btusb` and its helpers from ROCKNIX's patched Linux sources against ROCKNIX's kernel, which has only the built-in chip's ([kernel.md](kernel.md#btusbko-added)). udev loads them when an adapter is plugged in.
- **No USB sleep.** The driver can put an idle adapter to sleep. An RTL8761BU then didn't answer the next command: the search failed and the adapter was reset, every time. So that option is off (`config.txt`), and an adapter uses a little more battery while it is plugged in. Awake, the same adapter did 60 searches in a row without an error.
- Realtek's chips load a firmware file at the start. The files in `build/kernel/usb-bluetooth/firmware.txt` come out of Debian's `firmware-realtek` and go to `/usr/lib/firmware/<kernel>/`. The kernel looks there first, so Debian's `firmware-*` packages can still be installed. The licence is in `licenses/` beside them. The built-in chip keeps ROCKNIX's firmware.
- Both are part of `handtop-modules-h700-<kernel>`, so an update brings them (about 1.4 MB on the card, 0.5 MB in the download).
- **Which adapter is which.** The kernel numbers Bluetooth adapters in the order it finds them, so with one plugged in at the start the built-in one can be `hci1`. Nothing in Handtop may assume `hci0`: Python code uses `overlay/usr/local/lib/handtop-bluetooth/`, `rg35xxh-bluetooth` has its own check, and both go by where the adapter is connected. Players for headphone buttons are offered on every adapter ([desktop.md](desktop.md#media-keys-and-headphone-buttons)).
- **To add firmware for another Realtek chip:** a line in `firmware.txt` and a row above.
