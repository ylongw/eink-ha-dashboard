# 4.2" E-Ink Home Assistant Dashboard (`eink-ha-dashboard`)

基于 **4.2 寸 `SSD1683` (`GDEY042Z98`) 黑白红三色墨水屏 + `ESP32-C3 SuperMini` + `GY-SHT40 / Sensirion SCD41` + `305060 (1200mAh)` 锂电池** 的超窄边框磁吸式 Home Assistant 家庭温湿度 / CO₂ / Todo 看板。

采用 **「ESP32-C3 纯 C 极简薄客户端 + FnOS 宿主机独立 BLE 渲染网关 + Home Assistant 数据源」** 架构，面向多房间低功耗部署。

![Stage 1 实机点亮与回读验收](previews/hw_bringup_stage1.jpg)

---

## 当前里程碑与版本状态

| 模块 | 当前版本 | 验证状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **嵌入式固件 (`firmware/`)** | **Stage 1 Bring-Up** (`ESP-IDF v5.5` 纯 C) | **已实机烧录并完成硬件回读 + 肉眼点亮验收** | 400×300 BWR 双平面显示正常、红黑白极性与正立方向 100% 匹配、SPI 芯片状态/温度/显存三重回读通过 |
| **参数化外壳 (`src/eink_dashboard_v1.py`)** | **`v2` 超窄边框双 USB-C 概念版** | **CAD 预览与 DFM 核验通过（尚未卡尺复测、未切片、未实物打印）** | 50 零件零干涉、P2S PETG FDM DFM 通过，待传感器/电池焊接后卡尺复测微调再打印 |
| **BLE 网关与渲染服务** | 架构定稿 | 规划中（Stage 3） | 独立运行于 FnOS 宿主机（独占板载蓝牙 `hci0`），与 HA 通过 MQTT / WebSocket 解耦 |

---

## 一、已完成工作汇总

### 1. 硬件选型与接线验证
- **主控**：ESP32-C3 SuperMini（4 MB Flash，原生 USB-Serial-JTAG 调试口）
- **显示**：4.2 寸 `400×300`（~120 DPI）黑白红三色裸屏（`SSD1683` / `GDEY042Z98`）+ 24-Pin 绿色 SPI 驱动板
- **电源（规划）**：`305060` 3.7 V 1200 mAh 软包锂电 + 4.2 V 1S Type-C 充电保护板 + `SS12D00` 物理拨动开关
- **环境传感器（规划）**：`GY-SHT40` (`0x44`)，预留升级 `Sensirion SCD41` (`0x62`，单次按需测量模式，兼测 CO₂ + 温湿度)

已实焊并验证通过的引脚映射（见 [`firmware/main/board_pins.h`](firmware/main/board_pins.h)）：

| 信号 | ESP32-C3 GPIO | 说明 |
| :--- | :---: | :--- |
| `SCK` | `IO4` | 原生 SPI2 `FSPICLK` |
| `SDA (MOSI/SIO)` | `IO6` | 原生 SPI2 `FSPID`，支持 3-Wire 双向回读 |
| `CS` | `IO7` | 手动片选，便于多阶段 `DC` 切换 |
| `DC` | `IO10` | `0`=命令 / `1`=数据 |
| `RST` | `IO3` | 低电平硬复位 |
| `BUSY` | `IO1` | 高电平忙信号 |
| `I2C SDA / SCL` | `IO20 / IO21` | 预留 100 kHz（兼容 `SHT40` 与 `SCD41`） |
| `BAT_ADC` | `IO0` | 预留电池分压采样 |

### 2. Pure-C ESP-IDF 固件与实机回读验证（Stage 1）
- **驱动实现**（[`firmware/main/ssd1683.c`](firmware/main/ssd1683.c)）：
  - 4 MHz SPI DMA 双平面写入（`0x24` BW：`1=白 / 0=黑`；`0x26` RED：`1=红 / 0=无红`），传输 30,000 B 耗时 `61 ms`。
  - 500 kHz 3-Wire SIO 硬件回读：实机读回状态寄存器 `Status(0x2F) = 0x01`、屏幕玻璃硅片温度 `Temp(0x1B) = 25.50 °C`，以及 BW / RED 双显存 4 区域抽检 `32/32` 逐字节精确匹配。
  - 标准 OTP 温度补偿三色全刷（`0x22=0xF7`）耗时 `20.3 s`，刷新完成后自动进入 Deep Sleep Mode 2（`0x10=0x11`）关断升压防残影；亦保留快速刷新接口（~11 s）。
