# WoWCli BUG 列表

只记录**真正确认、可复现、违反预期机制**的 BUG。符合游戏机制的玩法、设计取舍、待验证观察不在此列。
练级实测（2026-12-14 起，wow.gameivy.com）发现。与 [FEATURES.md](FEATURES.md)「等待服务端修复」清单分开维护。

## C1. `quest-go` 无法导航到地下矿洞内的任务标记（客户端）
- **现象**：`quest-go QUEST idx` 对洞穴内标记报 `no navigable surface at the quest marker`，无法完成洞穴任务的目标导航。
- **复现**：贾斯珀洛德矿洞探索任务 76、法戈第矿洞蜡烛任务 60 的洞内标记，多次复现。
- **定位**：`quests.py` 的 `go()` 用 `nav.height(map, x, y, z=world.pos[2])` 取地面高度；洞穴标记 x,y 正上方是洞顶地表，`height` 返回地表而非洞底，目的地不可达。`nav.height(..., all_levels=True)` 能取到洞底。
- **预期**：任务标记导航应能到达洞内目标（取多层最近可行走面）。
- **绕过**：`goto-path x,y,洞底z`（洞底 z 由 all_levels 取得）可正常进入并触发探索/拾取。
- **状态**：✅ 已确认。

## C3. `nearby` 非法 `kind=` 值被静默忽略，返回全部单位（客户端）
- **现象**：`nearby 80 kind=gameobject` 不报错，返回的全部是 `kind=unit`（合法值应为 `go`）。
- **复现**：kind=gameobject 返回 20 个 unit；kind=go 正确返回游戏对象（Bundle of Wood 176793）。
- **定位**：`world_view.py` nearby 合法 kind 为 `unit|player|go|area-trigger`；非法值未校验，过滤未生效返回默认全集。
- **预期**：非法 kind 应报 usage 错误或返回空，而非静默返回单位（误导调用者）。
- **状态**：✅ 已确认（轻微，输入校验）。