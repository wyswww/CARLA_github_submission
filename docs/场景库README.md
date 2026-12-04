# 魏公村路口极端场景库

> **结果口径提示**：本文出现的 163/220 是 2026-11-06 的纯追踪基线结果。
> 当前权威结果为 **173/220（78.6%）**，见 [`数据口径说明.md`](数据口径说明.md)。场景定义与指标说明不受影响。

2026-11-05 新增的**课程覆盖版**位于 `scenarios/course11_candidate/`，包括雨天、
对向车辆侵入、施工、无保护左转和多车交互等 11 个场景；其说明及试运行结果
见该目录。施工场景的锥桶已放在自车车道中心线正前方，自车会在锥桶前停车，
因此该场景按设计不通过。本文下面的表格描述的是保留的原始库，不包含这些新增场景。

11 个极端场景加 1 个独立的空跑自检场景：用 JSON 声明式描述交通场景，由一个自建执行器在 CARLA
里复现并统计指标。不依赖 Scenic 或 scenario_runner，因此不受它们的版本兼容性
约束；词汇表按 OpenSCENARIO 的思路组织（ego / actors / trigger / action /
weather），但没有声称符合该标准。

## 当前执行方式和 Scenic 接入

目前现有 JSON 由项目自建执行器运行；官方 CARLA 0.10.0 已提供 Scenic 3 的
使用说明，不能认为 Scenic 仅支持 0.9.x。本机 Scenic 环境与魏公村地图的
接入仍需单独验证。教程所用 ScenarioRunner 模型需要对应 UE5 分支；Scenic
自身 CARLA 模型不一定需要 ScenarioRunner。

自建执行器只用到稳定接口（spawn、apply_control、tick、碰撞传感器），代价是
场景语言比较朴素，收益是在这台机器上确实跑得通。

## 运行

```powershell
# 仅运行 11 个极端场景，每个运行 1 次；输出单独保存
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Extreme -RequireExecution -Repeat 1 -Tag extreme11 -Out .\outputs\scenarios\extreme11.json

# 11 个极端场景和空跑基线，共 12 个；按驾驶安全条件决定退出码
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Repeat 1 -Tag demo

# 只跑指定场景
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Scenarios 'ped_cutin,lead_brake'
```

20 次随机化验证（课程覆盖版 11 个场景，每场景 20 次）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Extreme `
  -Repeat 20 -Randomize -Seed 2026 -RequireExecution `
  -SpecDir .\scenarios\course11_candidate `
  -Tag course11_20 -Out .\outputs\validation\course11_final_20.json
.\runtime\python\python.exe .\scripts\summarize_validation.py `
  .\outputs\validation\course11_final_20.json
