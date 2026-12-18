# TB321FU iPadOS 27.0.1 (24A446) 移植说明（v0.4）

本仓库 = `seilent/UniXNU-tb321fu`（macOS 27.3 已验证基线）的 iPadOS 27 派生版。
目标 OS profile：`ipados-27.0.1-24A446`（arm64e / Darwin 25.5.0 / xnu-12377.121.6 / iPad17,3 = J820AP）。

## 1. v0.1 改了什么

| 文件 | 改动 |
| --- | --- |
| `board.toml` | `os_profile` → `ipados-27.0.1-24A446`；`kit` → `sheng`；`components` 加 `ShengUfs`、`RamBlock`；`patch_series` 改为最小 OS 栈（arch + soc + iPadOS 4 个 darwin26 补丁）；`archives` 换 `component:ShengUfs` + `build-sheng-source-storage.py --policy-dir scripts/policies/ipados-27.0.1-24A446` + `component:RamBlock` + `build-fileset-release-reference.py --tree . --lto`；加 `[kernel.prelink] roots`（profile 31 + USB 栈 + `!AppleOnboardSerial` `!AppleSMC` `!AppleCredentialManager`）；`[payload]` title/size_mib=64/ipados kernel_args/root_policies 路径；新增 `[payload.runtime]`（target ios27 / build 24A446 / appsync / wallpapers / data_gib 237）；`[payload.adt] chip_id 0x8142` + `persistent_data`；新增 `[adt.product] model=J820AP`、`artwork-display-gamut=sRGB`、`thin-bezel=1`；`[adt.defaults.u32] sleep-disabled=1`；新增 `[adt.buttons]` |
| `configs/tb321fu_ipados27_defconfig` | 新建：`CONFIG_XNU_BUILD_ARCHIVES=y`、`CONFIG_XNU_DT_PANIC_REGION=y`、`CONFIG_XNU_SOURCE_STORAGE_TABLES="userdata"`、`libShengSourceStorage.a` force_load、owner root 链全套，去掉 `-DXNU_TB321FU_OWNER_ROOT=1`（该宏由 macOS 设备补丁消费） |
| `.github/workflows/ipados27-kernel.yml` | 新建：首次 kernel 构建流水线（configure → fetch → trustcache → kernel → 轻量检查 → LZMA 打包 → age 加密 → 上传） |
| `.github/workflows/userdata.yml` | 仅 `OS_PROFILE` → `ipados-27.0.1-24A446`（用于 `sign=true` 生成 24A446 root policy） |
| `.github/workflows/package.yml` | 删除（macOS 27.3 旧流程与 iPadOS board 不兼容；原文在 seilent 仓库历史里） |
| `scripts/check-tb321fu-ipados27-kernel.py` | 新建：轻量 arm64e fileset 检查 + 策略锚点一致性检查（替代 macOS 专用符号检查） |

未改：`dts/`、`firmware/`、`patches/`、`package/`、`feeds.toml`、`upstream.toml`、`unixnu.lock`。

## 2. 设备补丁回接状态（v0.4，2026-12-18）

v0.3 只带了 `sheng-kernel-stack-shift.patch`，漏掉 watchdog、47 位用户地址空间、source storage 启动和 launchd watchdog 策略，真机在 ExitBootServices 后约 30 秒会被 hypervisor watchdog 咬回 fastboot。v0.4 在 iPadOS OS 补丁系列之后按顺序重新接入了全部可应用的关键补丁（`patches/xnu-12377/ipados-series`）：

| 设备补丁 | 状态 | 作用 |
| --- | --- | --- |
| `sheng-kernel-stack-shift.patch` | 已带 | 对齐 prelink fixture 的栈偏移符号 |
| `tb321fu-cpu-start-ttep.patch` | 已回接 | 启动 secondary CPU 前清理 `cpu_ttep`（配合 `smp=1`） |
| `tb321fu-uefi-watchdog.patch` | 已回接 | 接管 Lenovo 30 秒 hypervisor watchdog（`uefi-watchdog=1 autoreset=2400`） |
| `tb321fu-prelink-text-hint.patch` | 已回接 | 避免 `__TEXT` 与 `__PRELINK_TEXT` 重叠时的 contiguous hint 误映射 |
| `tb321fu-usb-console.patch` | 暂不回接 | 其 512 KiB `usb_ring` 会使 native `__DATA` 超出 iPadOS kernelcache 的 prelink 槽位（`Native __DATA overlaps a retained segment`）；当前用 `vc-text=1` 在屏幕帧缓冲看日志，待改成运行时分配 ring 后再启用 |
| `tb321fu-source-storage-start.patch` | 已回接 | `vfsinit` 后调用 `native_source_storage_start` |
| `tb321fu-boot-watchdog-policy.patch` | 已回接 | 无 BootProgress 时在 Data 挂载后写入 launchd job policy |
| `sheng-user-va-47bit.patch` | 已回接 | 47 位用户地址空间、`T0SZ_USER=17`、`pmap_apply_user_tcr` |
| `tb321fu-user-va-width.patch` | 已回接 | `virtual_address_size=47` / `gT0Sz=T0SZ_USER` |
| `tb321fu-owner-root-open-gate.patch` | 不回接 | 用于屏蔽 `macos-owner-root-authenticated-open` 在 macOS profile 的调用；iPadOS profile 不包含该调用 |
| `tb321fu-exit-trace-gate.patch` | 不回接 | 用于屏蔽 `macos-droidvm-k27-parity` 在 `exit()` 的 `native_exit_trace` 调用；iPadOS profile 不包含该调用 |

