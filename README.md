# 魏公村路口纯软件自动驾驶仿真

基于 **Unreal Engine 5 + CARLA 0.10.0** 的纯软件第一人称驾驶仿真与极端场景测试项目。

> **范围说明**：本项目按课程批准的“纯软件仿真”口径提交。不使用 VR 头显、6DoF、方向盘或踏板；没有 VR 专家数据和 VR/屏幕效率对比。不能把它描述为完整 VR 平台。

## 项目内容

- 魏公村路口低精度 UE 场景；
- 屏幕第一人称/车头视角驾驶；
- 11 类参数化极端场景；
- 雨、雾、夜间、湿路面；
- 施工锥桶、行人、前车急刹、对向占道、无保护左转、多车冲突；
- 规则式自动驾驶程序：真值感知 → 规划 → 控制；
- 11 场景 ×20 次随机化测试；
- 6 组真人屏幕驾驶数据，覆盖 5 个场景；
- Scenic 参数采样；
- 近似 OpenSCENARIO 1.2 导出。

## 最近结果

| 指标 | 结果 |
|---|---:|
| 场景 | 11 |
| 运行 | 220 |
| 安全通过 | 173/220（78.6%） |
| 无违规通过 | 170/220 |
| 自车碰撞运行 | 25/220 |
| 自车碰撞事件 | 31 |
| 闯红灯（课程套件） | 0 |
| 超速运行 | 8/220 |
| 逆行运行 | 13/220 |
| 不按车道运行 | 15/220 |
| 接管请求代理 | 69 |
| 真人接管 | 0（无接管接口） |

红灯专项 `red_light_run`：20/20 越线，共 60 次事件，0 碰撞。

## 目录

```text
github_submission/
  README.md
  项目要求.md
  docs/                  报告、验收、专家数据说明
  scripts/               场景执行器、规则式程序、采集与导出工具
  scenarios/             11 个 JSON、Scenic、OpenSCENARIO
  data/                  rule_20 原始数据、汇总、真人驾驶数据
  figures/               场景截图
  map/                   魏公村地图说明
  source/                CARLA 自定义地图内容与天气源码
```

## 环境要求

- Windows 10/11；
- Unreal Engine 5.5（CARLA 定制版）；
- CARLA 0.10.0 源码版；
- Python 3.11（项目使用 `runtime/python`，不包含在本提交中）；
- Python 包：`numpy`、`pygame`、`Pillow`。

`runtime/`、CARLA 引擎源码和 Unreal 二进制没有放进提交包，原因是体积过大；运行前需要本地准备。

## 安装与运行

1. 准备 CARLA 源码工程和 Unreal 引擎；
2. 把 `source/Content/Weigongcun` 复制到：

   ```text
   <CARLA>/Unreal/CarlaUnreal/Content/Weigongcun
   ```

3. 把 `source/WeigongcunWeather.h/.cpp` 放到：

   ```text
   <CARLA>/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Weather/
   ```

4. 把 `source/CarlaGameModeBase.cpp` 覆盖到：

   ```text
   <CARLA>/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Game/
   ```

5. 修改 `scripts/run_scenarios.ps1`、`scripts/start_manual_scenario.ps1` 中的 `$project`、`$editor` 路径；
6. 重新编译 `CarlaUnrealEditor`。

### 跑场景

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Extreme `
  -Repeat 20 -Randomize -Seed 2026 -RequireExecution `
  -SpecDir .\scenarios\course11_candidate `
  -Tag final20 -Out .\data\rule_20_reproduced.json
```

### 桌面第一人称驾驶

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_weigongcun_drive.ps1
```

### 场景真人采集

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_manual_scenario.ps1 `
  -ScenarioId ped_cutin -Operator driver01
```

## 重要限制

- 不是 VR 头显平台，没有 6DoF、方向盘或踏板；
- 规则式程序使用 CARLA **真值感知**，不是摄像头/激光雷达检测；
- 无保护左转仍使用 CARLA BasicAgent；
- 多车协商仍弱，`multi_vehicle_interaction` 通过率约 25%；
- 施工场景 0% 通过是设计预期：车道被占，自车停车；
- OpenSCENARIO 是近似导出，未做 ASAM XSD 认证；
- 视觉相似度 ≥0.8 未验证；
- 真人数据只有屏幕键盘驾驶，不是 VR 专家数据；
- `lead_brake` 的真人数据没有刹车输入，若研究制动反应需重录。

## 数据与报告

- [技术报告](docs/技术报告.md)（研究问题—方法—实验—结论，主报告）
- [数据口径说明](docs/数据口径说明.md)（**先读这个**：唯一权威数字是 173/220，机读版 `data/final_numbers.json`）
- [视角对照实验方案](docs/实验方案_视角对照.md)（替代 VR/屏幕效率对比的设计与工具）
- [最终交付说明](docs/纯软件项目最终交付说明.md)
- [自动驾驶程序测试报告](docs/自动驾驶程序测试报告.md)
- [场景库验收报告](docs/场景库验收报告.md)
- [专家数据汇总](docs/专家数据汇总.md)
- [交付检查清单](docs/交付检查清单.md)
- [20 次测试汇总](data/rule_20_summary.md)
- 逐次算法数据：`data/rule_20.json`

## 数据许可

地图来源包含 OpenStreetMap 数据，遵循 ODbL 1.0；卫星影像仅用于课程内重建参考。上传公开仓库前请确认课程/学校对影像和地图数据的使用许可。