```

2026-11-06 的结果：220/220 执行、418/418 动作触发、163/220 安全通过；
`construction_lane` 0% 是车道被占后的预期停车，`multi_vehicle_interaction`
15%、`signals_off` 20% 是当前真实短板。多车场景已参数化为车辆数 2–4、
到达间隔 0.2–1.6 s；施工、行人、前车、对向、左转和天气也都有各自参数。
详细报告见 `outputs/validation/场景库验收报告.md`。

脚本会自己起一个无头服务器（nullrhi，端口 2010），跑完关闭。默认结果写入
`outputs/scenarios/latest.json`，可通过 `-Out` 指定其他文件。`-RequireExecution`
使退出码检查全部场景是否执行且脚本动作触发；不使用时退出码检查驾驶安全
`passed`。两种模式均保留每个场景的安全结果，危险场景中发生碰撞不会被改成安全通过。
请不要在手动驾驶或其他编辑任务使用工程时运行；脚本检测到活动编辑器会停止。

## 场景清单

| id | 名称 | 考察点 |
|---|---|---|
| `smoke_ego` | 空跑基线 | 只有自车，验证执行器本身没问题。这个场景不通过，说明问题在执行器而不是场景 |
| `ped_cutin` | 路边行人横穿 | 路缘行人突然横穿 |
| `fog_cutin` | 雾中行人横穿 | 雾天环境中的相同行为，不作为感知性能验证 |
| `night_cutin` | 夜间行人横穿 | 低照度下的识别与制动时机 |
| `lead_brake` | 前车路口前急刹 | 跟车距离与紧急制动；前车先急刹再起步 |
| `signals_off` | 信号失效 | 全路口信号灭灯，自车必须自行判断冲突 |
| `red_light_run` | 全红穿越 | 把路口锁成红灯，验证闯红灯指标真的会响 |
| `cross_traffic_conflict` | 横向车流抢行 | 信号正常，对方违规驶入冲突区 |
| `pedestrian_pair` | 两名行人先后横穿 | 第一个刚过、第二个又进来，考察连续冲突 |
| `truck_occlusion` | 大车遮挡下的行人横穿 | 遮挡体更高，行人出现得更晚 |
| `lead_brake_fog` | 浓雾中前车急刹 | 与 `lead_brake` 对照，检验能见度是否影响决策 |
| `occluded_pedestrian` | 停车遮挡下行人横穿 | 遮挡区域中的行人出现 |

## 指标

| 指标 | 含义 |
|---|---|
| `collisions` | 碰撞事件。同一对 actor 在 1 s 内的连续接触只记一次，避免一次撞击刷出几百条 |
| `collisions.impact_count` | 冲量 ≥ 1.0 的被称为 impact，低于此值算刮蹭 |
| `ego_impact_count` | 自车作为一方的 impact 数，`passed` 直接看它 |
| `min_distance` | 自车与各 actor 的中心距离最小值 |
| `min_ttc` | 最小碰撞时间。按视线方向闭合速度算，只在距离 ≤ 15 m 时统计；是筛查指标，不是认证的安全替代指标 |
| `completed_route` | 是否在时限内到达终点 |
| `violations.red_light` | 闯红灯次数。判定方式见下 |
| `violations.off_road` | 驶出 Driving 车道的累计时长 |
| `violations.speed_limit` | **不可用**：本关卡的 OpenDRIVE 没有限速数据 |

`passed = 无 impact、到达终点且没有记录红黄灯越线`；越线使用近似几何判断，
其误差和未覆盖的违规类型见下。原先仅在部分场景纳入红灯指标，2026-11-05
起所有场景都纳入，因此旧的安全通过数不能与新结果直接比较。
`scenario_executed` 仅表示仿真执行且所有预设动作触发，并非安全通过，也不能
单独证明动作达到了期望效果；`actions_fired`、`actions_expected`、动作事件及
参与者 `displacement_m` 用于核查触发和移动。基线 `smoke_ego` 没有预设动作。
每次运行后恢复原天气和信号灯状态，避免前一场景污染后一场景；重复运行目前
是相同设置的复测，`seed` 并未做随机参数采样。

### 闯红灯怎么判的

关卡里有 5 个真实信号灯（`traffic.traffic_light`）。`get_affected_lane_waypoints()`
在这个关卡返回空，而 `waypoint.s` 在不同车道之间不可比（实测会让判定提前十几米），
所以判定走几何：

1. 用 `get_stop_waypoints()` 取每个灯的停止线位置和该处车道朝向；
2. 每帧把自车位置投影到"沿停止线法向"和"横向"两个方向；
3. 当"沿法向"从负变正（越过停止线）、横向偏差 < 12 m、且此刻该灯为红或黄 →
   记一次闯红灯。

这仍然只是**近似**：停止线用的是 CARLA 从 OpenDRIVE 解析出来的位置，未与现场核实；
横向阈值 12 m 在窄路口可能把邻车道算进来。

## 格式

完整字段说明写在 `scripts/scenario_lib/spec.py` 的模块 docstring 里。最小例子：

```json
{
  "id": "ped_cutin",
  "map": "Weigongcun_ThreePhaseNoWalls",
  "junction_centre": [300.226, -299.539],
  "duration_s": 28.0,
  "ego": {
    "spawn": {"near": [312.0, -252.0], "toward_junction": true},
    "goal": [293.0, -390.0],
    "target_speed": 8.5
  },
  "actors": [
    {"role": "pedestrian", "kind": "walker",
     "spawn": {"x": 321.5, "y": -283.0, "z": 0.3},
     "behaviors": [
       {"trigger": {"type": "ego_within", "point": [321.5, -283.0], "distance_m": 22.0},
        "action": {"type": "walk_to", "target": [301.0, -284.0], "speed": 1.55,
                    "exit_distance_m": 8.0}}
     ]}
  ]
}
```

坐标一律是 CARLA 世界米（东为 +X，南为 +Y），与 `maps/weigongcun/export/` 下的
其它文件一致。

## 已知限制（重要）

1. **自车是"替身算法"，不是自动驾驶系统。** 它按预生成路线纯追踪行驶，用一个
   简单的车距限速规则避让，不具备感知。现在默认 `obey_signals: true`：场景开始时
   会把自车本进口的停止线灯锁成绿灯，并在红灯/黄灯时于停止线前 22 m 开始刹车；
   `red_light_run` 显式设置 `obey_signals: false`，保留"故意闯红灯"的指标回归用途。
   因此：
   - `red_light_run` 仍会报红灯越线，这是**预期结果**；
   - `signals_off` 里它会撞上横向车流，这也是预期结果——信号关闭后它没有路权判断能力；
   - `fog_cutin` / `night_cutin` 的数值与 `ped_cutin` 完全相同，因为天气只影响
     渲染，不影响这个控制器。**这三个场景目前只能证明"环境可以复现"，不能证明
     "恶劣天气更难"。** 要拿到有意义的差异，必须接入真正使用图像的算法。
2. **红绿灯违规指标只覆盖"越线"，不覆盖"未让行"。** 转弯车未让直行、未让行人
   这类违规没有实现。停止线横向关联阈值是 6 m，避免把相邻车道的红灯算到自车头上
   （此前 12 m 会误报 `light_id=3` 的 11.4 m 偏移）。
3. **场景范围有限。** 现有 12 个（11 个极端 + 1 个基线）覆盖行人、跟车、信号失效、
   闯红灯、横向抢行五类；还缺非机动车横穿、路口内停车、左转未让直行等用例。
4. **单次运行、无随机化。** 每个场景只跑 1 次，没有参数扰动（速度、时机、
   行人起点）。统计意义上的通过率需要 `--repeat` 配合参数采样。
5. **行人已改为 CARLA AI 行人（有步行动画）。** `walk_to` 现在创建
   `controller.ai.walker`，行人在 `Content/Weigongcun/Maps/Nav/Weigongcun_ThreePhaseNoWalls.bin`
   上按人群（Detour crowd）行走进而驱动骨骼动画，不再由执行器逐帧平移 transform。
   执行器在场景开始时调用 `world.set_pedestrians_cross_factor(1.0)`，让行人可以
   使用跨路过滤器；行人到达 `target` 后会沿原方向再走 `exit_distance_m` 米
   （默认 8 m，可在 `walk_to` 里覆盖）离开车道，避免停在路中间把自车卡住。
   该 `.bin` 是本项目补的：以 CARLA 自带的 `OpenDriveMap.obj` 为底，在路口
   `x∈[280,330], y∈[-310,-260]` 叠加一块 `sidewalk` 平面后用 `RecastBuilder.exe`
   烘焙，因此覆盖的是路口可步行区域，**不是**包含建筑、路缘细节的完整导航网格。
   若要得到与路网完全贴合的路径，应按 `Util/BuildTools/Import.py` 的流程用本关卡
   的 FBX/OBJ 重新烘焙；替换 `.bin` 后需清掉客户端缓存
   `%USERPROFILE%\carlaCache\<version>\Weigongcun\Maps\Nav\`（或改文件名），否则
   客户端会继续用旧文件。
6. **天气已接入，但依赖本仓库改过的 CARLA 源码。** 原关卡没有 `AWeather` actor，
   GameMode 也没有 `WeatherClass`，所以 `world.set_weather(...)` 会被服务端以
   `weather is disabled` 忽略，夜间/雾天参数不生效。现在
   `CarlaGameModeBase.cpp` 在无天气类时会回退生成原生 `AWeigongcunWeather`
   （`Plugins/Carla/Source/Carla/Weather/WeigongcunWeather.*`）：它每帧读取
   `AWeather::GetCurrentWeather()`，控制关卡里的方向光、天光、雾和天空可见性。
   因此 `night_cutin` 和 `fog_cutin` 现在会真实变暗/起雾。夜间还加了自车/车辆自动
   开灯、路口四角 `BP_StreetLight` 和更高的夜间天光补光；`night_cutin` 截图亮度
   约 31.9（白天约 98），`fog_cutin` 顶部亮度约 190，夜间的路面和行人不再全黑。
   注意：
   - 这套改动需要重新编译 `CarlaUnrealEditor`（见下方“重新编译”）；
   - 原关卡的 `SkyAtmosphere` 会把自制地图的地面遮成黑色（行星地面盘），
     已从关卡移除，天空底色由指数高度雾提供，所以天空不是物理大气；
   - `viewer.py` 的 `CARLA_SCENARIO_PREVIEW_CAPTURE` 默认等 20 帧后再截图，避免截到
     天气生效前的第一帧；可用 `CARLA_SCENARIO_PREVIEW_CAPTURE_FRAME` 改等待帧数
     （夜景建议 100，能看到路口）；同时已关闭旧的深度图“屏幕雾”，只显示原生雾，
     防止 `fog_cutin` 被叠加两次；
   - 雨天由 `AWeigongcunWeather` 做两层效果：一是加载 `/Game/Carla/Static/Particles/rain/PS_Rain`
     三维雨粒子，`RainDensity`/`RainVelocity` 由 `precipitation` 驱动并跟随玩家相机；
     二是保留 `M_screenDrops` 镜头雨滴。`wetness >= 30` 时把 `M_Road_AsphaltRough`
     等路面材质临时替换为 `MI_WetAsphalt01`，天气转干后恢复原材质；同时把
     `Wetness`/`Puddles` 写入 `WeatherMaterialParameters` 集合。注意这仍是
     “湿沥青材质替换 + 粒子雨”，不是会积水的物理水面或真实轮胎水雾；
   - 要更深夜景可把 `night_cutin.json` 的 `sun_altitude_angle` 调到 `-30°` 以下，
     并补路灯/车灯；`-8°` 目前已经能看出明显夜间。
7. 依赖关卡 `Weigongcun_ThreePhaseNoWalls`。换成别的关卡需要同步改
   `map` 字段与坐标。

## 最近一次全量结果

12 个场景全部执行成功、17/17 动作触发，**9/12 通过**：

- `cross_traffic_conflict`：1 次碰撞，按设计失败（横向抢行）
- `red_light_run`：3 次红灯越线，按设计失败（故意闯红灯）
- `signals_off`：2 次碰撞、10 帧越界，按设计失败（信号失效后无路权判断）

其余 9 个通过。结果文件：`outputs/scenarios/all_signal_final.json`。自车默认
`obey_signals: true`；非信号场景会在开始时把本进口灯锁绿，`red_light_run` 显式
设为 `false` 以保留指标回归用途。

## 重建行人导航网格

```powershell
runtime\python\python.exe scripts\build_pedestrian_navmesh.py
```

脚本读取 CARLA 自带的 `Content/Carla/Maps/Nav/OpenDriveMap.obj`，在路口插入
`sidewalk` 平面，调用 `runtime/carla/.../Tools/RecastBuilder.exe` 生成
`Content/Weigongcun/Maps/Nav/Weigongcun_ThreePhaseNoWalls.bin`。服务器与客户端的
Content 不在本仓库时，用 `--content` 指向实际 CARLA Content。项目内
`assets/nav/` 保留一份生成的 `.bin` 供对照。新增或修改的行人目标点应落在该
平面范围内（默认 `x∈[280,330], y∈[-310,-260]`）；超出时用
`--bounds X0 X1 Y0 Y1 Z` 扩大平面后重新烘焙。

## 重新编译天气改动

修改 `WeigongcunWeather.*` 或 `CarlaGameModeBase.cpp` 后，关闭所有
`UnrealEditor.exe`，再执行：

```powershell
D:\UnrealEngine5_carla\Engine\Build\BatchFiles\Build.bat CarlaUnrealEditor Win64 Development `
  -Project="E:\CarlaSource\carla-0.10.0\Unreal\CarlaUnreal\CarlaUnreal.uproject" -WaitMutex
```

编译完成后 `Plugins/Carla/Binaries/Win64/UnrealEditor-Carla.dll` 会更新；不重新编译
时仍会走旧的“Missing weather class”路径。

## 文件

```
scenarios/weigongcun/*.json        场景定义
scripts/scenario_lib/spec.py       格式与默认值
scripts/scenario_lib/engine.py     执行器（生成、触发、控制、指标）
scripts/scenario_lib/route.py      路线生成 + 纯追踪控制器
scripts/scenario_lib/metrics.py    距离/TTC/碰撞统计（可脱离 CARLA 单测）
scripts/run_scenarios.py           命令行入口
scripts/run_scenarios.ps1          起服务器 + 跑场景
scripts/build_pedestrian_navmesh.py 重新烘焙行人导航网格
assets/nav/Weigongcun_ThreePhaseNoWalls.bin 行人导航网格副本
outputs/scenarios/latest.json      最近一次的结果
```

