# v4.1.4 响应式布局与设置页事件修复

> 版本 `4.1.4`（`core/version.py::APP_VERSION`）｜上一版 `v4.1.3`（2026-12-18）｜发布日期 2026-12-18
> Release 标题建议：`v4.1.4 修复任务历史裁切与设置页焦点异常`

## 一、更新内容

### 修复

- 修复任务历史页在 1366、1449、1600 和 1720 像素窗口下的顶部工具条与页脚横向溢出，确保主要按钮完整显示且无需横向滚动。
- 修复设置页背景和下拉菜单交互触发的 `dropMenu` 属性异常，保留组合框鼠标与键盘焦点来源行为。
- 修复复刻页响应式布局测试映射非祖先控件导致的 Qt 原生访问冲突，继续检查新按钮、筛选和刷新控件的布局关系。

## 二、产物与校验

| 文件 | 字节数 | SHA256 |
|---|---:|---|
| `YanlinMatrix-Setup-4.1.4.exe` | 75,113,940 | `fcd6300d847e2426d23cf538335274f0615d484ddd597939dbfb91274edd3304` |
| `YanlinMatrix-v4.1.4-win64-portable.zip` | 104,094,015 | `d0ebf18c2fb768d6cd5929d9c805c112de03042341e03a328ce7d25c234239e6` |
| `YanlinMatrix-Setup-4.1.4-iexpress.exe` | 103,687,168 | `bd7b53180d073c8afd4780536d3b99cc4fbe6231be8c81f1247a47a35abb255f` |
| `update-manifest.json` | 461 | `7c246442bfaedd7d8a5e083cc585a2fd92fba243fad73e1a4af1949269162d2b` |

## 三、系统要求与已知限制

- Windows 10 1909 / 22H2 或 Windows 11（x64）；显示缩放 100% / 125% / 150% / 175% 已适配。
- 需自备各家模型服务的 API Key；本软件不含任何账号或额度。
- **未签名**：SmartScreen 会提示「未知发布者」。
- video-v3 的「受限内容」失败属中转站运行时风控，应用侧仅做提示词编译与提交。

## 四、验收摘要

- 响应式布局矩阵（含带真实记录的 1366/1449/1600/1720 四宽度）：11 passed、2121 subtests；设置焦点回归 22 passed/23 subtests；设置/发布相关 35 passed。主控合并运行响应式+设置焦点+发布回归 51 passed/2182 subtests；其中旧 `test_v3811_settings.py` 与其它 Qt 套件混跑时受测试顺序串扰 2 项，单独运行 10 passed/23 subtests。
- 主控复跑 replica/历史/i18n/导航/UI 冒烟组：162 passed、232 subtests。
- 主控复跑 `ui_probe_gate --scales 1 --pages all` 总判定 PASS（light/dark 各 24 组，几何 0、对比度 0）；Codex 已跑四档缩放 × 8 页 × 浅/深主题全矩阵 PASS。
- 修复后实测：全局任务历史页 1720 窗口 viewport=1400、`body_content`=1400、`horizontalScrollBar().maximum()=0`，`clean_cache_button` 与 `footer_right` 完整落在视口内；设置页点击探针 `bind_popup(page): OK`、`eventFilter(page, press) scheduled errors: []`。
- 四个产物字节数与 SHA256 为 4.1.4 最终打包实测值（主控打包后逐项复算）；manifest 的 `download_url` 指向 `v4.1.4` 便携包。
