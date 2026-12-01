# S3320 触摸方案对照与本项目改造计划（2026-12-01，参考 DinnerABC P22）

参考：https://github.com/DinnerABC/UniXNU-cheeseburger （`package/BoardRuntime/`：CheeseburgerTouch.cpp、NativeHidInput.cpp、HidInputProbe.cpp、OriginalHidDeviceABI.h、SynapticsRMI4.h、hid-original-bindings.S；`docs/P22_TOUCH_IMPLEMENTATION.md`、`docs/P22_TOUCH_BOOT_RESULT.md`、`patches/components/hid-optional-touch-producer.patch`）。其 main 分支 `porting.toml` 只有 203 行，交办给的 L729–748 在当前 main 上不存在，验证边界改以其 `docs/P22_TOUCH_*` 为准（已逐条对照）。

## 一、两条路线的同一性与差异

| 维度 | DinnerABC P22 | 本项目现状（fresh main） | 结论 |
| --- | --- | --- | --- |
| 触发 | boot-arg `cheeseburger-touch=1`，HID 初始化之后起独立 worker | `native_touch_syna_probe()` 内 `PE_parse_boot_argn("cheeseburger-touch")` 且必须 ==1 | 相同思路；我们的**调用点**是唯一历史缺陷（§601 曾由 `native_legacy_display_probe` 调用） |
| I2C | QUP5 `0x0c179000`，QUP v2 TAG 组合写+重复起始+读，PIO，事务预算 50ms，禁 DMA/SMMU | `drivers/NativeTouchSyna` 同为 BLSP2 SE5 `0x0c179000`，TAG 2 mini-core FIFO，`I2C_M_CLK=(14<<16)|28`（400 kHz），失败即 dump QUP 寄存器 | 等价；我们额外直接写 I2C_M_CLK（仅分频，不动共享 PLL）可保留，但要加"未知时钟即失败"的前置校验 |
| 引脚 | TLMM `0x03400000`+EAST `0x900000`+GPIO*0x1000，mux 取 FDT 已验证功能值 | 对 87/88 做 **mux 1..7 扫描**，靠 ACK 判定 | 改造点：按 FDT/pinctrl 事实设值，扫描只作兜底并记录，不把探测当设计 |
| RMI4 | 有界 PDT 扫描（≤8 页 / 连续 2 空页），F01 拒绝 flash mode，F12 必须有 register descriptor，运行时读 Query/Control/Data 并做边界检查，Ctrl8 subpacket0 给 max X/Y，Data1 给对象数/尺寸（≤10 个 8B 对象），不支持即 fail-closed 带 stage/err | 直接读 page-0 的 0xDD(F12)/0xE3(F01) 基址、attention 0x0C、8B 记录 `[status,xlo,xhi&0xf,ylo,yhi&0xf,z,rawx,rawy]` | 我们的假定来自原厂 s3320 驱动，可用；但缺 F01 flash-mode 守卫、Ctrl8 量程读取与 fail-closed 分级码 → 需补 |
| 坐标 | 归一化到 descriptor 的 0..32767，`cheeseburger-touch-transform` 位掩码（1 flipX/2 flipY/4 swapXY），默认 3，删除旧 30480/20320 常量 | 记录里 x/y 只有 12 位有效（`xhi&0xf`），未见归一化与 transform 旋钮 | 必须补：HID report descriptor 的逻辑范围与坐标换算要对齐，否则"点得到但位置错" |
| HID | 复用官方 IOHIDFamily ABI 的 NativeHidInput 消费者（Touch Screen report descriptor、down/move/up），digitizer 仅在硬件/协议发现成功后创建；发布跑在自己的 workloop，回调不持 sink 锁 | `drivers/NativeHidInput`（IOHIDDevice 子类、Report 3 十指 Touch Screen collection、kDigitizer/kX/kY… 常量、边接触 kFromEdgeTip 处理），但 touch 通过 `native_touch_*` 全局 + `native_touch_set_sink` 交付 | 消费端已存在且更细；改造重点在"生产端只在建好 digitizer 之后发布"和锁顺序（我们的 seqlock 全局等价） |
| 采样 | 默认 40 Hz；`cheeseburger-touch-irq=1` 才走 GPIO125→TLMM summary SPI208→GIC INTID240，要求 ArmCpu 原生 SPI API 与 summary 独占，ISR 只 mask/ack/置标志 | 纯轮询 `setTimeoutMS(40)` | 与我们一致（40 ms）；IRQ 作为后续独立开关项，需要 ArmCpu SPI 侧确认后才能开 |
| 诊断 | 3 行紧凑（init/err、bus ok/err、F01/F12/量程/对象/帧/发布数、最后一次 QUP 快照），无逐字节打印，不改既有持久日志窗口 | `NATIVE_TOUCH_SYN:` 行族 + 失败 dump | 同量级；补一行"最终生效配置"（量程/transform/poll 或 irq） |
| 构建 | `scripts/p22-compile.py` + 官方构建；不改显示/Data/keystore/存储路径 | board `scripts/build-op5-touch.py`：`llvm-objcopy --remove-section=__DATA,__mod_init_func --globalize-symbol=__GLOBAL__sub_I_NativeTouchSyna.cpp` 生成 `.late.o` 并 `ar` 成两个 `-force_load` 归档；`TOUCH_SKIP_HID=1` 只出 touch | 我们的"延迟注册"机制与显示归档同源，可继续用；**关键是初始化落点** |
| 主机测试 | `out/p22/tests/rmi-host.cpp`（ASan/UBSan 覆盖 PDT/描述符/多指/释放/裁剪/朝向/总线错误） | 无 | 值得补，纯离线，零上机风险 |

