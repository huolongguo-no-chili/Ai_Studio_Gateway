# 文档导航与历史方案归档

本目录仅保留历史技术评审与重构归档记录；日常开发、部署与架构约束请直接查阅仓库根目录常驻文档。

## 1. 当前生效文档（唯一权威来源）

| 文档 | 用途 |
| :--- | :--- |
| [README.md](../README.md) | v5.0 六模型接口总览、Colab 一键部署、四级手动调度与鉴权使用说明 |
| [AGENTS.md](../AGENTS.md) | 不可违背的模型落盘路径契约、四级手动调度红线、前端规范与本地/Colab 运维约束 |
| [colab-operator SKILL.md](../.agents/skills/colab-operator/SKILL.md) | Google Colab 远程开卡排队、GPU 选型费率清单与跨平台（macOS / Windows）运维手册 |

## 2. 已归档历史方案（`doc/archive/`）

| 归档日期 | 归档文档 | 阶段背景与结项状态 |
| :--- | :--- | :--- |
| 2026-12-08 | [inference-gateway-remediation-plan.md](./archive/inference-gateway-remediation-plan.md) | 针对 `main@9abeec3` 的初版静态验收报告与整改草案（已完成真缺陷提取并归档）。 |
| 2026-12-08 | [inference-gateway-optimization-plan.md](./archive/inference-gateway-optimization-plan.md) | v5.0 务实优化终版方案：剔除 L4 机械拦截、重型网盘 OAuth、复杂会话与双守护进程等过拟合设计，并完成零双倍内存拷贝、低频刷盘缓存及热进程保留瘦身（已在 `main` 全量落地并通过 45 项回归测试）。 |
