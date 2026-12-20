# ZWRT IPQ50xx NSS

Xiaomi/小米 CR8806 / CR8808 / CR8809（板本 M79A / M81）的 OpenWrt 固件，Qualcomm NSS 硬件加速。

简体中文 · [English](README.en.md)

[![downloads](https://img.shields.io/github/downloads/jerome3389-a11y/ipq50xx-nss/total)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![release](https://img.shields.io/github/v/release/jerome3389-a11y/ipq50xx-nss)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![build](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml/badge.svg)](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml)

> 状态：M79A 真机验证过 NSS 与双 conduit；M81 未真机验证。
>
> 上游：[kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma)

## 支持的板本

| 板本 | 设备 | 状态 |
|---|---|---|
| M79A | CR8806 / CR8808 / CR8809 | 真机验证 |
| M81 | CR8808（M81）、Redmi AX3000、Xiaomi/小米 AX3000 | 未真机验证 |
| B版 | CR881x（YT9215S） | 不支持，刷错变砖 |

认板看板本，不要只看型号：CR8808 有 M79A 和 M81 两种。

## 刷机

首次安装走 U-Boot 网页（192.168.10.1）刷 `factory.ubi`，不保留配置，先备份。升级用 LuCI 刷机页的固件更新（一键下载刷入，保留配置）或 sysupgrade 镜像；256 MB 内存小，不要在 LuCI 手动上传大镜像。分区说明：原厂是双槽分区（rootfs + rootfs_1）。合并成大分区只发生在 U-Boot 里刷 MIBIB 分区表时（trigsoft 说明：`tftpboot MIBIB.bin && flash 0:MIBIB`），刷固件本身不合并。ZWRT 的 DTS 是合并布局，bootargs 固定 `ubi.mtd=rootfs`。两条刷机路径：U-Boot 网页刷 factory.ubi（合并大分区）；shell 里刷指定槽并切启动标志（保持双启动）。别走原厂 recovery。

## 出厂默认凭证

| 项目 | 默认值 |
|---|---|
| WiFi SSID | ZWRT / ZWRT_5G |
| WiFi 密码 | 12345678（WPA2） |
| Root 密码 | password |

公开默认值，刷机后请立即修改。

## 编译

底包 [kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma)（`c3po-tag-8021q`，pinned），内核 6.18，NSS 固件 12.5。手动触发或上游变动自动构建测试版（每周一检查）；`main` 出正式版，`test` 出测试版。

| 输入 | 可选值 | 默认 |
|---|---|---|
| `firmware` | `12.5` / `12.2` | `12.5` |
| `device` | `all` / `M79A` / `M81` | `all` |

## 注意事项

- 内核 flow offloading 必须关，否则 NSS 加速失效
- M79A 的 2.4G 没有 PA，弱是硬件问题；M81 才有正常 2.4G
- NSS 固件是专有二进制 blob；caldata 来自设备自己的 ART 分区

## 已知问题

上游产生、本项目不做修改的问题。严重程度：无 = 仅日志噪音；低 = 功能受限但有说明。

| 已知问题 | 严重程度 | 影响范围 |
|---|---|---|
| 在线升级可用；刷机重启时曾误报 XHR 失败，修复已推未实机验证 | 低 | 在线升级 |
| 老设备 WiFi 断连 `excessive missing ACKs`，新设备正常。已试无效：关组播转单播、关 802.11k/v、换信道、上行 OFDMA/MU-MIMO 禁用补丁、TQM 固件丢帧补丁（均 IPQ6018 实测无效已撤）；已排除干扰、弱信号；`disassoc_low_ack 0` 只改日志不治断。疑 ath11k 驱动/闭源射频固件兼容，无法解决 | 低 | 老设备 WiFi |
| `block: unable to load configuration (fstab: Entry not found)` | 无 | 日志 |
| `hostapd: rmdir[ctrl_interface=/var/run/hostapd]: Permission denied`，netifd 建目录、hostapd 降权后删不掉 | 无 | 日志；WiFi 不受影响 |
| `procd: Got unexpected signal 1`，SIGHUP 重载信号 | 无 | 日志 |
| USB phy `supply ... not found, using dummy regulator`，上游 DTS 不声明供电 | 无 | 日志；USB 正常 |
| `gpio_button_hotplug: loading out-of-tree module taints kernel`、`nat46: module loaded`、`qca-ssdk ... INFO`，模块加载信息 | 无 | 日志 |
| `ath11k: htt event 48 not handled`，驱动未处理的事件通知 | 无 | 日志 |
| `overlayfs: null uuid detected`、`check access for rdinit=/init failed`，squashfs/initramfs 启动常规 | 无 | 日志 |
| 首次安装必须先刷 U-Boot 再刷 factory 镜像，原厂 web 刷不了第三方固件 | 低 | 安装流程 |
| USB 存储不支持 btrfs（ext4/vfat/exfat 正常） | 低 | USB 存储 |
| 256 MB 内存：无 sing-box、无 Adblock 管理界面，LuCI 上传固件不可靠，升级走一键更新或 U-Boot | 低 | 插件集与升级方式 |