## 二、落地改动（按本项目 ABI 与段布局改造，不搬代码）

1. 初始化落点（消除 §601 类风险）：不再由显示探针调用。改为 IOKit 构造后一次性调用（`iokit_post_constructor_init` 处已有我们的补丁触点），用 `__attribute__((weak_import))` 声明 `native_touch_syna_probe`，函数内部仍以 `cheeseburger-touch=1` 为总开关；关闭时不触碰任何 MMIO、不起 worker。这样与 DinnerABC"HID 之后独立 worker"的时序等价，且完全脱离显示路径。
2. 发现阶段补 fail-closed 分级：`stage/err` 两位十六进制编码（0=未武装、1=映射、2=时钟、3=引脚、4=ACK、5=描述符、6=PDT/F01 守卫、7=F12 描述符、8=量程、9=对象读、10=发布），任何一步失败即停 worker 并只打印一行，释放已按住的触点；不重试超过 3 次连续失败（与他们的"三次失败即释放并停"一致）。
3. 量程与朝向：从 Ctrl8 subpacket0 读 max X/Y，按 HID 逻辑范围归一化（0..32767），新增 `cheeseburger-touch-transform` 位掩码（1/2/4），默认值先取 0（本项目未做物理朝向确认，机主确认过的方向属他们的设备，不可照搬），并允许一次单因子实验改 3。
4. 时钟/引脚策略收紧：读回 CMD_RCGR/CBCR/AHB 后若与"XO/1 且分支已使能"不符则 stage=2 fail-closed；不写共享 PLL；保留 RESET89 现有输出（不做脉冲），ATTN125 只做输入+上拉。
5. 与 HID 消费端的耦合：digitizer 只在发现成功后创建；`native_touch_set_sink` 的回调不得在持 sink 锁时进 HID workloop（沿用现有 seqlock 发布路径，去掉任何"在锁内调用对方回调"的分支）。
6. 段布局安全（H764/H768/H773R 教训）：touch TU 的链接必须让 `__LINKEDIT` 增量落在既有 slack 内，不推动 `__PRELINK_INFO` 的 vmaddr。构建后与基线逐项对比：文件尺寸、各段 vm/vmsize/fileoff、`__PRELINK_INFO` 地址、符号数量；若不可避免要扩，则先按 §607/§608 的"零级联 TU"路线处理（减少导出符号/字符串，或改由 addon 侧运行时交付），不要指望 padding 运气。
7. 主机测试（离线）：把 RMI4 解析（PDT/描述符/对象/裁剪/朝向）抽成可无核运行的 TU，在 Mac/Linux 以 ASan/UBSan 跑用例；上机前只作为负证据筛查。

