# Standard Astro 2.0 前端依赖安全记录

日期：2026-09-10。范围：本次本地 2.0 交付的前端依赖，不代表整个应用、后端或公网部署的完整安全认证。

本说明提炼自本次保存的 npm 审计记录，并核对了更新后的锁文件及实际 `node_modules` 文件。没有把“未证实可利用”当成“漏洞已经修复”。

## 已完成的兼容更新

最初审计报告 7 条受影响包记录：2 条 critical、3 条 high、2 条 moderate。这些记录包含依赖传播，不等于 7 个独立漏洞。

本次在预演后进行了 13 项补丁版本更新，未使用 `--force`、依赖覆盖、降级或主版本升级。之后通过 `npm ci` 同步实际安装文件，避免只更新锁文件却仍运行旧包。直接依赖范围没有改变。

实际安装已包括 PostCSS 8.5.28、nanoid 3.3.18、Vitest 及其配套包 3.2.7。兼容更新消除了报告中的 3 条 high 记录；更新后仍有 **4 条包记录，对应两条尚未解决的安全公告链**：

| 实际依赖链 | 剩余问题 | 后续处理边界 |
| --- | --- | --- |
| `react-plotly.js 2.6.0 → plotly.js 3.4.0 → maplibre-gl 4.7.1` | 不受信任的地图样式或来源 attribution 中，相邻 HTML 属性可能绕过清理。npm 将 MapLibre 与受影响的 Plotly 各计为 critical 记录。 | 本次审计识别的修复版本是 MapLibre 6.4.1，需要主版本兼容验证，不能把简单更新 Plotly 当成已修复。见 [GHSA-jrc7-96c5-q579](https://github.com/advisories/GHSA-jrc7-96c5-q579)。 |
| `vitest 3.2.7 → @vitest/mocker 3.2.7` | redirect mock 的服务端处理路径可能读取服务目录之外的文件，两个包各有 moderate 记录。 | 本次审计识别的维护修复分支为 4.1.11，需要单独验证测试框架主版本迁移。见 [GHSA-82fw-gwwq-j7x9](https://github.com/advisories/GHSA-82fw-gwwq-j7x9)。 |

## 当前配置下的判断

本项目 Vite 只绑定 `127.0.0.1`，配置只注册 React 插件；测试使用 jsdom，没有配置公开的 `mockerPlugin` 或 `interceptorPlugin`。因此，本次没有证实公告中的未授权 mock 服务端入口在当前配置下可达；受影响依赖本身仍然存在。

本次也没有证实应用存在将不受信任的地图 attribution HTML 交给 MapLibre 的可利用输入路径。该路径的可利用性仍未确认，不能据此宣称图表依赖已安全。引入外部地图来源或扩大服务暴露范围前，应先解决相应公告并验证兼容性。

这两项剩余更新需分别验证图表行为及测试框架兼容性。当前记录不支持“零漏洞”或“已经完成公网安全验收”的说法。项目整体构建与验收结论另见 [V2_BUILD_RECORD.md](../V2_BUILD_RECORD.md)。
