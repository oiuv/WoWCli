# WoWCli 练级实测 BUG 列表

记录 2026-12-14 起以普通玩家身份练级（艾蕾薇，人类圣骑，wow.gameivy.com）过程中发现的问题。
与 [FEATURES.md](FEATURES.md) 的「等待服务端修复」清单分开维护；这里只记练级途中**新发现**的项。
每项注明：现象、定位线索、归属（服务端 / 客户端）、复现状态。

## 验证状态（2026-12-14 实测）

| 编号 | 归属 | 实测确认 | 证据 |
| --- | --- | --- | --- |
| S1 | 服务端 | ✅ 已确认 | 32 次 gossip（免费/付费各 16）42414/42417 始终 0/1 |
| S2 | 服务端 | ✅ 已确认 | 任务物品 Bear Rump(60497) 掉给无该任务的 4 个 bot 各 8 个，玩家 0/8 |
| C1 | 客户端 | ✅ 已确认 | quest-go 76/60 洞内标记报 no navigable surface；goto-path 洞底 z 成功 |
| C2 | 客户端 | ✅ 已确认 | 26391 交付被拒时 quest_complete 仍发出，quest_offer=requirements_missing |
| C3 | 客户端 | ✅ 已确认 | kind=gameobject 返回 unit；kind=go 返回 Bundle of Wood(176793) |
| C4 | 客户端 | ✅ 已确认 | 三次飞行 position 停起飞点，zone_name 随飞越变化 |
| O1 | 待排查 | ⚠️ 未确证 | 离线 nav 多查询正常；live7 短段实际完成（战斗拖慢误判）；live5 停滞待复现 |

## 服务端

### S1. 西部荒野 26209「Murder Was The Case That They Gave Me」线索信用缺失
- **现象**：任务需收集 4 条线索（目标 42414/42415/42416/42417）。与 Jansen Stead 流浪者交谈选 gossip 选项后，只随机给 42415、42416 两条；42414、42417 始终 0/1。
- **复现**：对 42383/42384/42386/42391 反复 gossip-open + gossip-choose（免费选项 0 与付费选项 1 各 16 轮，共 32 次），42414/42417 从不计数。
- **定位**：gossip 菜单 11635；SmartAI「random gossip」动作 87 从 actionlist 2620902–2620905 随机选；各 actionlist 动作 86 施放 killcredit 法术 79181/79182/79183/79184（对应 4 条线索）。疑似 79181/79184 的 killcredit 未生效，或随机池实际只命中 79182/79183。
- **影响**：西部荒野主线（Horatio Laine 42308 起始）被该任务卡住，无法继续。
- **状态**：已确认，等服务端修复。任务已放弃。

### S2. 任务物品被 bot 队友拾取，玩家任务不计数
- **现象**：玩家接任务 26860「Thelsamar Blood Sausages」（收集 Bear Rump 60497×8）。击杀 Black Bear(1186) 后，Bear Rump 掉给**没有该任务的 4 个 bot**（Arimo/Ubiblan/Petink/Maggie 各 8 个，loot_item_push recipient 为 bot GUID），玩家 0/8。
- **复现**：25+ 次击杀，loot_item_push 显示 60497 recipient 全是 bot GUID（504403158265498453/...394/...5852/...6140），玩家 GUID 504403158265498574 无。
- **定位**：正常机制下任务物品为**个人 loot，仅限任务持有者拾取**。bot 无任务 26860 却拾取到 Bear Rump，违反任务物品拾取限制 → **服务端 loot 分配缺陷**（队伍 loot_method=3 master loot、looter 为玩家，但 bot 仍分走任务物品）。
- **影响**：带 bot 做「收集掉落物品」类任务时玩家无法计数。
- **绕过尝试**：`party nc -loot` 禁用 bot 拾取 + `loot-method freeforall` 后玩家亲自击杀 ~50 只仍 0 掉；反而 bot 拾取启用（master loot）时掉给 bot。说明任务掉落物的生成/分配与 bot 拾取策略耦合，玩家侧拿不到。
- **可用绕过**：改做**击杀类任务**（quest_credit 直接计数，26932 Buzz Off 已验证完成）；或暂时解散 bot 单人做掉落任务（`.npcbot logout *` 实测未生效，需确认正确解散命令）。
- **状态**：✅ 确认为服务端 BUG（任务物品拾取限制失效）。等服务端修复。

## 客户端

### C1. `quest-go` 对地下矿洞标记取不到洞底高度
- **现象**：`quest-go QUEST idx` 对洞穴内标记报 `no navigable surface at the quest marker`。
- **定位**：`quests.py` 的 `go()` 用 `nav.height(map, x, y, z=world.pos[2])` 取地面；洞穴标记的 x,y 上方是洞顶地表，`height` 返回地表而非洞底，导致目的地不可达。
- **复现**：贾斯珀洛德矿洞探索任务 76、法戈第矿洞蜡烛任务 60 的洞内标记。
- **绕过**：用 `nav.height(..., all_levels=True)` 取洞底 z，再 `goto-path x,y,洞底z` 可正常进入并触发探索/拾取。
- **建议**：`quest-go` 对标记高度取多层最近可行走面，而非仅地表。

### C2. `quest_complete` 事件语义为「动作」而非「服务端确认」
- **现象**：`WorldClient.quest_complete()`（cli.py:3573）在**发送** `CMSG_QUESTGIVER_COMPLETE_QUEST` 时即 emit `quest_complete`，服务端结果在 `quest_offer`（如 `requirements_missing`）/journal。
- **影响**：下游 AI 若以 `quest_complete` 判定任务完成会误判（请求被拒时该事件仍发出）。符合「动作/观察/结果」三分离原则，但事件名易误解。
- **建议**：属「标准化结构化事件」优先级下可审视点；改名涉及已声明契约，需谨慎。

### C3. `nearby` 非法 `kind=` 值被静默忽略
- **现象**：`nearby 80 kind=gameobject` 不报错，返回的全部是 `kind=unit`。正确值应为 `kind=go`（见 world_view.py 用法 `kind=unit|player|go|area-trigger`）。
- **影响**：误用 `gameobject` 时静默返回单位，难以察觉。
- **建议**：非法 kind 值报 usage 错误，或在帮助中明确合法值。

### C4. 飞行（taxi）途中 `world.pos` 不更新
- **现象**：`taxi-take` 后飞行期间 `location`/`player_state` 的 position 停留在起飞点，仅 `zone_name` 随飞越区域变化；落地后位置才刷新。
- **影响**：飞行中无法用 position 判断进度或做导航决策。
- **建议**：客户端跟踪 taxi 移动样条更新 position（或在事件中标注「飞行中，位置滞后」）。

## 待排查（观察项）

### O1. 长路线 `goto-path` 期间会话疑似停滞
- **现象**：live5 会话中 `goto-path`（2367 码去 Duskwood）命令长时间未返回，桥接 stdin 阻塞，后续命令不处理；重启会话后恢复。
- **已排除**：离线 `nav.query_path` 持久 --serve 多查询（含 Duskwood）均秒回，路径计算本身正常；live7 的短段 `goto-path` 实际能完成，只是途中战斗拖慢超过投喂超时（player_state 稀疏致误判「挂起」）。
- **疑点**：live5 停滞可能是战斗死亡恢复与 walk_to 交互、或桥接管道背压所致，尚未确证为客户端缺陷。
- **建议**：复现并区分「真停滞」与「战斗拖慢」；为 nav.py `request()` 的 `readline()` 加超时保护（当前无超时，navpath 真挂起会阻塞整个会话）。