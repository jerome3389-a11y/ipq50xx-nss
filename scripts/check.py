#!/usr/bin/env python3
"""ZWRT build checks: one script, one subcommand per gate.

  check.py repo                                  repo consistency, first build step
  check.py patches [openwrt]                     injected patches vs base patches
  check.py device-packages <cfg> <info> <dev>    DEVICE_PACKAGES selected
  check.py artifact [openwrt]                    manifest/rootfs/preset gate
  check.py verify <images...>                    built image structure
  check.py filter-noise                          stdin noise filter (pipe)
  check.py upstream-watch                        weekly upstream move -> beta
  check.py prepush                               real-repo full gate before push
  check.py dep-closure [openwrt]                 selected-package dependency closure
"""
import base64, glob, hashlib, json, os, re, struct, subprocess, sys, tarfile
import urllib.error, urllib.parse, urllib.request
from datetime import date


def cmd_repo(argv):
    WORKFLOW = ".github/workflows/build-ipq50xx.yml"
    FACTORY_SUFFIX = "factory.ubi"      # e.g. squashfs-factory.ubi
    REQUIRE_INITRAMFS = False
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(ROOT)
    results = []
    def report(name, problems):
        results.append((name, problems))
        if problems:
            for p in problems: print(f"FAIL {name}: {p}")
        else:
            print(f"PASS {name}")
    wf = open(WORKFLOW).read()
    refs = set(re.findall(r"(?:\.\./|\s|\"|')((?:scripts|configs|patches)/[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+)", wf))
    refs.add("feeds.conf")
    # Base-tree files addressed from inside openwrt/ (not repo files):
    refs -= {"scripts/download.pl", "scripts/projectsmirrors.json"}
    report("refs", [f"workflow references missing file: {r}" for r in sorted(refs)
                    if not os.path.exists(r)])
    img = []
    if FACTORY_SUFFIX not in wf: img.append(f"workflow never references {FACTORY_SUFFIX}")
    wrong = "squashfs-factory.bin" if FACTORY_SUFFIX.endswith(".ubi") else "squashfs-factory.ubi"
    if wrong in wf: img.append(f"workflow references wrong image type {wrong}")
    if REQUIRE_INITRAMFS and "initramfs-factory.ubi" not in wf:
        img.append("workflow does not stage initramfs-factory.ubi (first install needs it)")
    report("image", img)
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True)
    git("fetch", "--quiet", "origin", "main")
    def tree(ref):
        r = git("ls-tree", "-r", "--name-only", ref)
        return set(r.stdout.split()) if r.returncode == 0 else None
    br = [] if tree("origin/main") else ["cannot list origin/main"]
    report("branches", br)
    pub = []
    if 'if [ "$IS_BETA" = "true" ]' not in wf or "--prerelease" not in wf:
        pub.append("publish step does not decide latest/prerelease by IS_BETA channel")
    if "$BRANCH" in wf or "BRANCH:" in wf or 'refs/heads/main" ]' in wf:
        pub.append("workflow still decides by branch (single main branch; beta on main breaks publish)")
    # Release-notes gate (2026-12-22, interval widened 2026-12-31):
    # previous release tag (most recent, either channel) must
    # resolve or the release FAILS. The 72/35/14-beta notes silently
    # fell back to git log -10 because "--jq -r" is invalid for gh
    # (-r became the jq expression) and stderr was swallowed.
    wf_code = "\n".join(l for l in wf.splitlines() if not l.lstrip().startswith("#"))
    if "--jq -r" in wf_code:
        pub.append("gh --jq takes the expression directly; --jq -r breaks release list (PREV_TAG root cause)")
    if "git log -10" in wf_code:
        pub.append("release notes must not fall back to git log -10; unresolvable PREV_TAG fails")
    if "FAIL release-notes:" not in wf:
        pub.append("release changelog step has no fail-closed PREV_TAG error (FAIL release-notes:)")
    if "Upstream base updated" not in wf or "No changes in this repository since" not in wf:
        pub.append("beta empty-interval changelog must report upstream base/NSS change, not FAIL")
    if "empty changelog interval" not in wf:
        pub.append("stable-after-stable empty changelog interval must still FAIL")
    if "Stable rebuild of" not in wf:
        pub.append("stable-after-beta empty interval must state the pinned-upstream rebuild, not fail or repeat beta notes")
    if 'case "$t" in *-beta)' in wf_code:
        pub.append("release notes must compare against the most recent release either channel, not same-channel only")
    if "gh release list" in wf and "--exclude-drafts" not in wf:
        pub.append("gh release list must exclude drafts when resolving PREV_TAG")
    report("publish", pub)
    modes = []
    for line in git("ls-files", "-s").stdout.splitlines():
        mode, path = line.split()[0], line.split("\t")[1]
        if (path.startswith("files/etc/init.d/") or
            path.startswith("files/etc/uci-defaults/") or
            path.startswith("files/etc/hotplug.d/") or
            path.startswith("files/usr/sbin/")) and mode != "100755":
            modes.append(f"not executable in git ({mode}): {path}")
    report("modes", modes)
    shell = []
    for d in ("files/etc/init.d", "files/etc/uci-defaults"):
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                p = os.path.join(d, f)
                if os.path.isfile(p) and subprocess.run(["dash", "-n", p]).returncode:
                    shell.append(f"dash -n failed: {p}")
    if os.path.exists("scripts/diy.sh") and subprocess.run(["bash", "-n", "scripts/diy.sh"]).returncode:
        shell.append("bash -n failed: scripts/diy.sh")
    report("shell", shell)
    js = []
    for base, _, files in os.walk("files/www"):
        for f in files:
            if f.endswith(".js"):
                p = os.path.join(base, f)
                try:
                    if subprocess.run(["node", "--check", p], capture_output=True).returncode:
                        js.append(f"node --check failed: {p}")
                except FileNotFoundError:
                    pass
    report("js", js)
    cfg = []
    if os.path.isdir("configs"):
        for f in sorted(os.listdir("configs")):
            if not f.endswith(".config"): continue
            seen = set()
            for line in open(os.path.join("configs", f)):
                m = re.match(r"^(CONFIG_[A-Za-z0-9_]+)=", line)
                if m:
                    if m.group(1) in seen: cfg.append(f"duplicate {m.group(1)} in configs/{f}")
                    seen.add(m.group(1))
    report("config", cfg)
    sysctl = []
    if os.path.exists("scripts/diy.sh") and "set_sysctl()" in open("scripts/diy.sh").read():
        sysctl.append("diy.sh writes sysctl; files/etc/sysctl.conf overlay overwrites it")
    report("sysctl", sysctl)

    # Hard gate (2026-12-23): every third-party package source
    # tracks master. The ipq60xx luci feed on openwrt-25.12 lagged
    # sing-box latest (homeproxy legacy sniff fields, removed in
    # sing-box 1.13, client mode failed to start). Exempt: the
    # pinned NSS core feed and the base tree (not packages), and
    # repos whose default branch is main with no master branch
    # (qosmio/sqm-scripts-nss, NONGFAH/luci-app-athena-led).
    ms = []
    MAIN_DEFAULT = ("sqm-scripts-nss", "luci-app-athena-led")
    if not os.path.exists("feeds.conf"):
        ms.append("feeds.conf missing (master-sources gate cannot pass empty)")
    else:
        for line in open("feeds.conf"):
            line = line.strip()
            if not line.startswith("src-git "): continue
            parts = line.split()
            name = parts[1] if len(parts) > 1 else "?"
            url = parts[2] if len(parts) > 2 else ""
            if name in ("nss", "nss_packages"): continue
            want = ";main" if any(k in url for k in MAIN_DEFAULT) else ";master"
            if not url.endswith(want):
                ms.append(f"feeds.conf {name} not on {want[1:]}: {url}")
    for src in ("scripts/diy.sh", WORKFLOW):
        if not os.path.exists(src): continue
        for line in open(src, errors="ignore"):
            code = line.split("#", 1)[0]
            m = re.search(r"fetch_source\s+(\S+).*?\s(master|main|openwrt-[\w.]+)\s+\w+_COMMIT", code)
            if m:
                want = "main" if any(k in m.group(1) for k in MAIN_DEFAULT) else "master"
                if m.group(2) != want:
                    ms.append(f"{src} fetch_source {m.group(1)} branch {m.group(2)} != {want}")
            if "git clone" in code and ("package/" in code or "immortalwrt/luci" in code):
                if "--branch master" not in code:
                    ms.append(f"{src} package clone not --branch master: {code.strip()[:100]}")
    report("master-sources", ms)

    # Hard gate (2026-12-22): IPv6 PD preset must stay complete in
    # zwrt-boot, wan and lan sides. The 6018 base defaults do not
    # delegate (dhcp.lan.dhcpv6 deleted, ra_flags=none); deleting
    # any one preset line reintroduces that on one project only.
    # Comment lines are stripped first so a mention in a comment
    # cannot pass; a missing or empty file fails, never passes.
    ipv6pd = []
    zb = "files/etc/init.d/zwrt-boot"
    if not os.path.exists(zb):
        ipv6pd.append(f"{zb} missing (IPv6 PD preset gone)")
    else:
        code = "\n".join(l for l in open(zb, errors="ignore").read().splitlines()
                         if not l.strip().startswith("#"))
        if not code.strip():
            ipv6pd.append(f"{zb} empty (IPv6 PD preset gone)")
        for need in ("ipv6_preset() {",
                     "[ -f /etc/zwrt-ipv6pd-done ]",
                     "touch /etc/zwrt-ipv6pd-done",
                     "uci set network.wan.ipv6='1'",
                     "uci set network.wan6.proto='dhcpv6'",
                     "uci set network.wan6.device='@wan'",
                     "uci set network.wan6.reqaddress='try'",
                     "uci set network.wan6.reqprefix='auto'",
                     "uci set network.lan.ip6assign='60'",
                     "uci set dhcp.lan.dhcpv6='server'",
                     "uci set dhcp.lan.ra='server'",
                     "uci set dhcp.lan.ra_slaac='1'",
                     "uci delete dhcp.lan.ra_flags",
                     "uci add_list dhcp.lan.ra_flags='managed-config'",
                     "uci add_list dhcp.lan.ra_flags='other-config'",
                     "uci commit network",
                     "uci commit dhcp"):
            if need not in code:
                ipv6pd.append(f"{zb}: IPv6 PD preset line missing: {need}")
        if "uci delete dhcp.lan.ra_flags" in code and \
           "uci add_list dhcp.lan.ra_flags='managed-config'" in code and \
           code.index("uci delete dhcp.lan.ra_flags") > \
           code.index("uci add_list dhcp.lan.ra_flags='managed-config'"):
            ipv6pd.append(f"{zb}: ra_flags delete must precede add_list "
                          "(stale 'none' flag would survive)")
        if not re.search(r"(?m)^start\(\) \{.*?^\tipv6_preset$.*?^\}",
                         code, re.S):
            ipv6pd.append(f"{zb}: start() does not call ipv6_preset")
        # Marker order (2026-12-24): touch must follow a successful
        # network reload + odhcpd restart, failures logged, or a
        # failed apply is marked done forever with no retry.
        for need in ("if ! /etc/init.d/network reload; then",
                     "if ! /etc/init.d/odhcpd restart; then",
                     "will retry next boot"):
            if need not in code:
                ipv6pd.append(f"{zb}: ipv6_preset failure handling missing: {need}")
        if all(s in code for s in ("touch /etc/zwrt-ipv6pd-done",
                                   "/etc/init.d/network reload",
                                   "/etc/init.d/odhcpd restart")) and \
           code.index("touch /etc/zwrt-ipv6pd-done") < \
           max(code.index("/etc/init.d/network reload"),
               code.index("/etc/init.d/odhcpd restart")):
            ipv6pd.append(f"{zb}: ipv6pd marker written before reload/restart "
                          "(failed apply would never retry)")
    report("ipv6-pd", ipv6pd)


    # Hard gates for runtime-chain faults found on device (2026-12-16):
    # require order, NSS poll, thermal ACL real path, menu/ACL pairing.
    # Falsification-tested 2026-12-16: padding past a scan window, a
    # poll.add mention in a comment, deleting the NSS block, and
    # removing both thermal paths must all FAIL, not pass silently.
    luci = []
    for base, _, files in os.walk("files/www"):
        for f in files:
            if not f.endswith(".js"): continue
            p = os.path.join(base, f)
            seen_code = False
            in_block = False
            for i, l in enumerate(open(p, errors="ignore").read().splitlines()):
                s = l.strip()
                if in_block:
                    if "*/" in s: in_block = False
                    continue
                if s.startswith("/*"):
                    if "*/" not in s[2:]: in_block = True
                    continue
                if re.match(r"""['"]require\s+[\w./-]+(\s+as\s+\w+)?['"];?$""", s):
                    if seen_code: luci.append(f"require after code {p}:{i+1}")
                elif s and not s.startswith("'use strict'") and not s.startswith('"use strict"') and not s.startswith("//"):
                    seen_code = True
    nss = "files/www/luci-static/resources/view/status/include/16_nss_offload.js"
    if not os.path.exists(nss):
        luci.append("16_nss_offload.js missing (NSS status block gone)")
    elif not re.search(r"(?m)^\s*poll\.add\s*\(", open(nss).read()):
        luci.append("16_nss_offload.js has no poll.add (load never refreshes)")
    thermal_ok = False
    for aclp in glob.glob("files/usr/share/rpcd/acl.d/*.json"):
        t = open(aclp).read()
        if "/sys/devices/virtual/thermal" in t: thermal_ok = True
        if "/sys/class/thermal" in t and "/sys/devices/virtual/thermal" not in t:
            luci.append(f"{aclp}: thermal ACL missing virtual real path")
    if not thermal_ok:
        luci.append("no ACL grants /sys/devices/virtual/thermal (temperature cannot display)")
    for menup in glob.glob("files/usr/share/luci/menu.d/*.json"):
        for aclname in re.findall(r'"(luci-app-[a-z0-9-]+)"', open(menup).read()):
            if not os.path.exists(f"files/usr/share/rpcd/acl.d/{aclname}.json"):
                luci.append(f"{menup}: ACL {aclname} missing")

    # Hard gate (2026-12-17): custom tab titles and verdict words must go
    # through T() with the zh dictionary and document-lang fallback, the
    # same way Service Trim does; _('Firmware Update') shipped English
    # tab titles on all three projects, and CR/807 startup.js lagged JD.
    flash_p = "files/www/luci-static/resources/view/system/flash.js"
    startup_p = "files/www/luci-static/resources/view/system/startup.js"
    for p, need, forbid in (
        (flash_p, ["T('Firmware Update')", "document.documentElement.lang"],
         ["_('Firmware Update')"]),
        (startup_p, ["T('Service Trim')", "T(p[3])", "T('boot')",
                     "T('running')", "document.documentElement.lang",
                     '"unused":', '"used":', '"boot":', '"running":',
                     '"enabled":', '"disabled":', '"yes":', '"no":'],
         ["_('Service Trim')", "_(p[3])"]),
    ):
        if not os.path.exists(p):
            luci.append(f"{p} missing (custom tab page gone)")
            continue
        t = open(p).read()
        for s in need:
            if s not in t: luci.append(f"{p}: i18n marker missing {s}")
        for s in forbid:
            if s in t: luci.append(f"{p}: custom string bypasses T(): {s}")

    # Hard gate (2026-12-17): every fs.read/fs.exec path in overlay JS
    # must be granted in an ACL file; /proc/stat CPU usage shipped
    # without ACL and showed a permanent dash on device.
    acl_text = "".join(open(a).read() for a in glob.glob("files/usr/share/rpcd/acl.d/*.json"))
    for base, _, files in os.walk("files/www"):
        for f in files:
            if not f.endswith(".js"): continue
            p = os.path.join(base, f)
            for path in re.findall(r"fs\.(?:read|exec)\('([^']+)'", open(p, errors="ignore").read()):
                if path not in acl_text and path not in ("/etc/rc.local","/sbin/firstboot","/bin/tar","/sbin/reboot","/sbin/sysupgrade","/usr/bin/wget","/tmp/sysinfo/board_name","/etc/zwrt-version","/etc/sysupgrade.conf"):
                    luci.append(f"{p}: fs path {path} not granted in any ACL")
    report("luci", luci)

    rel = []
    if 'v="${v#*-}"' in wf: rel.append("old version parse v=${v#*-}")
    if "sed -E 's/^(ZWRT-" not in wf: rel.append("release version sed parse missing")
    for pat in re.findall(r'^\s+(\S+\*(?:factory|sysupgrade)\S*)\) echo', wf, re.M):
        if not pat.startswith("ZWRT-*-"): rel.append(f"FILE_LIST pattern not ZWRT-*-: {pat}")
    report("release-name", rel)

    # Hard gates (2026-12-23, three-failure review): mechanisms
    # 2/3-wiring/4/5. Master-izing feeds failed three times in the
    # formal pipeline because (2) the old branch value survived in
    # a second gate, (3) no dependency closure was checked before
    # compiling, (4) no trial build preceded the formal two-device
    # run, (5) Diagnose died on cd before printing anything.
    residue = []
    scan = ["feeds.conf", WORKFLOW, "scripts/check.py"]
    if os.path.exists("scripts/diy.sh"): scan.append("scripts/diy.sh")
    if os.path.isdir("configs"):
        scan += [f"configs/{f}" for f in sorted(os.listdir("configs"))
                 if f.endswith(".config")]
    if not os.path.exists("feeds.conf"):
        residue.append("feeds.conf missing (residue scan cannot pass empty)")
    for p in scan:
        if not os.path.exists(p):
            residue.append(f"{p} missing (residue scan cannot pass empty)")
            continue
        for i, line in enumerate(open(p, errors="ignore"), 1):
            if line.lstrip().startswith("#"): continue
            if re.search(r";openwrt-[0-9]", line):
                residue.append(f"{p}:{i}: old feed-branch policy residue: "
                               f"{line.strip()[:100]}")
            if (re.search(r"--branch\s+openwrt-[0-9]", line)
                    and "immortalwrt.git openwrt" not in line):
                residue.append(f"{p}:{i}: package clone on old branch: "
                               f"{line.strip()[:100]}")
    # Slim residue (2026-12-24): workflow required-sym lists must not
    # demand a slim-banned package (60xx trial failed FORK FEATURE
    # MISSING ca-certificates after slimming deleted it). Parse only
    # 'for sym in ...; do' blocks (continuations joined); comments
    # and sed-strip lines mentioning banned names are not demands.
    _banned_syms = ['wget-ssl', 'libopenssl3']
    _wf_lines = wf.splitlines()
    _i = 0
    while _i < len(_wf_lines):
        _m = re.search(r"for sym in\s+(.*)", _wf_lines[_i])
        if not _m or _wf_lines[_i].lstrip().startswith("#"):
            _i += 1
            continue
        _start = _i + 1
        _chunk = _m.group(1)
        while "; do" not in _chunk and _i + 1 < len(_wf_lines):
            _i += 1
            _chunk += " " + _wf_lines[_i].strip()
        _chunk = _chunk.split("; do")[0]
        for _tok in _chunk.replace("\\", " ").split():
            if _tok in _banned_syms:
                residue.append(f"{WORKFLOW}:{_start}: workflow required-sym "
                               f"list demands slim-banned package: {_tok}")
        _i += 1
    report("policy-residue", residue)

    trial = []
    if wf.count("      trial:") < 2:
        trial.append("workflow trial input missing in dispatch/call "
                     "(Actions trial-build gate gone)")
    rel_head = wf.split("\n  release:", 1)[1].split("steps:", 1)[0] \
        if "\n  release:" in wf else ""
    if "!inputs.trial" not in rel_head:
        trial.append("release job does not exclude trial builds "
                     "(trial must never publish)")
    report("trial-build", trial)

    depw = []
    if "check.py dep-closure openwrt" not in wf:
        depw.append("workflow has no dep-closure step before compiling "
                    "(dependency closure table gate gone)")
    report("dep-closure-wired", depw)

    diag = []
    m = re.search(r"- name: Diagnose failure\n(.*?)(?=\n  release:|\Z)",
                  wf, re.S)
    if not m:
        diag.append("Diagnose failure step missing")
    else:
        block = m.group(1)
        guarded = ("[ -d openwrt ]" in block or "[ ! -d openwrt ]" in block
                   or "cd openwrt ||" in block)
        if not guarded:
            diag.append("Diagnose step cds into openwrt unguarded; a "
                        "pre-clone failure makes Diagnose itself fail "
                        "and masks the main failure")
        if "set +e" not in block and "|| true" not in block:
            diag.append("Diagnose step can fail itself (no set +e / || true)")
    report("diagnose-tolerant", diag)

    # Slim gate (2026-12-24): removed groups must stay removed.
    slim = []
    _cfgs = sorted(glob.glob("configs/*.config"))
    if not _cfgs: slim.append("configs/ missing (slim gate cannot pass empty)")
    for _c in _cfgs:
        _t = open(_c).read()
        for _p in ['wget-ssl', 'libopenssl3']:
            if f"# CONFIG_PACKAGE_{_p} is not set" not in _t:
                slim.append(f"{_c}: slim pin missing for {_p}")
            if re.search(rf"^CONFIG_PACKAGE_{re.escape(_p)}=y", _t, re.M):
                slim.append(f"{_c}: slimmed package {_p} selected again")
        for _p in ['ca-bundle', 'luci-theme-argon']:
            if not re.search(rf"^CONFIG_PACKAGE_{re.escape(_p)}=y", _t, re.M):
                slim.append(f"{_c}: kept package {_p} no longer selected (slim gate)")
    if "argon wget-ssl dependency stripped" not in wf:
        slim.append("workflow lost argon wget-ssl strip (libopenssl group returns)")
    report("slim", slim)

    # Hard gate (2026-12-24): update worker must spawn via setsid
    # (32 success chain; 36 dropped it, 6018 eMMC online update
    # then rebooted unflashed). Bare spawn must fail here.
    upd = []
    _upd_p = "files/usr/sbin/zwrt-update"
    if not os.path.isfile(_upd_p) or os.path.getsize(_upd_p) == 0:
        upd.append(f"{_upd_p} missing/empty (update-setsid gate cannot pass empty)")
    else:
        _code = "\n".join(l for l in open(_upd_p).read().splitlines()
                          if not l.lstrip().startswith("#"))
        if not re.search(r'^\s*setsid\s+"\$0"\s+"\$1"\s+"\$2"\s+"\$3"\s+bg\s+</dev/null\s+>>"\$LOG"\s+2>&1\s+&\s*$', _code, re.M):
            upd.append("zwrt-update worker not spawned via setsid (32 success chain)")
        if re.search(r'^\s*"\$0"\s+"\$1".*\bbg\b.*&\s*$', _code, re.M):
            upd.append("zwrt-update worker spawned bare without setsid")
        if not re.search(r'^echo \$\$ > "\$LOCK/pid"$', _code, re.M):
            upd.append("zwrt-update worker does not write own pid (setsid may fork; $! is wrapper)")
        if 'echo $! > "$LOCK/pid"' in _code:
            upd.append("zwrt-update launcher writes $! as worker pid (setsid may fork)")
    # Hard gate (2026-12-24): flash.js handleSysupgrade chain must
    # keep the upstream sysupgrade --test step producing res[2];
    # an empty then swallows [reply,res] and the modal hangs at
    # "Verifying" (6018 device). Catch must hide the modal.
    fc = []
    _fp = "files/www/luci-static/resources/view/system/flash.js"
    if not os.path.isfile(_fp) or os.path.getsize(_fp) == 0:
        fc.append(f"{_fp} missing/empty (flash-chain gate cannot pass empty)")
    else:
        _ft = open(_fp).read()
        if "fs.exec('/sbin/sysupgrade', [ '--test', '/tmp/firmware.bin' ])" not in _ft:
            fc.append("flash.js sysupgrade --test step missing (res[2] dangling)")
        if "reply.push(res); return reply;" not in _ft:
            fc.append("flash.js reply.push(res) missing (chain shape broken)")
        if re.search(r"function\(btn, reply\) \{\s*\}", _ft):
            fc.append("flash.js empty then swallows chain value")
        if "ui.hideModal(); ui.addNotification" not in _ft:
            fc.append("flash.js catch does not hide modal on failure")
    report("flash-chain", fc)
    report("update-setsid", upd)

    # Inline-sed result gate (2026-12-25 sweep): every workflow
    # sed -i must be followed by an assertion on its result, so a
    # silent no-op sed fails the build instead of shipping. The
    # markers are the assertion error strings; deleting an
    # assertion (or its sed) fails here. Mutation-tested.
    ised = []
    for _m in ['gitmirror mirror still in download.pl after sed', 'nss_ref injection failed', 'NSS firmware swap failed', 'expected exactly one 4-bit strength', 'wget-ssl dependency remains after strip']:
        if _m not in wf:
            ised.append(f"workflow inline-sed result assertion missing: {_m}")
    if wf.count("sed -i") > 5:
        ised.append(f"workflow has {wf.count('sed -i')} inline sed -i, "
                    f"only 5 inline sed gated; "
                    f"add an assertion + marker for the new sed")
    report("inline-sed-results", ised)

    failed = [n for n, p in results if p]
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write("## Repo check\n\n| Check | Result |\n|---|---|\n")
            for n, p in results:
                f.write(f"| {n} | {'FAIL: ' + '; '.join(p) if p else 'PASS'} |\n")

    state_files = [WORKFLOW, "feeds.conf", "scripts/check.py"]
    if os.path.isdir("configs"):
        state_files += [f"configs/{f}" for f in sorted(os.listdir("configs"))
                        if f.endswith(".config")]
    _h = hashlib.sha256()
    _n = 0
    for p in sorted(state_files):
        if os.path.exists(p):
            _h.update(p.encode()); _h.update(open(p, "rb").read()); _n += 1
    print(f"STATE repo-check files={_n} sha256={_h.hexdigest()}")
    print("REPO CHECK:", "FAIL " + ",".join(failed) if failed else "ALL PASS")
    return 1 if failed else 0


