# TB321FU iPadOS 27.0.1 (24A446) 移植说明（v0.1）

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

## 2. 为什么 device 补丁没有一起带过来（冲突矩阵）

iPadOS profile 的 OS 层补丁（`zzz-boot-progress` / `darwin26-syscalls` / `darwin26-kpi` / `darwin26-shared-region`）改写的文件与本仓库原 macOS 补丁有重叠：

| 设备补丁（macOS 基线） | 触及文件 | 与 iPadOS 系列的关系 |
| --- | --- | --- |
| `sheng-kernel-stack-shift.patch` | `osfmk/kern/stack.c` | 无重叠，可回接 |
| `sheng-user-va-47bit.patch` | `arm_init.c`、`sleh.c` 等 | **冲突** `zzz-boot-progress`；arm64e arch 系列已有 `native-4k-user-abi`，先看是否已提供 47-bit |
| `tb321fu-owner-root-open-gate.patch` | `vfs_syscalls.c` | **冲突** `darwin26-syscalls` |
| `tb321fu-exit-trace-gate.patch` | `kern_exit.c` | **冲突** `zzz-boot-progress` |
| `tb321fu-uefi-watchdog.patch` | 新文件 + `files.arm64` | 无重叠，候选回接 |
| `tb321fu-prelink-text-hint.patch` | `arm_vm_init.c` | 无重叠，候选回接 |
| `tb321fu-usb-console.patch` | `serial_console.c`、`debug.c`、`files.arm64` | **冲突** `zzz-boot-progress`（改 `serial_console.c`） |
| `tb321fu-cpu-start-ttep.patch` | `cpu.c` | 无重叠，候选回接 |
| `tb321fu-source-storage-start.patch` | `bsd_init.c` | **冲突** `zzz-boot-progress`（改 `bsd_init.c`） |
| `tb321fu-boot-watchdog-policy.patch` | `kern_exec.c` | **冲突** `zzz-boot-progress` |
| `tb321fu-user-va-width.patch` | `sysctl.c`、`arm_vm_init.c` | 无重叠，候选回接 |

回接顺序建议（一次只回一个，每回一个都重跑 prelink）：`cpu-start-ttep` → `uefi-watchdog` → `prelink-text-hint` → `user-va-width` → 需要时再手工 rebase 其余。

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