- **服务端渲染原型**（[`firmware/tools/gen_demo_frame.py`](firmware/tools/gen_demo_frame.py)）：验证了「Python PIL 1-bit 渲染 → 15 KB BW + 15 KB RED 打包 → 终端直接刷屏 + 运行时状态叠加」的完整链路。
- **120 DPI 实屏观感结论（用于下一版排版升级）**：
  - 大/中字号（`16 px` 标题、`26~42 px` 数值、`14 px` 正文）在 120 DPI 下锐利清晰；
  - `12 px` 中文小字（尤其是红底反白和红色细体小字）在三色墨水屏物理颗粒下略发虚。
  - **后续 UI 排版规范**：中文正文统一提升至 **`≥ 16 px`**、标签 **`≥ 14 px`**、优先采用「黑字白底 / 红框红字粗体」替代小号红底反白，并精简同屏信息密度（例如 Todo 显示 3 条大字核心项，远距离一眼可读）。

### 3. 参数化 3D 外壳设计（`v2` 概念版）
- **脚本**：[`src/eink_dashboard_v1.py`](src/eink_dashboard_v1.py)（导出模型 [`GLB/eink_dashboard_assembly.glb`](GLB/eink_dashboard_assembly.glb)）
- **核心参数**：整机 `95.6 × 83.0 × 11.9 mm`，左右边框 `5.4 mm`、顶框 `5.7 mm`、底框 `13.7 mm`（含裸屏下巴与 180° 反折 FPC 弧度）；4× `M2×5` 隐藏螺柱藏于四角玻璃下方；右侧独立外露 C3 调试 USB-C、充电 USB-C 与拨动开关；背面 4× `N38 Ø12×3 mm` 磁铁与 `305060` 电池共面布置；左上角传感器独立隔热对流仓。
- **自动化检查**：50 零件完整装配（含 17 根 28AWG 走线）**0 干涉**；P2S PETG FDM DFM 三件全部 `OK`（`front_bezel_print` 仅 4 处四角隐藏螺柱 `~3.2 mm` 局部桥接提示）。

![CAD v2 爆炸图](previews/v2_exploded_front_labeled.png)

---

## 二、系统架构设计（薄客户端 + FnOS 独立 BLE 网关）

为什么采用**独立网关服务（FnOS 宿主机）**而不是塞进 Home Assistant 插件内部？
1. **硬件直通最干净**：蓝牙适配器（Beelink ME mini 板载 Intel AX211 BT 5.3 `/sys/class/bluetooth/hci0`）直接归 FnOS 宿主机 BlueZ 管理，避免把物理蓝牙强行透传给 libvirt 虚拟机里的 HA OS 导致重启掉设备或驱动冲突。
2. **职责彻底解耦**：HA 只负责「数据事实源」（温湿度实体、Todo 列表、天气、日程、提醒规则）；独立网关负责「复杂图形排版 + 1-bit BWR 抖动/字库渲染 + 帧哈希去重 + 刷新节流/夜间免打扰 + BLE 拆包下发」；ESP32-C3 只做极简低功耗执行器，固件几乎无需随 UI 改版而重刷。
3. **天然支持多屏扩展**：一台 FnOS 网关通过设备 MAC 映射管理客厅、卧室、玄关等多块看板，独立配置各房间布局与刷新策略。

