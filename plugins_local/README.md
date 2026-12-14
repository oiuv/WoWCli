# WoWCli 个人插件

把自己写的 Python 插件放在这里。登录时用 `--plugin` 指定要启用的模块。默认启动不会加载这个目录里的插件。

Git 只跟踪本说明、[忽略规则](.gitignore) 和 [角色信息示例](examples/character_preview.py)。把示例复制到自己的文件里再改，个人插件和配置就不会随项目提交。

## 运行示例

按[连接说明](../README.md#pointing-it-at-a-server)配置服务器、账号和角色。在 WoWCli 项目根目录执行以下命令。

```powershell
python -m wowcli --cmd play --interactive --plugin plugins_local.examples.character_preview
```

登录后，在 WoWCli 会话中输入以下两条命令。

```text
plugins
plugin character-preview level
```

第一条列出已启用的插件和可用命令。第二条只读角色信息，`plugin_result` 里的 `result` 类似下面这样。

```json
{"character": "Neryth", "level": 90}
```

## 写自己的插件

从项目根目录复制一份示例。请选一个未使用的文件名。

```powershell
Copy-Item -LiteralPath plugins_local/examples/character_preview.py -Destination plugins_local/my_preview.py
python -m wowcli --cmd play --interactive --plugin plugins_local.my_preview
```

文件名决定启动参数里的模块路径，`create_plugin()` 返回的名字决定会话命令。刚复制的版本仍用 `plugin character-preview level`。要同时启用原版和副本，先把副本中的 `character-preview` 改成独立的名字，例如 `my-preview`，并同步修改 `USAGE`。

开发时可以从 [示例源码](examples/character_preview.py) 中的三个位置入手。

1. `PLUGIN_API_VERSION = 1` 声明插件接口版本。
2. `create_plugin()` 用 `PluginCommand` 注册子命令、帮助文本和处理函数。
3. 处理函数接收 `context` 和 `args`。用 `context.run("state")` 调用内置命令，从 `player_state` 事件取值，返回可转成 JSON 的字典。

试着在返回值里加上 `"map": state["map"]`。重启会话后再次运行命令，就能看到当前地图编号。

插件会在客户端进程内执行，请只加载可信代码。事件订阅和更多示例见[插件开发指南](../docs/client/plugins.md)。