def cmd_patches(argv):
    repo, ow = ".", (argv[1] if len(argv)>1 else "openwrt")
    fails=[]
    def lines(p, sign):
        return [l[1:].strip() for l in open(p,errors="ignore") if l.startswith(sign) and not l.startswith(sign*3)]
    base_patches = glob.glob(f"{ow}/package/**/patches/*.patch", recursive=True)+glob.glob(f"{ow}/target/**/patches*/*.patch", recursive=True)
    base_targets = {}
    for base in base_patches:
        bt = re.findall(r'^\+\+\+ b/(.+)$', open(base,errors="ignore").read(), re.M)
        base_targets[base] = set(os.path.basename(t) for t in bt)
    for patch in sorted(glob.glob("patches/*.patch")):
        added, removed = lines(patch,'+'), lines(patch,'-')
        targets = re.findall(r'^\+\+\+ b/(.+)$', open(patch,errors="ignore").read(), re.M)
        # base patches anywhere in tree with same target basename
        tnames = set(os.path.basename(t) for t in targets)
        for base in base_patches:
            if os.path.basename(base)==os.path.basename(patch): continue
            if not tnames & base_targets[base]: continue
            b_added, b_removed = lines(base,'+'), lines(base,'-')
            dup=[a for a in added if len(a.strip())>12 and a in b_added]
            broken=[r for r in removed if len(r.strip())>12 and r in b_removed]
            if dup: fails.append(f"{patch} duplicates {base}: {dup[:2]}")
            if broken: fails.append(f"{patch} context broken by {base}: {broken[:2]}")
    for f in fails: print("FAIL",f)
    print(f"PATCH CHECK: {'ALL PASS' if not fails else str(len(fails))+' FAIL'}")
    return 1 if fails else 0


