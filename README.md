# 4.2" E-Ink Home Assistant Dashboard (`eink-ha-dashboard`)

基于 **4.2 寸 `SSD1683` (`GDEY042Z98`) 黑白红三色墨水屏 + `ESP32-C3 SuperMini` + `GY-SHT40 / Sensirion SCD41` + `305060 (1200mAh)` 锂电池** 的超窄边框磁吸式 Home Assistant 家庭温湿度 / CO₂ / Todo 看板。

采用 **「ESP32-C3 纯 C 极简薄客户端 + FnOS 宿主机独立 BLE 渲染网关 + Home Assistant 数据源」** 架构，面向多房间低功耗部署。

![Stage 1 实机点亮与回读验收](previews/hw_bringup_stage1.jpg)

---

## 当前里程碑与版本状态

| 模块 | 当前版本 | 验证状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **嵌入式固件 (`firmware/`)** | **Stage 2** (`ESP-IDF v5.5` 纯 C + NimBLE + SCD41) | **已实机烧录，SCD41 + 60s/300s 节拍 + BLE GATT 无线刷屏闭环验收通过** | `SCD41` (`0x62`, SN `0x846D03073B06`) 实测通读；每 `60s` 快速 50ms 测温湿 (`0x2196`) + 每 `5min` 单次测 CO₂ (`0x219D`)；NimBLE `0xE14B` 广播 + ROM `tinfl` zlib 解压 + 双重 CRC32 + USB 自动常亮 / 电池自动 Deep Sleep |
| **网关与渲染服务 (`gateway/`)** | **v0.3.0 FnOS BLE + HA 网关** | **已部署至 FnOS (`192.168.0.229:8780`) 并跑通真机蓝牙发现、遥测入库与 GATT 刷屏** | Docker 自包含 BlueZ/D-Bus 驱动 `hci0` + `bleak` 247B MTU 推送；提供 REST API、HA 状态主动推送（`HA_TOKEN`）/ 零 Token `rest:` 拉取 / 可选 MQTT 自动发现；单测 `5/5 PASS` |
| **参数化外壳 (`src/eink_dashboard_v3.py`)** | **`v3.2 SCD41` 审阅精修版（3.75 mm 三等边 + 分散供电 + 3D 丝印）** | **CAD 审阅预览与 P2S DFM 通过（已入库 Review Studio，尚未切片、未实物打印）** | `94.0×81.8×12.25 mm`（贴合实测 1.89/8.83 mm 玻璃边距，顶/左/右 3.75 mm 对称极窄边）；167 零件 0 干涉、ESP32-C3 单焊盘单线分散走线、4 块板带 3D 引脚丝印、仅用库存 5 色 28AWG 线；导出 [`GLB/`](GLB/) 与 [`STEP/`](STEP/) 供 `Tools/04_reviewer/` 审阅 |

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

## 二、确定性画布网关 (`gateway/`) 与接口契约

网关不绑定任何具体业务语义（不写死 Todo，也不隐式注入本机时间），而是作为 **400×300 @ 120 DPI 墨水屏显示与蓝牙投递网关**：
- **调用端（HA / 自动化脚本）全权决定**：顶栏房间名与时间字符串 `time_text`、右侧开放内容区（`Zone C`）的标题/徽章/自由混排条目（`alert`/`todo`/`done`/`info`/`kv`）及刷新优先级（`normal`/`urgent`）。
- **网关负责**：`Zone B` 本地传感器遥测聚合（来自终端 60 s 上报）、硬性 `≥ 16 px` 粗体防发虚排版与像素级自动折行/截断、`EINK v1` 二进制 zlib 压缩封包（30 KB → ~2.8 KB）与 CRC32 校验、最短刷新间隔节流与 BLE GATT 投递。

| Split 分栏模式 (`≥ 16 px` 新排版) | Full 全屏告警模式 |
| :---: | :---: |
| ![Split 预览](previews/v2_gateway_split_preview.png) | ![Full 预览](previews/v2_gateway_full_preview.png) |

### 网关 REST API 与 HA 接入
- `PUT /api/v1/devices/{id}/display`：HA 通过原生 `rest_command` 推送开放区 JSON（见 [`gateway/ha_examples/rest_command.yaml`](gateway/ha_examples/rest_command.yaml)），返回 `frame_hash`、压缩体积、渲染条数与 `truncated` 标志。
- `POST /api/v1/devices/{id}/uplink`：接收终端 60 s 遥测与当前 `current_frame_hash`，经阈值和节流判定后返回 `need_refresh` 决策。
- `GET /api/v1/devices/{id}/preview.png?scale=2`：实时查看 1:1 / 2× 像素级 BWR 渲染效果。
- `GET /api/v1/devices/{id}/frame.bin`：拉取带 24 字节包头与双重 CRC32 校验的 `EINK v1` 压缩二进制帧。