```mermaid
flowchart LR
    subgraph Device["ESP32-C3 墨水屏终端（电池供电 · 多节点）"]
        SENS["SHT40 / SCD41 + 电池 ADC"]
        MCU["ESP32-C3 Pure-C<br/>60s 周期唤醒 / Deep Sleep"]
        EPD["4.2 寸 SSD1683 BWR<br/>(30KB 双平面)"]
        SENS --> MCU --> EPD
    end

    subgraph Gateway["FnOS 宿主机 · 独立 BLE 网关服务 (Python + BlueZ)"]
        SCAN["BLE 监听 / GATT 客户端<br/>(Intel AX211 hci0)"]
        LOGIC["策略引擎<br/>(Hash 比对 / 节流 / 夜间静默 / 多屏路由)"]
        RENDER["BWR 渲染引擎<br/>(PIL >=16px 大字排版 + RLE/zlib 压缩)"]
        SCAN <--> LOGIC <--> RENDER
    end

    subgraph HA["Home Assistant OS (VM)"]
        MQTT["MQTT Auto-Discovery<br/>(温湿度 / CO2 / 电量实体)"]
        STATE["HA 状态源<br/>(todo.* / 天气 / 日历 / Webhook)"]
    end

    MCU -- "1. 每 60s BLE 广播<br/>(温湿度/CO2/电量 + 当前 frame_hash)" --> SCAN
    SCAN -- "2. 上报传感器数值" --> MQTT
    STATE -- "3. WebSocket 订阅 / Webhook 触发" --> LOGIC
    SCAN -- "4. Hash 变更时 GATT 2M PHY 下发<br/>(~2-5KB 压缩帧, <0.3s)" --> MCU
```

### 核心通信与低功耗节拍
- **上行（每 60 秒）**：ESP32-C3 定时唤醒 → 读取温湿度（若为 SCD41 则每 60 s 跑 `measure_single_shot_rht_only`，每 5 min 跑完整 CO₂ 测量）+ 电池电压 → 发送轻量 BLE 广播（兼容 BTHome v2 字段 + 4 字节 `current_frame_hash`）→ 打开约 `100~200 ms` 短窗口等待网关是否发起 GATT 连接；若无新画面则立即回 Deep Sleep。
- **下行（按需刷新）**：FnOS 网关发现 `target_hash != device.current_frame_hash` 且满足节流条件（例如距上次刷屏 ≥ 5 分钟、非夜间静默时段）→ 主动 GATT 连接设备，使用 2M PHY + 247B MTU 在 `< 0.3 s` 内下发压缩后的 BWR 帧（`30 KB` 经 RLE/zlib 通常仅 `2~5 KB`）→ ESP32-C3 校验 CRC 后解压刷屏并更新 RTC 内存中的 `current_frame_hash` → 休眠。

---

## 三、后续路线图（Roadmap）

- [x] **Stage 1：纯 C ESP-IDF 底座与 SSD1683 实机点亮回读验收**
- [ ] **Stage 2：低功耗与传感固件**
  - 接入 `GY-SHT40`（`0x44`）与 `SCD41`（`0x62`）I²C 驱动及自适应探测
  - 引入 NimBLE：实现 60 s 周期唤醒 + BLE 广播（传感器数据 + `frame_hash`）+ 短窗口 GATT 帧接收与 zlib/RLE 解压刷屏 + ESP32-C3 Deep Sleep
  - 接入 `GPIO0` 分压电池电量检测
- [ ] **Stage 3：FnOS 独立 BLE 网关与 16px+ 高可读性渲染服务**
  - 在 FnOS 上启用 BlueZ (`hci0`)，搭建 Docker 化 Python BLE 网关（`bleak` + MQTT Discovery + HA WebSocket/Webhook）
  - 重构 400×300 BWR 模板（全面采用 `≥ 16 px` 大字号与像素级中文渲染，消除小字发虚），支持多房间设备配置与刷新节流
- [ ] **Stage 4：结构卡尺复测与整机装配**
  - 焊齐电池、充电板、拨动开关与传感器，实测厚度与线束余量并微调 `eink_dashboard_v1.py`
  - 切片打印 PETG 外壳、埋入 4× `N38` 磁铁并完成实机续航测试

---

## 快速构建命令

### 1. 编译与烧录固件（ESP-IDF v5.5）
```bash
source ~/esp/esp-idf/export.sh
cd firmware
idf.py set-target esp32c3
idf.py build
idf.py -p /dev/cu.usbmodem1101 flash monitor
```

### 2. 重新生成演示画面头文件
```bash
python3 firmware/tools/gen_demo_frame.py
```

### 3. 重建 3D 外壳模型
```bash
~/.local/bin/cad run src/eink_dashboard_v1.py
```
