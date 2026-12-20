# nanosig 集成

固定上游提交 `b42e495a16aba0d5ac33c4db85861925ef8e627e`，包含 nanosig PR #66 的模块注册和默认 loop 接口。FLY 根据调度模型选择 FreeRTOS 或裸机后端。
启用组件后，SDK 注册 `nanosig::modules` 并传递核心库依赖。应用只在 `app/CMakeLists.txt` 登记自己的源码。板级链接脚本把注册表收集到可加载的只读区域。

此前 PR #65 的 MPSC 抢占修复也包含在这个提交中，无需临时补丁。

RTOS 在短预留阶段使用 port 抢占保护，payload 复制在保护区外；不新增 Kconfig
选项，也不扩展 ISR 支持。FreeRTOS demo 在 MCXN947 上完成旧版活锁对照，修复版
128 轮、2571 项检查通过，验证后恢复正常 demo。

上游测试与实机证据：
https://github.com/xiaoapeng/nanosig/pull/65
