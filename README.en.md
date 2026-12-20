# ZWRT IPQ50xx NSS

OpenWrt firmware for Xiaomi/小米 CR8806 / CR8808 / CR8809 (board M79A / M81) with Qualcomm NSS hardware acceleration.

[简体中文](README.md) · English

[![downloads](https://img.shields.io/github/downloads/jerome3389-a11y/ipq50xx-nss/total)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![release](https://img.shields.io/github/v/release/jerome3389-a11y/ipq50xx-nss)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![build](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml/badge.svg)](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml)

> Status: latest stable #51 (6.18-12.5-51-1, released 2026-12-08). NSS and dual conduit verified on M79A hardware (#47); M81 not yet verified on hardware.
>
> Upstream: [kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma)

## Supported boards

| Board | Devices | Status |
|---|---|---|
| M79A | CR8806 / CR8808 / CR8809 | Verified on hardware |
| M81 | CR8808 (M81), Redmi AX3000, Xiaomi/小米 AX3000 | Not yet verified |
| B version | CR881x (YT9215S) | Not supported — wrong flash bricks it |

Check the board, not just the model name: CR8808 comes in both M79A and M81.

## Flashing

First install flashes `factory.ubi` in the U-Boot web page (192.168.10.1) and resets settings — back up first. Upgrades use Firmware Update in the LuCI Flash page (one-click download and flash, settings kept) or the sysupgrade image; with 256 MB RAM, do not manually upload a large image in LuCI. Partitions: stock firmware uses dual slots (rootfs + rootfs_1). Merging into one big partition happens only when flashing the MIBIB partition table in U-Boot (trigsoft: `tftpboot MIBIB.bin && flash 0:MIBIB`); flashing firmware alone does not merge. ZWRT DTS uses the merged layout with `ubi.mtd=rootfs` pinned in bootargs. Two paths: flash factory.ubi in the U-Boot web page (merged big partition), or flash a chosen slot in shell and switch the boot flag (keeps dual boot). Do not use stock recovery.

## Default credentials

| Item | Default |
|---|---|
| Wi-Fi SSID | ZWRT / ZWRT_5G |
| Wi-Fi password | 12345678 (WPA2) |
| Root password | password |

Public defaults — change them right after flashing.

## Building

Base [kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma) (`c3po-tag-8021q`, pinned), kernel 6.18, NSS firmware 12.5. Manual dispatch, or automatic beta builds when upstream moves (checked Mondays); `main` publishes stable, `test` publishes beta.

| Input | Options | Default |
|---|---|---|
| `firmware` | `12.5` / `12.2` | `12.5` |
| `device` | `all` / `M79A` / `M81` | `all` |

## Notes

- Kernel flow offloading must stay off, or NSS acceleration stops working
- M79A 2.4 GHz has no PA; weak 2.4 GHz is hardware, M81 is normal
- NSS firmware is a proprietary binary blob; caldata comes from the device's own ART partition

## Known issues

Produced upstream and not patched by this project. Severity: none = log noise only; low = limited function, documented.

| Known issue | Severity | Scope |
|---|---|---|
| Online update check works, online upgrade XHR timeout (background-script fix pushed, not device-verified) | medium | online upgrade |
| Old devices WiFi disconnect `excessive missing ACKs`, new devices fine. Tried, ineffective: multicast-to-unicast off, 802.11k/v off, channel change, uplink OFDMA/MU-MIMO disable patch and TQM firmware-drop patch (both tested ineffective on IPQ6018, removed); interference and weak signal excluded; `disassoc_low_ack 0` only changes the log. Suspected ath11k driver / closed radio firmware compatibility, unfixable | low | old device WiFi |
| `block: unable to load configuration (fstab: Entry not found)` | 无 | 日志 |
| Online update check works, online upgrade XHR timeout (background-script fix pushed, not device-verified) | medium | online upgrade |
| `block: unable to load configuration (fstab: Entry not found)` | none | log |
| `hostapd: rmdir[ctrl_interface=/var/run/hostapd]: Permission denied`: netifd creates the directory, unprivileged hostapd cannot remove it | none | log only; WiFi unaffected |
| `procd: Got unexpected signal 1`: SIGHUP reload | none | log only |
| USB phy `supply ... not found, using dummy regulator`: upstream DTS declares no supplies | none | log only; USB works |
| `gpio_button_hotplug: loading out-of-tree module taints kernel`, `nat46: module loaded`, `qca-ssdk ... INFO`: module load notices | none | log only |
| `ath11k: htt event 48 not handled`: unhandled driver event notice | none | log only |
| `overlayfs: null uuid detected`, `check access for rdinit=/init failed`: normal squashfs/initramfs boot | none | log only |
| First install requires U-Boot first, then the factory image; stock web UI cannot flash third-party firmware | low | install flow |
| USB storage has no btrfs support (ext4/vfat/exfat work) | low | USB storage |
| 256 MB RAM: no sing-box, no Adblock UI, LuCI firmware upload unreliable; upgrade via one-click update or U-Boot | low | plugin set and upgrade path |