## 三、分段验收（每段一次结论，不与首帧/覆盖层混跑）

1. I2C 应答：`NATIVE_TOUCH_SYN: SE hw=` + `ACK mux=… F12 q/c/ctl/data=` 出现，stage=0/err 无；失败则 dump 一次即停。
2. 真实触点/释放：单次点按出现 `attn seq=… n=1 x0=… y0=… status0=…`，抬手出现 `released seq=`；坐标随手指移动到四角单调变化（量程/transform 校验）。
3. HID 匹配：IOHIDEventDriver/backboardd 侧出现 digitizer 匹配（我们的 IOHID 绑定核查按 21H461 的 IOHIDFamily 哈希/虚表，§593 的核查脚本参数化复用），`native_touch_hid_reports` 随触点增长。
4. 激活界面响应：真机点按使 UI 元素状态变化并由帧证据确认（与首帧路线的 FGRID/呈现证据共用时间基准，但属不同轮）。

## 四、与当前轮的边界

本轮（§615/§616）只回答两件事：首帧后覆盖层退役、`cpus=4`。触摸改动在 §616 的 A/B 出结论、设备归属交回后，作为独立轮实施：先离线（改动 1/2/3/6 的最小实现 + 主机测试），再一次上机分段取证。不搬 DinnerABC 的板配置、地址常量或整套驱动源码；仅按同一思路改造我们已有的 `drivers/NativeTouchSyna` + `drivers/NativeHidInput` 通路。

## 附：本轮源码核对补充（改动 1 的具体落点）

当前 main 仍是"显示路径带触摸"的形态，核对结果：
- `drivers/NativeMobileDisplay/LegacyDisplayProbe.cpp` L876-879：注释说明因 `-undefined error` 拒绝 weak-undefined 引用，于是在显示 TU 内给 `native_touch_syna_probe()` 一个 **weak 默认空实现**；L902 在 `native_legacy_display_probe()` 内部直接调用它。
- `native_legacy_display_probe()` 自身由 XNU 补丁 `patches/xnu/offline-component-load-probes.patch` L82-83、L188-189 在 IOKit 组件加载点调用。

结论：触摸的"武装时机"目前被显示探针的执行条件绑定（含 `native_legacy_stage` 单次闩、IOMobileGraphicsFamily 家族加载失败即 return 的早退分支）。§601 的 H764/H768 死因分析也已经证明那条调用链上有真实执行。改造 1 因此必须做到：
1. 从 `LegacyDisplayProbe.cpp` 删除 L902 的调用与 L876-879 的 weak 默认定义（显示路径不再引用触摸符号）。
2. 在 XNU 侧的组件加载补丁里，用同一个加载序列在 **IOHIDFamily 就绪之后** 调 `native_touch_syna_probe()`；由于本树内核链接不接受 weak-undefined，把 weak 默认空实现放在该补丁自己的 C 文件里（`__attribute__((weak)) void native_touch_syna_probe(void) {}`），NativeTouchSyna 链接时用强定义覆盖 —— 与 a1f73a0 已验证的"weak 默认定义可用、weak-undefined 不可用"完全一致。
3. 补丁只增加一个弱符号与一次调用，属最小布局扰动；上机前仍按改造 6 逐项比对段表/`__PRELINK_INFO`/slack，若 `__LINKEDIT` 增量把 `info_va` 推走则先做零级联处理再上机。
