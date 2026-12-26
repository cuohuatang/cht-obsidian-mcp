# Third-Party Notices

## Harness² MCP wrapper（cuohuatang/harness2）

`src/cut_obsidian_mcp/modules/harness.py`、`src/cut_obsidian_mcp/references/harness2-usage.md`
与 `scripts/harness2_doctor.sh` 移植自 [cuohuatang/harness2](https://github.com/cuohuatang/harness2)
的 harness2-mcp 与 skill 部分，依据 **Apache License 2.0** 使用。

- 上游许可证全文：https://www.apache.org/licenses/LICENSE-2.0
- 上游所包装的 Harness² 本体（Google Research）同为 Apache-2.0：
  https://github.com/google-research/harness2
- 本仓库主体为 MIT 许可；上述文件保留 Apache-2.0 许可与署名。

Apache License 2.0 要点：保留版权声明与许可副本、注明修改、携带 NOTICE 文件（如有）。
本次移植的修改：工具名加 `cm_harness2_` 前缀、新增 `self_doctor()` 自体检与
`STANDING_ORDERS` 闭环沉淀条目、手册增加 cht-obsidian 集成说明。

## AgentPilot 教练嫁接（HKUDS/AgentPilot，V0.8.1）

`src/cut_obsidian_mcp/modules/agentpilot.py`、`src/cut_obsidian_mcp/references/agentpilot-usage.md`
参考了 [HKUDS/AgentPilot](https://github.com/HKUDS/AgentPilot)（**MIT License**）的设计理念
（"给现有 Agent 当教练省 token"、Online Policy Learning、下一步决策与预算分配），
由本仓库独立实现为本地免 key 的 MCP 教练桥接层，**未复制其源码**。

- 上游许可证：MIT，https://github.com/HKUDS/AgentPilot/blob/main/LICENSE
- 本仓库主体同为 MIT；此处仅作理念归属与致谢。
- 同生态致谢：NousResearch/hermes-agent（常驻自治框架）、sous-labs/songe（本地模型蒸馏适配器），
  三者与 AgentPilot 定位互补，本插件仅做概念说明与衔接指引，未包含其代码。

