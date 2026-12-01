# SMP 离线核对：cpus= 的消费链、次核启动现状与分阶段验证计划（2026-12-01）

先读三级 HANDOFF 与 STATUS（最新 §617）。设备侧结论：同内核 `c0a62f1f`，`cpus=4` 在 328.25s 静默离场，`cpus=2` 越过该点仍活；两轮 `avail=1 seen=0x1`。本文只谈离线证据与下一步验证设计，不上机。

## 一、`cpus=` 到底被谁消费（本机 main + 21H461 XNU 源码逐点核对）

1. `osfmk/arm64/machine_routines.c:996-1085 ml_parse_cpu_topology()`
   - `cpu_boot_arg = MAX_CPUS`，L1008 `PE_parse_boot_argn("cpus", &cpu_boot_arg, ...)`；
   - 遍历设备树 `/cpus` 子节点（`SecureDTIterateEntries`），按 `reg`（MPIDR affinity）、`state`、`device_type=cpu`、`compatible`、`timebase-frequency` 建 `topology_info.cpus[]`；
   - L1051/1054 两处钳制：留位给 boot CPU、`num_cpus >= cpu_boot_arg` 即 break；
   - `cluster_type` 只在 DT 有 `cluster-type` 属性（'E'/'P'）时才置 CLUSTER_TYPE_E/P，否则一律 CLUSTER_TYPE_SMP。**我们的 ADT 不写 cluster-type**（`make-cheeseburger-adt.py` L146-151 只写 state/reg/device_type/compatible/timebase-frequency），所以全部按 SMP 簇处理。
   - `cpus=` 与 `cpumask=` 同时给会置 `cpu_config_correct=false` 并在串口起来后 panic（我们没有 cpumask）。
2. 派生消费者：`ml_get_cpu_count()`（=拓扑数）、`ml_get_max_cpu_number()`、`ml_get_cpu_number_type(cluster, logical, available)`（我的 beat 行 `avail=` 就是它的 CLUSTER_TYPE_SMP/available 读数）、`pset_available_cpu_count`。
3. `osfmk/kern/sched_amp.c:718-723 sched_amp_cpu_init_completed()`：**只要给了 `cpus=`/`cpumask=` 就直接 return**，跳过 `pset_array[1] != NULL`、`pset_cluster_type != PSET_SMP` 等断言。也就是说在当前 ADT（无 cluster-type、全 SMP）下，`cpus=` 反而是在"掩护"我们不被 AMP 断言打死——这一点要记住，别在别的轮次里顺手去掉 cpus=。
4. `drivers/ArmCpu/ArmCpu.cpp:462` `ml_get_max_cpu_number()+1` 决定 `IOCPUInterruptController` 的槽位数——**这就是 `cpus=` 能影响 IPI/中断路由的地方**：声明 4 个 CPU 但只注册 1 个时，控制器槽位与实际在线核数不一致。

## 二、这份 XNU 不会自己点次核（重要事实）

在 21H461 源码树里 `grep machine_cpus_init|smp_start_cpus` **零命中**：本 XNU 没有"启动全部拓扑 CPU"的内核路径。`osfmk/arm64/cpu.c:903 cpu_start()` 只做 cpu_data/复位向量/CTRR 簇锁准备后调 `PE_cpu_start()`（L968）并**无条件返回 KERN_SUCCESS**，不等待次核到达。真正拉起次核的是我们自己的 `drivers/ArmCpu`：
- `L203-205`：`sheng-smp=0` 时次核路径直接 return null —— **次核启动是显式开关**；
- `L455-459`：`sheng-smp`、`sheng-smp-gic`；`L482 drainPending()` 遍历 `id=1..7` 补做 finishSecondary；
- `L511-523`：PSCI 通道从 DT `/psci` 的 `method`（smc/hvc）读取，不假设默认值；`L846` 缺通道时 `armcpu_smp_psci_rc=-1001`；
- `L848-856`：PSCI 0.2 `CPU_ON`（SMC64 `0xc4000003`，affinity 掩到 `0xff00ffffff`，入口为内核物理复位向量页，先 `cleanToMemory` 复位向量/`start_cpu`/`ResetHandlerData`/boot args），返回码写 `armcpu_smp_psci_rc[logicalId]`；
- 阶段号：`1 nub started / 2 registered / 3 start thread running / 4 CPU_ON issued / 5 新核进入 initCPU / 6 redistributor ready / 7 running`；另有 `armcpu_smp_fail[]`、`armcpu_smp_requested`、`armcpu_smp_conduit`；
- IPI：本机 `ICC_SGI1R_EL1` 不产生效果，故有 `armcpu-spi-ipi=1`（软件挂 SPI 1008+core 定向）与 `armcpu-self-ipi=1`（每核在 initCPU 给自己发 SGI 0）两条实测路线；计数 `armcpu_ipi_sent`、`armcpu_core_timer[8]`、`armcpu_core_sgi[8]`。
- ADT 侧 `--cpu-regs "0,1,2,3,0x100,0x101,0x102,0x103"` 与主线 Linux `msm8998.dtsi` 的 MPIDR（E 簇 0x000–0x003、P 簇 0x100–0x103）一致，`/psci` 仅在核数>1 时写入 ✓。

