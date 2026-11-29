# UniXNU 锁屏首帧黑屏根因线 — 迁移交接 (2026-11-30 07:10, Asia/Shanghai)

## 0. 一句话现状
根因已钉在 **CA 内容生成断点**(五轮复现:swap accepted 正常、123/123 LEGACY_SAMPLE 源面网格全零、retire/panel copy 正常推进);vsync/timer/交接链已闭环排除。H747E(首个带 surf 真值锚+kernel cand 字段的镜像)boot#1 在主机侧 USB 枚举挂死但**内核完整跑过内容窗到 2970s+**,环已回捞取证。下一步 = H747E 原样单次重试上机,拿 COM 实时的 h747#41 probe + h747#surf 真值行,与环内 cand=0x3/0x4 交叉。

## 1. 新机器第一件事(顺序锁定)
1. `git clone/pull https://github.com/lss717/UniXNU.git` 分支 `codex/h734-candidate` HEAD>=94db92e5;进 `h611-clean/UniXNU` 后 `git submodule update --init --recursive`(NM 必须=fc510f9,NMD=addb0c0,见 STATUS §530/531 谱系;**禁止对未 bump 的 submodule 手工 checkout**)。
2. 设备现处 **TWRP(adb recovery,16149951/ONEPLUS A5000)**。从 TWRP:`adb reboot bootloader` → 唯一设备校验 → `fastboot boot <H747E-boot.img>`(临时 boot,只读授权内)。boot.img 双端哈希 f1ac0093ad83…,81,217,536B;Windows 旧机副本 `E:\WindowsData\Project\ios\builds\H747E-boot.img`,Mac 副本 `~/h468-build/H597-source-20261123/H747E-boot.img`——迁移若两机都不可达,按 §531/§4 构建链文档重建(确定性管线,§438 已证字节级可复现)。
3. 起来后:采集 `h733e-console.ps1 -Port COM8 -RawOut logs\h747e2\device\live.raw.bin -Seconds 7200` + `tmp\h733a-watch.py <raw> 14400`;首批判据:525s `h747#41x pre/fb/pluginq/post`(证明新 bundle)+ 内容窗 `surf#%u node=… id=…`(真值)与 `NATIVE_SURF dims … cand=` 交叉:**两面 cand 值互异且与 userland ID 一致→字段确认;同值或不可对应→证伪记待验**。之后 UXC1 收官,下一 req=**424659**(424658 已用于 h747d2;424656/57/58 消耗记录见 STATUS)。
4. 若枚举再次挂死(同 265s 窗):该 USB 节点 03:00 后 3 boot 中 2 次故障;换口/换线试一次,再决定是否在 H747F 里把 `cheeseburger-usb-delay` 调小(60)做单变量对照。

## 2. 根因链快照(全细节在 STATUS.md §509-§532,同一仓库)
- 排除项(已闭环,勿重做):vsync 供给链 CADisplayTimer→callback→render_for_time 全通;selector 72/h739 主动通道 sent 有值但 hit=0(legacy 通道非正路);Mach IPC enq/deq 是计数非 GPU 工作;PANEL_FAULT ff00ff00=C3 自测面;sub/fence=错误码 0=成功;plugin binds/draws=0 不覆盖主显示;H747D 镜像随机性(H747D2 对照全净)。
- 断点:lockscreen Cover 层在服务端 ctx commit 后,**swap 选中的源 IOSurface 网格 256 点全零**(五轮:H742/H743/H747/H747D2/H747E)。合成输出 surface 与 swap 源的**同一性验证**是 H747E/F 的目标。
- cand 字段现状:kernel dims 行 cand=+0xa0/a4/a8 → H747E 实测 0x3/0x4 | 0x0 | 0x438(两面);首字段 distinct 但量级像 ordinal 非 ID;第三个恒 0x438 疑 pitch/stride;**均需真值行钉死**。
- h747#surf 覆盖条件:仅 census dump 时执行;H747D2 里 census 只在 535/550s 两轮 → 若 H747E 重试仍无 surf 行而 srv census 不再跑,则属"观察点不覆盖",H747F 最小修 = 让 dump_layer_tree 在 content-window 后的一次 commit 触发点重放(有界),或提前 census 排程。