```mermaid
flowchart LR
    subgraph Device["ESP32-C3 墨水屏终端（电池供电 · 多节点）"]
        SENS["SHT40 / SCD41 + 电池 ADC"]
        MCU["ESP32-C3 Pure-C<br/>60s 周期唤醒 / Deep Sleep"]
        EPD["4.2 寸 SSD1683 BWR<br/>(30KB 双平面)"]
        SENS --> MCU --> EPD
    end

    subgraph Gateway["FnOS 宿主机 · 独立 BLE 渲染网关 (gateway/)"]
        SCAN["BLE 监听 / GATT 客户端<br/>(Intel AX211 hci0)"]
        LOGIC["策略引擎 (scheduler.py)<br/>(CRC32 比对 / 节流 / urgent 绕过)"]
        RENDER["确定性 BWR 渲染器 (renderer.py)<br/>(>=16px 大字排版 + zlib ~2.8KB)"]
        SCAN <--> LOGIC <--> RENDER
    end

    subgraph HA["Home Assistant OS (VM)"]
        MQTT["MQTT Auto-Discovery<br/>(温湿度 / CO2 / 电量实体)"]
        REST["rest_command / 自动化<br/>(决定时间 + 自由编排 Zone C 内容)"]
    end

    MCU -- "1. 每 60s BLE 广播<br/>(温湿度/CO2/电量 + current_frame_hash)" --> SCAN
    SCAN -- "2. 上报传感器数值" --> MQTT
    REST -- "3. PUT /display<br/>(时间 + 提醒/待办/快递混排 JSON)" --> LOGIC
    SCAN -- "4. Hash 变更时 GATT 2M PHY 下发<br/>(~2.8KB EINK v1 帧, <0.3s)" --> MCU
```

---

## 三、后续路线图（Roadmap）

- [x] **Stage 1：纯 C ESP-IDF 底座与 SSD1683 实机点亮回读验收**
- [x] **Stage 1.5：确定性画布网关软件闭环 (`gateway/`)、E2E 测试、`≥ 16 px` 新版排版与跨端 CRC32 真机验证**
- [x] **Stage 2：SCD41 传感驱动与低功耗 NimBLE 固件闭环**
  - [x] 焊接并接入 `SCD41` (`0x62`) 纯 C I²C 驱动（60s 快速 50ms 温湿度 + 5min 单次 CO₂ 节拍 + `0x36E0` 休眠）
  - [x] 引入 NimBLE：实现 60s 广播（`0xE14B` 遥测 + `frame_hash`）+ GATT 接收 `EINK v1` 压缩帧（ROM `tinfl` 解压 + 双 CRC32）+ USB/电池自动 Deep Sleep
  - [ ] 待接入 `305060` 电池 + 4.2 V 充电保护板 + `SS12D00` 开关与 `IO0` 电量 ADC 采样
- [x] **Stage 3：FnOS 宿主机蓝牙传输层与 HA 实网部署**
  - [x] Docker 容器化部署至 FnOS（自包含 BlueZ/D-Bus 驱动 `hci0`），跑通真机蓝牙发现与 GATT 无线刷屏
  - [x] 提供 [`gateway/ha_examples/rest_command.yaml`](gateway/ha_examples/rest_command.yaml)（HA 零 Token `rest:` 传感器 + `rest_command` 下发 + 自动化模板），以及可选 `HA_TOKEN` 主动推流与 MQTT Auto-Discovery
- [ ] **Stage 4：v3.2 外壳切片打印与整机装配**
  - 已完成 `v3.2 SCD41` 实测卡尺版建模（`94.0×81.8×12.25 mm`，`3.75 mm` 三等边，167 零件 0 干涉，P2S DFM 通过，已入库 Review Studio）；待确认后切片打印 PETG 外壳、焊齐电池开关并做整机续航实测

---

## 快速构建与测试命令

### 1. 运行网关端到端测试 & 本地启动 API 服务
```bash
python3 -m unittest discover -s gateway/tests -v
python3 -m gateway.server --host 0.0.0.0 --port 8780
```

### 2. 用网关渲染示例并同步导出固件头文件
```bash
python3 gateway/tools/render_to_firmware.py
```

### 3. 编译与烧录固件（ESP-IDF v5.5）
```bash
source ~/esp/esp-idf/export.sh
cd firmware
idf.py set-target esp32c3
idf.py build
idf.py -p /dev/cu.usbmodem1101 flash monitor
```

### 4. 重建 3D 外壳模型（v3.2 SCD41）
```bash
EINK_VARIANT=scd41 ~/.local/bin/cad run src/eink_dashboard_v3.py
```
