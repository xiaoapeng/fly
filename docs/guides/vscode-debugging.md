# 在 VS Code 构建和调试

先准备应用所需的工具链。打开生成的应用根目录，VS Code 从应用目录执行 FLY 的命令和任务。 [构建环境](application-workflow.md#准备环境)

## 安装扩展

- 调试嵌入式固件使用 Cortex-Debug。 [Cortex-Debug](https://marketplace.visualstudio.com/items?itemName=marus25.cortex-debug)
- 在编辑器中直接配置和构建 CMake 工程时使用 CMake Tools。 [CMake Tools](https://github.com/microsoft/vscode-cmake-tools)
- 用 clangd 根据当前构建的编译参数提供代码补全和跳转。 [clangd](https://github.com/clangd/vscode-clangd)

也可在终端用 `code` 安装这些扩展。

```sh
code --install-extension marus25.cortex-debug
code --install-extension ms-vscode.cmake-tools
code --install-extension llvm-vs-code-extensions.vscode-clangd
```

## 构建和打包

1. 在命令面板运行 **Tasks: Run Task**。刚克隆的应用可先运行 **FLY: Setup** 安装锁定的 SDK。
2. 运行 **FLY: Configure** 配置本机工具链，并生成 VS Code 设置和编译数据库。也可以在应用根目录执行 `./build.sh vscode Debug`，Windows 使用 `build.bat vscode Debug`。首次构建也会更新 `.vscode/settings.json` 和本机的 `.vscode/cmake-kits.json`。
3. 运行 **FLY: Build** 构建。对嵌入式工程，再运行 **FLY: Make image** 打包，通过工具包提供的 **FLY: Flash-run** 任务加载并启动固件。 [配置固件分区](application-workflow.md#配置固件分区) · [烧录或仿真](application-workflow.md#烧录或仿真)

也可以在命令面板执行 **CMake: Select a Kit**，选择 **FLY** 后执行 **CMake: Configure**。CMake Tools 和应用脚本都从应用根目录配置，并使用 `build/cmake/`。使用 **CMake: Build** 编译，可选择 `default_make_img` 目标打包。

换目录或克隆应用后，运行 **FLY: Configure** 重新生成本机调试绑定。FLY 会清理缺少绑定且仍与生成模板完全匹配的旧调试任务，保留用户修改过的条目。

如果已有带注释的 VS Code 配置，FLY 会保留原文件并在 `.vscode/` 下生成 `fly-*.json`，供手动合并。

## 调试

安装 Cortex-Debug、交叉 GDB 和所选工具包的调试依赖。**FLY: Configure** 检查各调试配置并更新 `.vscode/launch.json`。在「运行和调试」中选择生成的项。

普通 J-Link 附加使用当前构建的 ELF。要调试已发布的固件，先用 `vscode --artifact` 绑定第 3 版归档，再选对应的配置。旧格式须先[重新打包](sdk-setup-upgrade.md#更新固件包声明)。J-Link 的 `flash-and-attach` 会烧录该归档的 BIN，然后用同一归档的 ELF 附加。Renode 归档配置使用同一包的 BIN 和 ELF，从初始执行位置启动仿真，VS Code 接入后可继续运行。

```sh
./build.sh vscode --artifact /path/to/manifest.json
```

也可在应用根目录直接发起 Renode 归档调试。 [命令参考](../reference/cli.md)

```sh
./build.sh debug --via renode --artifact /path/to/manifest.json
```

可用启动日志确认运行的固件和模板。 [检查启动日志](application-workflow.md#检查启动日志)

## clangd 代码补全

打开应用根目录，运行一次 `./build.sh vscode Debug` 或构建应用。生成的工作区设置让 clangd 读取 `build/cmake/compile_commands.json`，并通过 `--query-driver` 向交叉编译器查询系统头文件路径。切换工具链或 SDK 后重新运行该命令。若 clangd 已先于配置启动，可执行 **clangd: Restart language server**。
