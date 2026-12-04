# device_adapt · 设备驱动适配工具

设备抽象层的前置工具集。当前覆盖：显卡（核显/独显/虚拟显示）、触控板（Synaptics / PTP）、芯片组关键组件。

## 只用一件事：看清硬件现在是什么状态

```bat
python driver_audit.py
```

输出一份人读报告，四段：显卡 / 触控板与相关组件 / 判定 / 动作建议。

```bat
python driver_audit.py --json                    :: 机器可读
python driver_audit.py --json --out adapters.json :: 落盘做台账基线
python driver_audit.py --no-vulkan               :: 跳过 Vulkan 探测（快 3 秒）
```

退出码：`0` 正常；`1` 非 Windows；`2` 关键目标缺失（一块显卡和触控板都没找到）。

## 它读什么

| 来源 | 用途 |
|---|---|
| `Win32_PnPSignedDriver`（一次 CIM 查询） | 设备名、Class、DeviceID、HardwareID、驱动版本/日期/提供方、INF |
| `Get-Service SynTP*` | 判断 Synaptics 驱动套件是否安装 |
| `C:\Program Files[ (x86)]\Synaptics` | 同上，目录级佐证 |
| 卸载注册表项 | 同上，包级佐证 |
| `vulkaninfo --summary` | 判断每块 GPU 是否暴露 Vulkan、api 版本、驱动版本 |

它是**只读**的：不装驱动、不改注册表、不动服务。

## 判定的三个关键位

1. **独显是否被 Vulkan 识别** —— 决定 `llama.cpp` 的 Vulkan 后能不能用。
2. **是否 PTP**（HID 签名里有 `UP:000D_U:0005`）—— 决定 Windows 设置页有没有原生多指手势。
3. **Synaptics 套件是否在位** —— 非 PTP 的设备，靠它才有三指/四指。

## 换一台机器怎么用

直接跑。脚本不写死型号，靠 `DeviceClass` 与 PCI DeviceID 归类，任何 Windows 10/11 机器都能出报告。台账差异用 `--json` 两版对比即可。

## 与算力方案的接口

- 报告里 `verdict.discrete_gpu_vulkan=true` → 可以给 `tools/local_pool/dispatch.py` 增加 `tier=gpu` 的候选节点。
- 报告里 `verdict.multitouch_expected=false` → 输入侧能力缺失，属于设备层待修，不影响推理链。

## 已知限制

- `Win32_PnPSignedDriver` 偶尔不返回部分 HID 子设备，此时触控板条目会少，但不影响 PTP/SynTP 判定。
- 虚拟显示适配器（远程控制软件装的）会被单列，不要误当实体 GPU。
- Vulkan 探测依赖 `C:\Windows\System32\vulkaninfo.exe`；没有该文件时自动降级为「未暴露」。
