# OpenSCENARIO 导出

本目录是由 `scripts/export_openscenario.py` 生成的近似 OpenSCENARIO 1.2 XML，用于把项目的 11 个 JSON 场景带到标准工具链中做检查/交换。

## 已包含

- `OpenSCENARIO` 根节点、`FileHeader`、`ParameterDeclarations`；
- 自车和场景参与者实体；
- 初始化 Teleport 位置；
- 时间触发事件；
- 车辆动作映射为 `LongitudinalAction/SpeedAction`；
- 行人 `walk_to` 映射为 Teleport（不保留步行动画）；
- 自定义动作放在 `UserDefinedAction/CustomCommandAction`。

## 重要限制

- **不是经过 ASAM XSD 认证的完整 OpenSCENARIO**，只是近似交换文件；
- 动态 `traffic`/`worksite` 块在 XML 中按默认数量展开，运行时仍由项目执行器生成；
- `ego_within` 触发没有精确映射为 OpenSCENARIO 条件；
- 天气参数、相机噪声、多车协商策略没有完整标准映射；
- **项目的真正运行入口仍是 `scripts/run_scenarios.ps1`，不是 OpenSCENARIO 播放器**。

重新生成：

```powershell
.\runtime\python\python.exe .\scripts\export_openscenario.py
```

生成后可用任意 XML 解析器检查文件结构；如果要声称“符合 ASAM OpenSCENARIO”，还需要 XSD 校验和在标准播放器中回放验证。