ALLOWLIST = {
    # M81 has no ipq-wifi package by design: its board-2.bin files
    # ship via the files overlay, fetched at build time from
    # hzyitc/openwrt-redmi-ax3000 and sha256-verified in the workflow.
    "xiaomi_cr8808": {"ipq-wifi-xiaomi_cr8806"},
}


def norm(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _devpkg_main(config_path, targetinfo_path, device):
    try:
        selected = set()
        with open(config_path) as f:
            for line in f:
                m = re.match(r"^(CONFIG_\S+)=([ym])$", line.strip())
                if m:
                    selected.add(m.group(1))
    except OSError:
        # Empty/missing never passes (2026-12-25 sweep): a missing
        # .config means the gate checked nothing.
        print(f"::error::DEVICE-PACKAGE CHECK: .config missing/unreadable: {config_path}")
        return 1
    try:
        with open(targetinfo_path) as f:
            text = f.read()
    except OSError:
        print(f"::error::DEVICE-PACKAGE CHECK: targetinfo missing/unreadable: {targetinfo_path}")
        return 1

    dev_norm = norm(device)
    allowed = ALLOWLIST.get(device, set())
    missing = 0
    matched = 0
    for block in re.split(r"\n\s*\n", text):
        name = None
        pkgs = None
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            key = key.strip()
            val = val.strip()
            if key in ("Target-Profile-Name", "Target-Profile"):
                name = val
            elif key == "Target-Profile-Packages":
                pkgs = val.split()
        if not name:
            continue
        n = norm(name)
        # Enabled profile = its name matches this build's device.
        if not n or (n not in dev_norm and dev_norm not in n):
            continue
        matched += 1
        if not pkgs:
            print(f"::error::DEVICE-PACKAGE CHECK: profile {name} "
                  f"lists no packages (empty result)")
            return 1
        for pkg in pkgs:
            if pkg.startswith("-"):
                continue  # negative selection: package to remove
            sym = "CONFIG_PACKAGE_" + pkg
            if sym not in selected:
                if pkg in allowed:
                    print(f"device-package check: {pkg} not selected "
                          f"(allowlisted for {device})")
                    continue
                print(f"::error::DEVICE PACKAGE NOT SELECTED: {pkg} "
                      f"(profile {name})")
                missing += 1
    if not matched:
        print(f"::error::DEVICE-PACKAGE CHECK: no profile in "
              f"{targetinfo_path} matches device {device} (empty result)")
        return 1
    if missing:
        print(f"device-package check: {missing} device package(s) "
              f"missing for {device}")
        return 1
    print("device-package check: no missing packages")
    return 0




def cmd_device_packages(argv):
    if len(argv) != 4:
        print("usage: check.py device-packages <config> <targetinfo> <device>")
        return 2
    return _devpkg_main(argv[1], argv[2], argv[3])


def cmd_artifact(argv):
    ow = argv[1] if len(argv) > 1 else "openwrt"
    fails, passes = [], []
    def check(name, ok, detail=""):
        (passes if ok else fails).append(f"{name} {detail}".strip())
    # manifest
    mans = glob.glob(f"{ow}/bin/targets/*/*/*.manifest")
    check("manifest-exists", bool(mans), str(mans))
    manifest = set()
    for m in mans:
        for line in open(m, errors="ignore"):
            manifest.add(line.split(" - ")[0].strip())
    check("manifest-nonempty", len(manifest) > 50, f"{len(manifest)} packages")
    _banned = {'wget-ssl', 'libopenssl3'}
    # Result gates (2026-12-24, guard class C): assert the shipped
    # result, not upstream Makefile shape. Empty/missing = FAIL.
    check("result:uclient-fetch-in-manifest", "uclient-fetch" in manifest)
    check("result:wget-ssl-absent", "wget-ssl" not in manifest)
    # Adblock removed 2026-12-25 (roy, 5018 only): absence is
    # the protected result; presence in manifest = FAIL.
    for _pkg in ("adblock", "luci-app-adblock",
                 "luci-i18n-adblock-zh-cn", "dnsmasq-full"):
        check(f"result:{_pkg}-absent", _pkg not in manifest)
    check("result:dnsmasq-in-manifest", "dnsmasq" in manifest)
    check("slim-banned-absent", not (_banned & manifest), "present: " + ",".join(sorted(_banned & manifest)))
    # selected packages present in manifest (skip virtual/config-only)
    cfg = open(f"{ow}/.config", errors="ignore").read() if os.path.exists(f"{ow}/.config") else ""
    selected = re.findall(r"^CONFIG_PACKAGE_([A-Za-z0-9_.+-]+)=y", cfg, re.M)
    missing = [p for p in selected if p.startswith("luci-app-") and "_INCLUDE_" not in p and p not in manifest and p != "luci-app-argon-config"]
    # kmod names differ (kmod-foo vs foo); report only non-kmod missing
    check("selected-packages-in-manifest", not missing, "missing: " + ",".join(missing[:20]))
    # rootfs
    roots = glob.glob(f"{ow}/build_dir/target-*/root-*")
    check("rootfs-exists", bool(roots))
    root = roots[0] if roots else ""
    def rf(p): return os.path.join(root, p) if root else ""
    # Update relay result: presets/custom must ship, dead
    # ghfast must not; missing marker = FAIL. (Adblock mirror
    # markers removed with the package, 2026-12-25.)
    for rel, markers in [
        ("www/luci-static/resources/view/system/flash.js",
         ["hk.gh-proxy.org", "gh-proxy.org", "cdn.gh-proxy.org",
          "relayPrefix"]),
    ]:
        p = rf(rel)
        body = open(p, errors="ignore").read() if root and os.path.exists(p) else ""
        check(f"result:relay:{rel}",
              bool(body) and all(m in body for m in markers)
              and "ghfast" not in body)
    # Adblock absence in rootfs (2026-12-25): preset, script and
    # LuCI view must not ship; cleanup migration must ship.
    for rel in ("etc/config/adblock", "usr/bin/adblock.sh",
                "www/luci-static/resources/view/adblock/overview.js"):
        check(f"result:absent:{rel}",
              bool(root) and not os.path.exists(rf(rel)))
    _boot = rf("etc/init.d/zwrt-boot")
    _boot_body = open(_boot, errors="ignore").read() if root and os.path.exists(_boot) else ""
    check("result:adblock-cleanup-in-zwrt-boot",
          "adblock_cleanup" in _boot_body and "stale_migrate" in _boot_body and "fix_fstab" in _boot_body
          and "adb_fetchcmd" not in _boot_body)

    # Login-shell result gate (2026-12-24): profile/banner must
    # ship with install placeholders replaced and the exact PATH;
    # missing file = FAIL, never pass. (60xx shipped literal
    # %PATH% via an overlay; same result asserted here.)
    for rel in ("etc/profile", "etc/banner"):
        check(f"result:present:{rel}", bool(root) and os.path.exists(rf(rel)))
    if root and os.path.exists(rf("etc/profile")):
        t = open(rf("etc/profile"), errors="ignore").read()
        check("result:profile-path",
              "%PATH%" not in t
              and 'export PATH="/usr/sbin:/usr/bin:/sbin:/bin"' in t)
    if root and os.path.exists(rf("etc/banner")):
        t = open(rf("etc/banner"), errors="ignore").read()
        check("result:banner-no-placeholder",
              "W I R E L E S S" in t and not re.search(r"%[DVC]\b", t))
    for rel in ["etc/init.d/zwrt-boot", "etc/sysctl.conf"]:
        p = rf(rel)
        check(f"rootfs:{rel}", os.path.exists(p))
        if rel.startswith("etc/init.d") and os.path.exists(p):
            check(f"exec:{rel}", os.access(p, os.X_OK))
    wp = rf("etc/init.d/zwrt-boot")
    if os.path.exists(wp):
        t = open(wp, errors="ignore").read()
        # Quoted UCI values are only a bug in the wifi preset (the
        # 26-1 unflashable beta); first_boot legitimately quotes
        # timezone/hostname values, so scope the check to the preset.
        preset = re.search(r"apply_iface\(\) \{.*?^\}", t, re.M | re.S)
        preset = preset.group(0) if preset else ""
        for fn in ("wifi_preset", "keep_multicast"):
            m = re.search(fn + r"\(\) \{.*?^\}", t, re.M | re.S)
            preset += m.group(0) if m else ""
        check("zwrt-boot-no-quoted-uci", bool(preset) and not re.search(r"uci set \S+='", preset))
        check("zwrt-boot-ssid", "ZWRT" in t)
    sc = rf("etc/sysctl.conf")
    if os.path.exists(sc):
        t = open(sc, errors="ignore").read()
        check("sysctl-bbr", "tcp_congestion_control" in t or "bbr" in t)
    if os.path.exists(wp):
        check("hostname-zwrt", "hostname='ZWRT'" in open(wp, errors="ignore").read())
    js = rf("www/luci-static/resources/view/system/flash.js")
    check("update-check-js-exists", os.path.exists(js))
    if os.path.exists(js):
        t = open(js, errors="ignore").read()
        check("update-check-js", "releases/latest" in t)
    for p in passes: print(f"PASS {p}")
    for f in fails: print(f"FAIL {f}")
    print(f"ARTIFACT CHECK: {'ALL PASS' if not fails else str(len(fails))+' FAIL'} ({len(passes)} pass)")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write("\n## Artifact check\n\n| Check | Result |\n|---|---|\n")
            for p in passes: fh.write(f"| {p} | PASS |\n")
            for f in fails: fh.write(f"| {f} | FAIL |\n")
    return 1 if fails else 0


PEB_SIZE = 131072
EC_MAGIC = 0x55424923
VID_MAGIC = 0x55424921
LAYOUT_VOLID = 0x7FFFEFFF
VTBL_REC = 172
DEFAULT_MAX = 0x7480000  # merged rootfs partition size


def fail(msg):
    print(f"FACTORY UBI FAILED: {msg}")
    sys.exit(1)


def parse_ec(buf):
    magic, = struct.unpack(">I", buf[0:4])
    if magic != EC_MAGIC:
        return None
    ec, vid_off, data_off = struct.unpack(">QII", buf[8:24])
    return dict(ec=ec, vid_hdr_offset=vid_off, data_offset=data_off)


def parse_vid(buf):
    magic, = struct.unpack(">I", buf[0:4])
    if magic != VID_MAGIC:
        return None
    vol_id, lnum, data_size = struct.unpack(">III", buf[8:20])
    return dict(vol_id=vol_id, lnum=lnum, data_size=data_size)


def _verify_main(path, max_bytes):
    try:
        data = open(path, "rb").read()
    except OSError as e:
        fail(f"cannot read {path}: {e}")
    size = len(data)
    print(f"file: {path}")
    print(f"size: {size} bytes ({size / 1048576:.3f} MiB)")
    if size == 0:
        fail("empty file")
    if size % PEB_SIZE != 0:
        fail(f"size {size} is not a multiple of PEB size {PEB_SIZE} "
             f"(trailing {size % PEB_SIZE} bytes)")
    if size > max_bytes:
        fail(f"size {size} exceeds merged rootfs partition {max_bytes} "
             f"({max_bytes / 1048576:.1f} MiB)")
    npeb = size // PEB_SIZE
    print(f"PEBs: {npeb} x {PEB_SIZE}")

    vols = {}  # vol_id -> {lnum: data_nonempty_bool}
    bad = []
    empty = 0
    first_ec = None
    for i in range(npeb):
        peb = data[i * PEB_SIZE:(i + 1) * PEB_SIZE]
        if peb == b"\xff" * PEB_SIZE:
            empty += 1
            continue
        ec = parse_ec(peb[:64])
        if ec is None:
            bad.append(i)
            continue
        if first_ec is None:
            first_ec = ec
        vid = parse_vid(peb[ec["vid_hdr_offset"]:ec["vid_hdr_offset"] + 64])
        if vid is None:
            bad.append(i)
            continue
        # NOTE: ubinize writes VID data_size=0 for every volume, so
        # data_size cannot prove emptiness. Instead, record whether
        # the LEB's data area holds any non-0xFF byte.
        off = ec["data_offset"]
        nonempty = peb[off:] != b"\xff" * (PEB_SIZE - off)
        vols.setdefault(vid["vol_id"], {})[vid["lnum"]] = nonempty
    if bad:
        fail(f"{len(bad)} non-empty PEB(s) without valid EC/VID headers, "
             f"first at PEB {bad[0]}")
    print(f"empty PEBs: {empty}, bad PEBs: 0")
    if first_ec is None:
        fail("no non-empty PEB found (all 0xFF)")

    # Volume table from the layout volume's LEB data (lnum order).
    layout = vols.get(LAYOUT_VOLID)
    if not layout:
        fail("layout volume 0x7fffefff missing")
    layout_data = b""
    for i in range(npeb):
        peb = data[i * PEB_SIZE:(i + 1) * PEB_SIZE]
        if peb == b"\xff" * PEB_SIZE:
            continue
        ec = parse_ec(peb[:64])
        if ec is None:
            continue
        vid = parse_vid(peb[ec["vid_hdr_offset"]:ec["vid_hdr_offset"] + 64])
        if vid and vid["vol_id"] == LAYOUT_VOLID:
            # NOTE: layout LEBs carry data_size=0 in their VID headers
            # even though the table data is present at data_offset, so
            # take the full LEB data area instead of trusting data_size.
            off = ec["data_offset"]
            layout_data += peb[off:PEB_SIZE]
    table = {}  # vol_id (table index) -> name
    for idx in range(128):
        rec = layout_data[idx * VTBL_REC:(idx + 1) * VTBL_REC]
        if len(rec) < VTBL_REC:
            break
        reserved, = struct.unpack(">I", rec[0:4])
        name_len, = struct.unpack(">H", rec[14:16])
        if reserved == 0 and name_len == 0:
            continue  # empty slot
        if name_len == 0 or name_len > 127:
            continue  # padding or corrupt record
        raw = rec[16:16 + name_len]
        try:
            name = raw.decode("ascii")
        except UnicodeDecodeError:
            continue
        if not all(32 <= ord(c) < 127 for c in name):
            continue
        table[idx] = name
    print(f"volume table: {table}")
    if not table:
        fail("volume table parsed to zero named volumes")

    # Per-volume inventory, resolved by table name.
    by_name = {}
    for vid_id, lnums in vols.items():
        if vid_id == LAYOUT_VOLID:
            continue
        name = table.get(vid_id, f"<unnamed 0x{vid_id:x}>")
        has_data = any(lnums.values())
        by_name[name] = (len(lnums), has_data)
        print(f"  volume {name!r}: {len(lnums)} LEBs, "
              f"data present: {'yes' if has_data else 'NO'}")
    for required in ("kernel", "rootfs"):
        entry = by_name.get(required)
        if entry is None:
            fail(f"required volume {required!r} missing from image")
        nleb, has_data = entry
        if nleb < 1 or not has_data:
            fail(f"required volume {required!r} is empty "
                 f"({nleb} LEBs, data present: {has_data})")

    # Informational: kernel container magic (FIT expected, not gated).
    kern_id = None
    for idx, name in table.items():
        if name == "kernel":
            kern_id = idx
            break
    if kern_id is not None and kern_id in vols:
        first_lnum = min(vols[kern_id])
        for i in range(npeb):
            peb = data[i * PEB_SIZE:(i + 1) * PEB_SIZE]
            if peb == b"\xff" * PEB_SIZE:
                continue
            ec = parse_ec(peb[:64])
            if ec is None:
                continue
            v2 = parse_vid(peb[ec["vid_hdr_offset"]:ec["vid_hdr_offset"] + 64])
            if v2 and v2["vol_id"] == kern_id and v2["lnum"] == first_lnum:
                head = peb[ec["data_offset"]:ec["data_offset"] + 4]
                print(f"kernel volume first 4 bytes: {head.hex()} "
                      f"({'FIT magic' if head == bytes.fromhex('d00dfeed') else 'not FIT magic, informational only'})")
                break

    print("FACTORY UBI OK")




def _sysupgrade_tar_errors(path):
    """Deep-verify a sysupgrade tar (all three projects ship this
    shape, measured on published images 2026-12-25): exactly one
    sysupgrade-<board>/ dir holding CONTROL (BOARD=<board>),
    kernel (FIT) and root (squashfs), all non-empty. Returns a
    list of errors; empty = pass. Missing/unreadable = error,
    never pass."""
    errs = []
    if not os.path.isfile(path):
        return [f"sysupgrade image missing: {path}"]
    if os.path.getsize(path) < 1024 * 1024:
        errs.append(f"sysupgrade image too small (<1 MiB): {path}")
    try:
        tf = tarfile.open(path)
        members = tf.getmembers()
    except Exception as e:
        return errs + [f"sysupgrade is not a readable tar: {path}: {e}"]
    with tf:
        files = {m.name.rstrip("/"): m for m in members if m.isfile()}
        boards = sorted({n.split("/")[0] for n in files
                         if n.startswith("sysupgrade-")})
        if len(boards) != 1:
            errs.append(f"sysupgrade tar board dirs {boards}, expected exactly one")
            return errs
        board_dir = boards[0]
        board = board_dir[len("sysupgrade-"):]
        for leaf, magic, label in (("kernel", bytes.fromhex("d00dfeed"), "FIT"),
                                   ("root", b"hsqs", "squashfs")):
            m = files.get(f"{board_dir}/{leaf}")
            if m is None or m.size < 1024 * 1024:
                errs.append(f"sysupgrade {leaf} missing/too small "
                            f"({0 if m is None else m.size} bytes)")
                continue
            head = tf.extractfile(m).read(4)
            if head != magic:
                errs.append(f"sysupgrade {leaf} is not {label} "
                            f"(magic {head.hex()})")
        m = files.get(f"{board_dir}/CONTROL")
        if m is None or m.size == 0:
            errs.append("sysupgrade CONTROL missing/empty")
        else:
            body = tf.extractfile(m).read().decode(errors="ignore")
            if f"BOARD={board}" not in body.splitlines():
                errs.append(f"sysupgrade CONTROL BOARD mismatch: {body!r} "
                            f"vs dir {board_dir}")
    return errs


def cmd_verify(argv):
    # Both published images are verified (2026-12-25 sweep):
    # factory.ubi deep UBI check + sysupgrade tar deep check.
    if len(argv) < 3:
        print("usage: check.py verify <factory.ubi> <sysupgrade.bin> [max_bytes]"); return 2
    max_b = int(argv[3], 0) if len(argv) > 3 else DEFAULT_MAX
    _verify_main(argv[1], max_b)
    errs = _sysupgrade_tar_errors(argv[2])
    for e in errs:
        print(f"SYSUPGRADE FAILED: {e}")
    if errs:
        return 1
    print("SYSUPGRADE TAR OK")
    return 0


def cmd_filter_noise(argv):
    DROP = re.compile(r"^(WARNING: (Makefile .* (build )?dependency on .* does not exist|No feed for (?:source )?package (?:['\"][^'\"]+['\"]|[^\s]+) found\.?)|.*does not support (CSS|JavaScript|Lua) source minification|ERROR: please fix feeds/packages/\S+/Makefile - see logs/feeds/packages/\S+/dump\.txt for details)$")
    count = 0
    skip_block = False
    for line in sys.stdin:
        if "error: recursive dependency detected" in line:
            skip_block = True; count += 1; continue
        if skip_block:
            if line.strip() == "" or line.startswith(("tmp/", "feeds/", "\t", "For a resolution", "subsection")):
                continue
            skip_block = False
        line = re.sub(r"(done)WARNING: Makefile .* does not exist", r"\1", line)
        if DROP.match(line.strip()):
            count += 1; continue
        sys.stdout.write(line)
    if count:
        print(f"(filtered {count} known feed-scan noise lines; see scripts/check.py filter-noise)")
    return 0


# --- upstream watch (was .github/scripts/upstream-watch.py) ---

WATCH_API = "https://api.github.com"
WATCH_STATE_PATH = ".github/upstream-state.json"

WATCH_BASE = {
    "repo": "kuncy7/openwrt-nss-edma",
    "branch": "c3po-tag-8021q",
    "label": "base tree (kuncy7/openwrt-nss-edma)",
}
WATCH_NSS = {
    "repo": "kuncy7/nss-packages",
    "branch": "ipq50xx-rebase",
    "label": "WATCH_NSS feed (kuncy7/nss-packages)",
    # feeds.conf line: src-git nss https://github.com/kuncy7/nss-packages.git^<sha>
    "feeds_re": re.compile(
        r"(src-git\s+nss\s+https://github\.com/kuncy7/nss-packages\.git\^)[0-9a-f]{40}"),
}


def _watch_api(method, url, token, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def _watch_latest_commit(repo, branch, token):
    url = (f"{WATCH_API}/repos/{repo}/commits"
           f"?sha={branch}&per_page=1")
    commits = _watch_api("GET", url, token)
    return commits[0]["sha"] if commits else None


def _watch_commits_between(repo, base_sha, head_sha, token, limit=20):
    url = (f"{WATCH_API}/repos/{repo}/compare/{base_sha}...{head_sha}")
    try:
        cmp_ = _watch_api("GET", url, token)
    except urllib.error.HTTPError:
        return []
    out = []
    for c in (cmp_.get("commits") or [])[:limit]:
        out.append({
            "sha": c["sha"][:12],
            "date": c["commit"]["committer"]["date"][:10],
            "msg": c["commit"]["message"].splitlines()[0],
            "url": c["html_url"],
        })
    return out


def _watch_get_ref(repo_full, branch, token):
    return _watch_api("GET", f"{WATCH_API}/repos/{repo_full}/git/refs/heads/{branch}", token)


def _watch_update_ref(repo_full, branch, sha, token, force=True):
    return _watch_api("PATCH", f"{WATCH_API}/repos/{repo_full}/git/refs/heads/{branch}",
               token, {"sha": sha, "force": force})


def _watch_get_file(repo_full, path, ref, token):
    url = (f"{WATCH_API}/repos/{repo_full}/contents/{urllib.parse.quote(path)}"
           f"?ref={urllib.parse.quote(ref)}")
    return _watch_api("GET", url, token)


def _watch_put_file(repo_full, path, branch, content, sha, message, token):
    url = f"{WATCH_API}/repos/{repo_full}/contents/{urllib.parse.quote(path)}"
    return _watch_api("PUT", url, token, {
        "message": message, "content": base64.b64encode(
            content.encode()).decode(),
        "sha": sha, "branch": branch,
    })


def _watch_output(changed, new_base="", new_nss=""):
    out = os.environ.get("GITHUB_OUTPUT", "")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
            f.write(f"base_ref={new_base}\n")
            f.write(f"nss_ref={new_nss}\n")


def _watch_main():
    token = os.environ.get("GITHUB_TOKEN", "")
    repo_full = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo_full or not token:
        print("GITHUB_TOKEN / GITHUB_REPOSITORY not set", file=sys.stderr)
        return 1

    try:
        with open(WATCH_STATE_PATH, encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        print("No state file; nothing to compare.", file=sys.stderr)
        return 1
    old_base = state.get("base_sha")
    old_nss = state.get("nss_sha")
    if not old_base or not old_nss:
        print("State file incomplete.", file=sys.stderr)
        return 1

    new_base = _watch_latest_commit(WATCH_BASE["repo"], WATCH_BASE["branch"], token)
    new_nss = _watch_latest_commit(WATCH_NSS["repo"], WATCH_NSS["branch"], token)
    if not new_base or not new_nss:
        print("Could not read upstream HEADs.", file=sys.stderr)
        return 1

    base_moved = new_base != old_base
    nss_moved = new_nss != old_nss
    print(f"base: {old_base[:12]} -> {new_base[:12]} moved={base_moved}")
    print(f"nss:  {old_nss[:12]} -> {new_nss[:12]} moved={nss_moved}")
    if not base_moved and not nss_moved:
        print("No upstream changes.")
        _watch_output(False)
        return 0

    # No dispatch here: a build dispatched with GITHUB_TOKEN gets a
    # token whose release creation is refused (403, observed
    # 2026-12-21). The caller workflow builds the beta in the same
    # run via workflow_call; this script only reports the move.
    _watch_output(True, new_base, new_nss)

    # 4. Open an Issue listing the upstream changes.
    lines = [
        "Upstream moved; a beta prerelease build runs in the same "
        "upstream-watch run on `main` (channel=beta, latest upstream HEADs).",
        "",
        "This is a beta prerelease only; stable pins are unchanged. "
        "Flash and test it; updating the stable pins needs your "
        "confirmation after testing.",
        "",
    ]
    if base_moved:
        lines.append(f"## {WATCH_BASE['label']}")
        lines.append(f"{old_base[:12]} -> {new_base[:12]}")
        for c in _watch_commits_between(WATCH_BASE["repo"], old_base, new_base, token):
            lines.append(f"- {c['date']} `{c['sha']}` {c['msg']} ({c['url']})")
        lines.append("")
    if nss_moved:
        lines.append(f"## {WATCH_NSS['label']}")
        lines.append(f"{old_nss[:12]} -> {new_nss[:12]} (beta built with this NSS HEAD)")
        for c in _watch_commits_between(WATCH_NSS["repo"], old_nss, new_nss, token):
            lines.append(f"- {c['date']} `{c['sha']}` {c['msg']} ({c['url']})")
        lines.append("")
    body = "\n".join(lines)
    title = f"Upstream moved, beta triggered ({date.today().isoformat()})"
    try:
        _watch_api("POST", f"{WATCH_API}/repos/{repo_full}/labels", token, {
            "name": "upstream-watch", "color": "0e8a16",
            "description": "Upstream source moved; beta triggered",
        })
    except urllib.error.HTTPError:
        pass
    issue = _watch_api("POST", f"{WATCH_API}/repos/{repo_full}/issues", token, {
        "title": title, "body": body, "labels": ["upstream-watch"],
    })
    print(f"Issue opened: {issue.get('html_url')}")

    # 5. Record the new HEADs.
    with open(WATCH_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"base_sha": new_base, "nss_sha": new_nss}, f, indent=2)
        f.write("\n")
    return 0


def cmd_upstream_watch(argv):
    return _watch_main()



def cmd_prepush(argv):
    """Mechanism 1 (2026-12-23): before pushing, run the FULL repo
    gate on the REAL tree and record the checked state (STATE line
    from cmd_repo). A synthetic/incomplete tree fails here instead
    of passing mutation tests that never touched real files."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    required = ["feeds.conf", "configs", "files", ".github/workflows",
                "scripts/check.py"]
    missing = [r for r in required
               if not os.path.exists(os.path.join(root, r))]
    cfg = os.path.join(root, "configs")
    if os.path.isdir(cfg) and not any(f.endswith(".config")
                                      for f in os.listdir(cfg)):
        missing.append("configs/*.config (none)")
    if missing:
        print("FAIL prepush: incomplete/synthetic tree, real-repo "
              f"full gate cannot run: {', '.join(missing)}")
        return 1
    rc = cmd_repo(argv)
    print("PREPUSH:", "FAIL push blocked" if rc
          else "PASS real-repo full gate")
    return rc


def cmd_dep_closure(argv):
    """Mechanism 3 (2026-12-23): dependency closure table for the
    packages the device configs explicitly select, against the
    actual feed tree. Catches the run-51236859853 class statically:
    a selected package whose config defaults select a package that
    needs a target capability this router lacks (ffmpeg LIBDRM ->
    libdrm -> VIDEO_SUPPORT), unless the device config explicitly
    turns that config symbol off. Unindexed packages (generated
    variants) are listed, not failed; an empty index or empty
    selection fails. Static narrowing only -- the trial build
    (mechanism 4) is the compile proof."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tree = argv[1] if len(argv) > 1 else "openwrt"
    if not os.path.isabs(tree):
        tree = os.path.join(os.getcwd(), tree)
    cfgdir = os.path.join(root, "configs")
    configs = sorted(f for f in os.listdir(cfgdir)
                     if f.endswith(".config")) if os.path.isdir(cfgdir) else []
    if not configs:
        print("FAIL dep-closure: no configs/*.config (cannot pass empty)")
        return 1
    if not os.path.isdir(tree):
        print(f"FAIL dep-closure: feed tree missing: {tree}")
        return 1
    CAPS = ("@VIDEO_SUPPORT", "@DISPLAY_SUPPORT")
    index = {}          # pkg -> {"deps": [...], "caps": [...]}
    default_selects = {}  # pkg -> [(config_sym, selected_pkg)]
    mkfiles = []
    for base in (os.path.join(tree, "feeds"), os.path.join(tree, "package")):
        for dirpath, _dirs, files in os.walk(base):
            if "Makefile" in files:
                mkfiles.append(os.path.join(dirpath, "Makefile"))
            for f in files:
                if f.endswith(".mk"):
                    mkfiles.append(os.path.join(dirpath, f))
    for mk in mkfiles:
        try:
            text = open(mk, errors="ignore").read()
        except OSError:
            continue
        text = text.replace("\\\n", " ")
        for name, is_cfg, body in re.findall(
                r"define (?:Package|KernelPackage)/([A-Za-z0-9_.+-]+)"
                r"(/config)?\n(.*?)\nendef", text, re.S):
            pkg = name
            if is_cfg:
                for sym, chunk in re.findall(
                        r"(?m)^\s*config\s+([A-Z0-9_]+)\s*$(.*?)(?=^\s*config\s|\Z)",
                        body, re.S):
                    if re.search(r"(?m)^\s*default\s+y\b", chunk):
                        for sel in re.findall(r"select\s+PACKAGE_([A-Za-z0-9_.+-]+)",
                                              chunk):
                            default_selects.setdefault(pkg, []).append((sym, sel))
                continue
            entry = index.setdefault(pkg, {"deps": [], "caps": []})
            dm = re.search(r"(?m)^\s*DEPENDS\s*[:+]?=\s*(.*)$", body)
            if dm:
                for tok in dm.group(1).split():
                    if tok in CAPS:
                        entry["caps"].append(tok)
                    elif tok.startswith(("+", "@")) or re.match(
                            r"^[A-Za-z0-9_.+-]+$", tok):
                        entry["deps"].append(tok)
            pm = re.search(r"(?m)^\s*PROVIDES\s*[:+]?=\s*(.*)$", body)
            if pm:
                for alias in pm.group(1).split():
                    index.setdefault(alias, entry)
    if not index:
        print("FAIL dep-closure: package index empty (no feed Makefiles)")
        return 1
    problems = []
    for cfgname in configs:
        text = open(os.path.join(cfgdir, cfgname)).read()
        selected = sorted(set(re.findall(
            r"(?m)^CONFIG_PACKAGE_([A-Za-z0-9_.+-]+)=y$", text)))
        off = set(re.findall(r"(?m)^# CONFIG_([A-Z0-9_]+) is not set$", text))
        if not selected:
            problems.append(f"configs/{cfgname}: no package selected "
                            "(dep-closure cannot pass empty)")
            continue
        reached, queue, unindexed = set(), list(selected), set()
        while queue:
            pkg = queue.pop()
            if pkg in reached:
                continue
            reached.add(pkg)
            entry = index.get(pkg)
            if entry is None:
                unindexed.add(pkg)
                continue
            for cap in entry["caps"]:
                problems.append(
                    f"configs/{cfgname}: {pkg} needs {cap}, absent on "
                    "this router target (unselectable, defconfig drops it)")
            for tok in entry["deps"]:
                dep = tok.lstrip("+")
                if ":" in dep:
                    cond, dep = dep.split(":", 1)
                    if cond.replace("PACKAGE_", "") in off or cond in off:
                        continue
                if dep.startswith("@") or "$" in dep:
                    continue
                queue.append(dep)
            for sym, sel in default_selects.get(pkg, []):
                if sym in off:
                    continue
                sel_entry = index.get(sel)
                if sel_entry and sel_entry["caps"]:
                    problems.append(
                        f"configs/{cfgname}: {pkg} config {sym} defaults "
                        f"on and selects {sel} needing "
                        f"{','.join(sel_entry['caps'])}, absent on this "
                        f"target; turn CONFIG_{sym} off explicitly or "
                        "the package is unselectable")
                queue.append(sel)
        print(f"DEP-CLOSURE configs/{cfgname}: selected={len(selected)} "
              f"reached={len(reached)} unindexed={len(unindexed)}")
        for pkg in selected:
            entry = index.get(pkg)
            deps = ",".join(entry["deps"]) if entry else "(unindexed)"
            print(f"  {pkg} -> {deps}")
        if unindexed:
            print(f"  unindexed (generated variants, listed not failed): "
                  f"{','.join(sorted(unindexed))}")
    for p in problems:
        print(f"FAIL dep-closure: {p}")
    print("DEP-CLOSURE:", "FAIL" if problems else "PASS")
    return 1 if problems else 0


COMMANDS = {
    "repo": cmd_repo,
    "patches": cmd_patches,
    "device-packages": cmd_device_packages,
    "artifact": cmd_artifact,
    "verify": cmd_verify,
    "filter-noise": cmd_filter_noise,
    "upstream-watch": cmd_upstream_watch,
    "prepush": cmd_prepush,
    "dep-closure": cmd_dep_closure,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__); sys.exit(2)
    sys.exit(COMMANDS[sys.argv[1]](["check.py " + sys.argv[1]] + sys.argv[2:]))