结论：`cpus=4` 的语义是"拓扑声明 4 个 CPU、控制器按 4 建槽"，但实际在线仍是 1（`avail=1`，`armcpu_smp_psci_rc[]` 全 0 表示从未尝试 CPU_ON）。**"声明数 ≠ 在线数"就是本轮唯一被证实的不一致**；至于 328s 的静默复位，机制仍未证实（无 panic 行、环只到 243s、`arm64_ipi_test_timeout` 是 100 ms 级、cpu.c 的 IPI 失败会 panic 但我们没看到），归因留给下一轮。

## 三、外部案例可迁移/不可迁移

| 来源 | 可用事实 | 不可照搬 |
| --- | --- | --- |
| Linux `msm8998.dtsi`（torvalds master） | MPIDR 亲和布局、每核 PSCI CPU_ON、E/P 簇划分 | 其 `enable-method`/OPP/cpufreq 细节与 XNU 拓扑属性不同名 |
| DinnerABC/UniXNU-cheeseburger | 提交 `6b4b2080` 明确记录：`sheng-smp=1` + `armcpu-self-ipi=1` **八核全部上线、无 cpu_signal 失败**，并据此排除"多核导致 139s 用户态卡住"；`71388093` 亦为 SMP 轮记录 | 其公开 board 配置仍是 `cpus=1`（与"八核在线"并存，说明其在线判定不依赖 cpus 钳制，需我们自测）；参数组合不能直接抄 |
| OddlyLabs/unixnu-fuxi | "PSCI 可用性 / 调度器上线 / IPI" 三段分离验证的思路 | SM8550 的 SGI/INTID 编号与 ICC_SGI1R 行为 |
| rui12366B/UniXNU-gts7xlwifi、tattwamashi/UniXNU-braveark | 同代系统八核跑到 BSD init 的可行性参照 | SM8250 的 IPI/簇参数、地址常量 |

## 四、下一轮 SMP 验证设计（单独一轮，不动触摸/覆盖层）

阶段 0（纯被动，先修测量本身）：在既有 beat 里增加一行（不改时序、不加锁）
`NATIVE_SMP_STATE: present=<ml_get_cpu_count> max=<ml_get_max_cpu_number> online=<pset_available_cpu_count> requested=<armcpu_smp_requested> conduit=<armcpu_smp_conduit> ipi=<armcpu_ipi_sent> step=1..7:[..] rc=[armcpu_smp_psci_rc 8 项] fail=[armcpu_smp_fail]`
并声明测量边界：`seen=` 位掩码只覆盖"两个采样点所在线程"的 CPU，不能证明全局在线集合（此前口径要更正）。
阶段 1：`sheng-smp=1`，`cpus=2`（同簇 E 核 1 个副核）。判据：`rc[1]=0`、`step[1]=7`、`online=2`、副核 `armcpu_core_timer[1]>0` 与 `armcpu_core_sgi[1]>0`、无 `cpu_signal`/IPI 失败。
阶段 2：`sheng-smp=1` + `cpus=4`（同簇 4 核）。同上逐核；若再次出现"到某个时间静默复位"，则把复位与 `cpus` 的因果坐实并在 ADT 补 `cluster-type`（走另一轮布局变更）。
阶段 3：跨簇（加 `0x100..`，需要 `sheng-smp-gic=1` 由 boot CPU 预备 redistributor）。判据：P 核 `step=6→7`、GIC IROUTER/ISENABLER 回读、IPI 采用本机 SPI 方案（不引入新 SoC 参数）。
每阶段一次上机、单变量、先离线核段表与 FAT 落点（H773R/§607 的零级联要求），实时看日志与进程并设超时。

## 五、与当前现场的关系

H776ab（`cpus=2`）仍在机上运行、覆盖层 `overlay=0` 未触发；触摸改造（§617 文档 + 附录）排在其后单独轮。本文只建立 SMP 的事实基线与验证顺序，不改动任何配置。
