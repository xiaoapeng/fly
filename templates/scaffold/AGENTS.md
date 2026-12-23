# FLY 应用开发

@PROJECT_CONTEXT@。先看 [README](README.md) 确认入口、构建命令和预期输出。按 `fly.lock` 选择 SDK，在应用根目录运行命令。

## 按任务查阅

- 编写或评审 C 源码、头文件和示例时，遵循 [C 编码规范](docs/c-style.md)。用户另有风格要求时按其约定。
@TASK_GUIDES@

## 修改工程

- 业务逻辑放在 `app/`，硬件适配从 `board/board.cmake` 追到板级实现。
- 增删源码和组件时，在 `app/CMakeLists.txt` 对已有目标使用 `target_sources` 和 `target_link_libraries`。目标私有选项用 `PRIVATE`，公共编译参数和目标组合由根 CMake 管理。
- 应用配置项放在 `app/Kconfig`，写明依赖、单位和范围。用 `menuconfig` 调整，需共享的值用 `saveconfig` 保存并核对 `defconfig` 差异。
- 从源码或配置修改行为，保留 SDK 和第三方依赖。自有脚本说明输入、输出和文件副作用，失败返回非零退出码。

## 验证

修复前复现问题，修改后用相同条件验证。核对新增源码实际参与编译和链接，可选功能还要验证关闭后的构建。按 README 运行受影响的功能，记录实际输出和未验证项。