## 3. 工件/环境速查
- 镜像链:kernel.macho 0583053ae1bd(prelink 05:52;备份 kernel.macho.h747d-backup=3a03370b0117);addon 8031caf3971a(A540 CDHash a2b8d3af,OBS 7ec934ae 复用);trust 32d3b81f020c;payload deploy4 版(9a2e05e5c862 为 deploy1 作废版,勿用;当前 H747E-payload.img/boot.img 均为 args-parity 版);args 998B 与 H747D 逐字节等(vsync=60 替 h114-gic)。
- 构建环境(Mac ~/h468-build/H597-source-20261123):入口=scripts/macos-build-kernel.sh(仅 mach)+ `./unixnu build prelink -D ../UniXNU-cheeseburger`(kernel.macho)+ `./unixnu build payload -D … --trust-cache … --gpu-addon … --data-ramdisk /tmp/h700-data.img`;**禁 unixnu build kernel 对已打补丁树直调 baseline**(重叠补丁假失败);env 必须带 XNU_OWNER_DATA_VOLUME_UUID=09FB365F-2D06-48E5-A8DE-AA0CCF86BB74 / OP5_A540_FIRMWARE=~/display-first-frame/inputs/a540 / JOBS=8 / PATH 含 ~/.local、/opt/local;board.toml sed 与复原必须同一条 ssh(教训 §468/H731);boot.img=cat /tmp/h735n-header.bin + payload。
- Windows 工具:adb/fastboot=`D:\Program Files\高通工具箱\bin\tool\Windows\`;python 用 `D:\ProgramData\miniconda3\python.exe`(**勿用 python3 = Store alias,会卡死**);采集/解码/等待器=`main-route\display-first-frame\tools\`(h733e-console.ps1、wait-logline.ps1)、`tmp\h733a-watch.py`;环=`h611-clean\UniXNU\scripts\h103-log-pull.py --slots 256`(只读,已验证);UXC1 帧=h410-cdc-console.ps1 -Reboot -RequestId N。
- 铁规(全在两级 HANDOFF.md):Windows 仅 PowerShell(exec 显式 shell:"powershell");SSH 仅别名 mac;禁 Start-Sleep -Seconds/固定等待(事件等待+超时);设备操作先核唯一 16149951;只 fastboot boot + adb reboot recovery/bootloader;指针闸 v>=0x10000&&(v>>40)<0x200;C++ vptr 对象勿喂 object_getClass;每轮 STATUS append→commit→push→Mac checkout FETCH_HEAD;中文汇报。
- 已知环境杂项:PnP 有常驻 VID_24AE&PID_4056 HID 复合体(非手机 adb 面);h103 环写者历史在 ~29min 自锁(H747E 本轮环活到 2970s=49.5min,未见早死);lsd 锁旁线已挂起(§482 记录在案)。

## 4. 原始数据索引(新机器如需比对)
- H747D2 对照轮(收官完整):logs\h747d2\device\live.raw.bin 4,537,621B sha 9FB73ECA0CE684A1…;decoded sha 0165AA72…;checkpoint boot=881693821 seq=23756 crc=0 gaps=13。
- H747E boot#1 环:logs\h747e\ring\ring-window.bin 1,508,471B(窗口 1906-2970s,SHLOG001 v3,零写回)。
- H747E boot#1 主机侧:logs\h747e\monitor-events.log(HIT=0,76 行,DEVICE-LEFT-UNIYXNU 07:01:09);PnP 事件 06:14:56 DEVICE_DESCRIPTOR_FAILURE。

## 5. 迁移时刻状态(07:07 冻结)
- 设备:16149951 本机 USB,**TWRP(recovery)**,环已取走、无待发数据;安全恢复点=保持 TWRP 或 db reboot(回 Android)。用户指令=迁移停机,**H747E 原样重试未执行**,留给新机器(§1.2)。
- 证据完整性:repo 内 vidence/20261130/ring-window.bin 与本机原件同 sha256 前缀 58239c7f2417e7bd(H747E boot#1 环,1,508,471B);uilds\H747E-boot.img F1AC0093AD83 4A12(=Mac 副本)。
- 远端 HEAD=1f0f458b(codex/h734-candidate),Windows+Mac 双向同步完成;UXC1 req 计数器:424659 未消耗。