`board.toml` 的 `[payload].kernel_args` 也同步补齐真机阶段 6a–6c 所需参数：`vc-text=1`、`uefi-watchdog=1`、`autoreset=2400`、`sched_preemption_disable_debug_mode=0`、`interrupt-masked-debug-mode=0`（保留 `disable-watchdogd=1`、`native-source-storage=1`、`native-ufs-root=1`、`data-persist=2`、`smp=1`）。`scripts/check-tb321fu-ipados27-kernel.py` 会检查上述关键字符串标记，`scripts/check-tb321fu-ipados27-payload.py` 会检查这些启动参数，缺一项即构建失败。

注：本地在 xnu-12377.121.6 稀疏源树上按 arch → SoC → iPadOS OS → `ipados-series` 顺序逐个人工验证，全部补丁 `git apply` 干净通过，无冲突、无 `.rej`。真机仍未有人上机验证。

## 3. 运行顺序（Actions，不需要 Mac）

1. **先换 age 公钥**：仓库 `.github/age-recipients` 是 seilent 作者的密钥，你的 fork 解密不了。
   本机 `age-keygen -o key.txt`，把输出的 `age1...` 公钥追加进 `.github/age-recipients` 并提交。
2. **生成 24A446 的 root policy**：Actions → `userdata` → Run workflow，勾 `sign=true`。
   完成后下载 `root-policies` artifact，把其中 `OS/`、`SystemOS/`（各含 `manifest.header.bin`、`trusted-key.bin`、`verification.json`）放到 `scripts/policies/ipados-27.0.1-24A446/` 并 commit。
   （`build-sheng-source-storage.py --policy-dir` 需要这个目录，没有它 kernel 构建会直接报错。）
3. **构建内核**：Actions → `ipados27-kernel` → Run workflow。
   产出 artifact：`kernel`（encrypted）+ `trustcache`（encrypted）+ `kernel-logs`（明文）。
4. **本地解密**（Linux/WSL/macOS 均可，`age` 1.4.0）：
   ```
   age -d -i key.txt -o kernel.macho kernel.macho.age
   age -d -i key.txt -o kernel.lzma  kernel.lzma.age
   age -d -i key.txt -o root-policies.bin root-policies.bin.age
   age -d -i key.txt -o source-storage.json source-storage.json.age
   age -d -i key.txt -o trustcache.bin trustcache.bin.age
   ```
5. **后续**（v0.1 未包含）：`prepare-tb321fu-kernel.py`（probe + seal + LZMA）→ `unixnu build payload` → `check-tb321fu-payload.py` 目前按 macOS 阶段参数写死，iPadOS 的 kernel_args 会触发 `--stage` 检查失败，下一版需同步改。

## 4. 第一次跑最可能失败的 5 个点（按概率排序）

1. **`scripts/policies/ipados-27.0.1-24A446` 不存在** → 先做第 2 步。
2. **`build-sheng-source-storage.py` 找不到 `drivers/ShengUfs/NativeUfs.cpp`** → 该脚本期望 device 里有 `drivers/ShengUfs/`（TB710FU-ipados27 仓库即自带）；从 `UniXNU/ShengUfs@99d8bcd3` 复制 `drivers/ShengUfs/` 到本仓库，或参考 `JerkGPF/UniXNU-tb710fu-ipados27` 的 `drivers/ShengUfs/`。
3. **`soc:patches/xnu-12377/soc-series` 与 `zzz-boot-progress`/`darwin26-*` 冲突** → 从 `patch_series` 去掉 soc 系列重跑（TB710FU 的经验：先只留 arch + os）。
4. **prelink 报 missing stub / `regression_policy` 不匹配** → 在 `[kernel.prelink]` 加 `regression_policy = ""`（liuqin 的做法），或补进 roots。
5. **`config_fragments` 里 `os:configs/ipados.config` 覆盖 `CONFIG_XNU_CRYPTO_BOOTSTRAP`**：profile 片段将值设为 `prelinked`，与 macOS 基线 defconfig 的 `source` 并存由框架合并规则决定；若冲突以 profile 为准。

## 5. 与 iPadOS 27 相关的关键事实（已核对，写死勿改）

- `chip_id` 必须是 **0x8142（33090）**，`model=J820AP` —— iPad17,3 / J820AP 身份，改回 0x6050 会被 iPadOS 当成未知设备。
- `vmm-present=1` 必留（Gunyah EL2，无 Apple PMGR/SEP）；`kernel-ctrr-to-be-enabled=0` 必留（无 CTRR，dtrace 会断言）。
- `vmm-present=1` 同时会让 MobileGestalt 回答 `IsVirtualDevice` → CoreBrightness 丢弃亮度请求；iPadOS 需 AppSync 层 + `backlight=1`、`backlight-control=0`（已写进 kernel_args），以及 `[payload.runtime].appsync=true`。
- `[userdata]` 本机实测：`first_lba=3,613,096`、`last_lba=70,721,959`、4096 B/LBA → 67,108,864 扇区 = 256 GiB。
- `[payload]` 64 MiB（vendor_boot 96 MiB 内的安全值；LZMA 内核 ~23 + Data seed ~20 + trustcache + AppSync addon）。
- 切勿手改 `board.toml` 里的 `kernel_args` 追加 ALS（`tb710fu-als` 是 TB710FU 的东西；TB321FU 的 ALS 由后续驱动处理）。
