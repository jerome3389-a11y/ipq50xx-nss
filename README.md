# ZWRT IPQ50xx NSS

Xiaomi/小米 CR8806 / CR8808 / CR8809（板本 M79A / M81）的 OpenWrt 固件，Qualcomm NSS 硬件加速。

简体中文 · [English](README.en.md)

[![downloads](https://img.shields.io/github/downloads/jerome3389-a11y/ipq50xx-nss/total)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![release](https://img.shields.io/github/v/release/jerome3389-a11y/ipq50xx-nss)](https://github.com/jerome3389-a11y/ipq50xx-nss/releases) [![build](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml/badge.svg)](https://github.com/jerome3389-a11y/ipq50xx-nss/actions/workflows/build-ipq50xx.yml)

> 状态：M79A（CR8808）真机验证过 NSS 与双 conduit（CR8806 有不启动个案未解，issue #3；CR8809 未真机验证）；M81 未真机验证。
>
> 上游：[kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma)

## 支持的板本

| 板本 | 设备 | 状态 |
|---|---|---|
| M79A | Xiaomi/小米 CR8806 / CR8808 / CR8809 | CR8808 真机验证（CR8806 有不启动个案未解，issue #3；CR8809 未真机验证） |
| M81 | Xiaomi/小米 CR8808（M81）、Redmi AX3000、Xiaomi/小米 AX3000 | 未真机验证 |
| B版 | CR881x（YT9215S） | 不支持，刷错变砖 |

认板看板本，不要只看型号。

## 刷机

首次安装走 U-Boot 网页（192.168.10.1）刷 `factory.ubi`，不保留配置，先备份。升级用 LuCI 刷机页的固件更新（一键下载刷入，保留配置）；256 MB 内存小，不要在 LuCI 手动上传大镜像。分区两种刷法：
- U-Boot 网页刷 factory.ubi：两个系统分区合成一个大分区，只剩 ZWRT，空间大。原厂系统没了。
- shell 里刷：刷进一个分区，另一个不动。启动哪个分区由环境变量 flag_boot_rootfs 决定，手动改，改完重启。
别走原厂 recovery。

## 出厂默认凭证

| 项目 | 默认值 |
|---|---|
| WiFi SSID | ZWRT / ZWRT_5G |
| WiFi 密码 | 12345678（WPA2） |
| Root 密码 | password |

公开默认值，刷机后请立即修改。

## 编译

底包 [kuncy7/openwrt-nss-edma](https://github.com/kuncy7/openwrt-nss-edma)（`c3po-tag-8021q`，pinned），内核 6.18，NSS 固件 12.5。单分支 `main`，构建时以 `channel` 输入选正式版（stable）或测试版（beta）；手动触发为正式版，上游变动时自动构建测试版（每周一检查）。

| 输入 | 可选值 | 默认 |
|---|---|---|
| `channel` | `stable` / `beta` | `stable` |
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
| 老设备 WiFi 断连 `excessive missing ACKs`，新设备正常。已试无效：关组播转单播、关 802.11k/v、换信道、上行 OFDMA/MU-MIMO 禁用补丁、TQM 固件丢帧补丁（均 IPQ6018 实测无效已撤）；已排除干扰、弱信号；`disassoc_low_ack 0` 只改日志不治断。疑 ath11k 驱动/闭源射频固件兼容，无法解决 | 低 | 老设备 WiFi |
| `block: unable to load configuration (fstab: Entry not found)` | 无 | 日志 |
| `hostapd: rmdir[ctrl_interface=/var/run/hostapd]: Permission denied`，netifd 建目录、hostapd 降权后删不掉 | 无 | 日志；WiFi 不受影响 |
| `procd: Got unexpected signal 1`，SIGHUP 重载信号 | 无 | 日志 |
| USB phy `supply ... not found, using dummy regulator`，上游 DTS 不声明供电 | 无 | 日志；USB 正常 |
| `gpio_button_hotplug: loading out-of-tree module taints kernel`、`nat46: module loaded`、`qca-ssdk ... INFO`，模块加载信息 | 无 | 日志 |
| `ath11k: htt event 48 not handled`，驱动未处理的事件通知 | 无 | 日志 |
| `overlayfs: null uuid detected`、`check access for rdinit=/init failed`，squashfs/initramfs 启动常规 | 无 | 日志 |
| 首次安装必须先刷 U-Boot 再刷 factory 镜像，原厂 web 刷不了第三方固件 | 低 | 安装流程 |
| 256 MB 内存：无 sing-box，LuCI 上传固件不可靠，升级走一键更新或 U-Boot | 低 | 插件集与升级方式 |
