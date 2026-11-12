# 魏公村课程覆盖版：11 个场景

这是在原有 `scenarios/weigongcun` 基础上另建的一套独立场景，不覆盖原库。场景位于假设路网的 `Weigongcun_ThreePhaseNoWalls`。原有行人横穿、雾天、夜间、前车急刹、停车遮挡与信号失效六个场景继续使用；另加入雨天行人、对向车辆侵入、施工占道、无保护左转和无信号多车交互五个场景，共 11 个。实际信号、车道和路侧设施并非现场测绘。

执行器按每个 JSON 的 `ego`、`actors`、`behaviors` 和天气生成车辆、行人及锥桶，用固定 0.05 秒仿真步长控制行为，记录动作、轨迹、碰撞和近似红黄灯越线。除无保护左转仍使用 CARLA BasicAgent 外，其余场景使用 `scripts/scenario_lib/autopilot.py` 的规则式程序：真值感知 → 停车/让行规划 → 纯追踪 + 速度控制；它不是图像感知或 ROS 导航栈。

各场景现在带有 `parameters` 参数范围，`--randomize` 会按场景选择参数：

- 天气/低能见度：降雨、雾浓度、太阳高度、相机噪声和对比度；
- 行人：出生点、触发距离、速度；
- 前车急刹：跟车距离、前车油门、刹车强度、刹车/再起步时机；
- 对向违规：对向车位置、速度、占道转向、回正和刹停时机；
- 施工：`worksite` 块按封闭车道数和施工区长度生成锥桶与工人；
- 无保护左转：通过 `traffic` 块生成 1–3 辆对向直行车，并随机化数量、间隔和油门；
- 多车博弈：`vehicle_count` 2–4、`arrival_gap_s` 0.2–1.6 s。
- 前车/对向/左转：前车目标速度与减速度、对向占道米数与持续时间、自车左转释放延迟。
- 多车协商：`first_arrival` 先到先走策略，记录让行次数和死锁。

`construction_lane` 的施工区按参数生成，纯追踪控制器在锥桶前约 8 m 停车，因此该场景**按设计无法到达目标**，`completed_route=false`、`passed=false` 且 `ego_impact_count=0` 是预期结果，不是碰撞失败。`multi_vehicle_interaction` 当前仍没有多车让行/协商策略，因此它测量的是冲突，不是已实现的协商。行人用坐标步进移动，不带步行导航和动画。

在项目根目录关闭其他 CARLA 会话后，运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Extreme -RequireExecution -SpecDir .\scenarios\course11_candidate -Tag course11 -Out .\outputs\scenarios\course11.json
```

`-RequireExecution` 仅要求运行完成且事件触发，安全判定仍记录在 `passed`。去掉此选项时任一安全失败都会使进程返回非零。参考 [首次试运行结果](首次试运行结果.md) 和 `outputs/scenarios/course11_all.json`；那次是单次样本，不是统计通过率。

## 观看场景

在项目根目录双击 `观看魏公村场景.bat`，输入 1–11 选择场景。程序会加载魏公村地图并打开跟随车辆的窗口，自动播放一次；按 Esc 可提前关闭。要看另一个场景，重新打开入口再选择。模拟结束窗口会自动关闭，结果写到 `outputs/scenarios/watch_latest.json`。首次加载可能需要几分钟。它播放的是当前配置的一次新仿真，不是上次统计运行的录像；自车由程序控制，不能在此窗口用键盘驾驶。

雾天观看窗口使用与 RGB 同步的深度图，对远处画面叠加示意雾效；这是观看窗口的图像处理，不代表地图中的所有 CARLA 相机或其他传感器都已加入真实雾效。雨天场景已接入三维 `PS_Rain` 粒子（密度/速度由 `precipitation` 驱动，跟随玩家相机）和 `M_screenDrops` 镜头雨滴；`wetness >= 30` 时路面材质会临时替换为 `MI_WetAsphalt01`，形成湿沥青反光，天气转干后恢复。`Wetness`/`Puddles` 也写入 `WeatherMaterialParameters`，但当前仍是材质替换和粒子雨，不是会积水的物理水面。低能见度场景还会按 `camera.noise_stddev` 和 `camera.contrast` 在观看 RGB 画面上叠加噪声/对比度，用来说明传感器退化；无头指标运行不受该显示层影响。路边行人、雾天行人与雨天行人的初始位置、触发距离和自车停车余量已重新调整，以便车辆与行人在路口形成接近和让行。最近距离为双方中心距，不是车身与行人的净空。

也可在 PowerShell 指定场景：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Watch -RequireExecution -Scenarios ped_cutin -SpecDir .\scenarios\course11_candidate
```

`variations.scenic` 定义参数分布，`scripts/sample_course11_scenic.py` 将样本写到单独目录，以供自建 CARLA 执行器读取。当前 Scenic 采样包括：自车目标速度、事件时间、行人速度和横向偏移、车辆油门、天气强度、相机噪声、前车间距、对向占道、施工区长度、交通数量和到达间隔。Scenic 仍只负责参数采样，动态行为由本项目 JSON 和执行器实现，不能将其称为 Scenic 原生 CARLA 动态仿真。安装在 `runtime/scenic_deps` 中的依赖需要与本项目的 `runtime/python/python.exe` 配合使用。该参数生成和运行链以实际测试记录为准。

`scripts/export_openscenario.py` 还会把 11 个 JSON 导出到 `openscenario/*.xosc`。这些文件是近似交换格式，不是经过 ASAM XSD 校验或在标准播放器中回放的完整实现，详见 `openscenario/README.md`。

例如，生成一组可复现的参数并运行：

```powershell
.\runtime\python\python.exe .\scripts\sample_course11_scenic.py --seed 43 --out .\outputs\scenarios\scenic_sample_43
powershell -ExecutionPolicy Bypass -File .\scripts\run_scenarios.ps1 -Extreme -RequireExecution -SpecDir .\outputs\scenarios\scenic_sample_43 -Tag scenic43 -Out .\outputs\scenarios\scenic_result_43.json
```

生成器拒绝覆盖非空输出目录；重新采样时换一个输出目录。相同种子生成相同参数：自车目标速度、事件时间、行人速度/位置、车辆油门、天气强度、相机噪声、前车间距、对向占道、施工区长度、交通数量和到达间隔都会写入样本。输出 JSON 的 `scenic_sample` 包含各项取值。不同种子的多次运行需分别生成目录并执行；`-Repeat` 只重复相同样本，不会自动重新采样。参数的变化不证明所有样本都会按预期形成危险冲突，仍应检查具体轨迹。

仍需注意：控制器不会依据图像感知或主动遵守信号，也不具备多车协商；遮挡程度需逐帧核验。越线判定和施工设施位置为近似，地图真实精度、VR 人工驾驶演示与大量随机重复的算法统计尚待后续验证。
