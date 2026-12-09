# 执行令：v3.8.5 冷启动优化 + 启动护栏 · 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy｜基线：`main @ 1dedb7e`，v3.8.4 已发布
> 目标：**冷启动 4.2s → ≤2.0s**，并加护栏防回退。Win11 冒烟本机无硬件条件，单列（见第四节）。

## 一、现状（我实测，作为验收基线）

| 阶段 | 当前 | 目标 |
|---|---|---|
| 导入 `ui.main_window` | 783 ms | ≤ 800 ms（不动） |
| 读配置 | 4 ms | 不动 |
| **构造 MainWindow（8 页全量）** | **2,596 ms** | **≤ 1,000 ms** |
| show + 首帧布局 | 756 ms | ≤ 700 ms |
| **冷启动合计** | **4,215 ms** | **≤ 2,000 ms** |

根因：`ui/main_window.py:1387-1394` 构造时把 8 个页面全部同步建出来：

```python
self.workspace_page = WorkspacePage(self.config_manager)
self.image_generation_page = ImageGenerationPage(self.config_manager)
self.video_creation_page = VideoCreationPage(self.config_manager)
self.replica_page = ReplicaPage(self.config_manager)
self.media_reverse_page = MediaReversePage(self.config_manager)
self.ecommerce_page = EcommercePage(self.config_manager)
self.history_page = HistoryPage(self.workspace_page.append_log, self.config_manager)
self.settings_page = SettingsPage(self.config_manager, self.workspace_page.append_log)
```

## 二、改造方案（懒加载，不许改页面内部实现）

### 2.1 首屏保留、其余按需
- `workspace_page` 保持**立即构建**（首屏）；
- 其余 7 页改工厂：`self._page_factories = {'image_generation': lambda: ImageGenerationPage(...), ...}`；
- 首次 `switchTo(key)` 时构建、插入同一索引，之后复用。

### 2.2 属性访问必须兼容（测试与页面间互引用大量使用 `window.xxx_page`）
```python
@property
def history_page(self):
    return self._ensure_page('history')
```
- 所有原有 `w.history_page` / `w.settings_page` 写法**继续可用**；
- 构建完成后把实例缓存到 `self._pages[key]`，`__getattr__` 兜底；
- 严禁把属性直接暴露为 `None`（会静默破坏测试）。

### 2.3 过渡与索引
- `QStackedWidget` 的索引顺序必须与导航项一一对应：用占位 `QWidget` 占位、构建后 `removeWidget` + `insertWidget(index, real)`，
  或改 `switchTo` 直接按 key 找索引；**不允许出现索引错位导致切错页**；
- 切页动效（180ms）与 `_apply_responsive_window` 的重排逻辑在懒构建后要重跑一次（构建完成 → `flush_layout` → 再播动画）。

### 2.4 次要优化（可选，做完上面再看）
- `model_catalog` 首次读取、`i18n` 词条预载放 `QThread`/`QTimer.singleShot(0, ...)`；
- 但**不得让界面出现"空白/闪烁"**：首帧必须先有骨架再填数据。

## 三、护栏测试（新增）

```python
# tests/test_startup_perf.py
def test_main_window_construction_budget(...):
    """offscreen 基准：MainWindow 构造 ≤ 1.2s，且首屏之外不构建页面。"""
    # 断言 1：构造耗时不超预算（CI 机抖动给 1.2s 上限，本地目标 1.0s）
    # 断言 2：构造完成后 self._pages 里只有 workspace
    # 断言 3：访问 history_page 后 self._pages 里有 history，且再次访问不重复构建（只调一次工厂）
```

要求：
- 预算写进 `tests/` 常量并加注释说明来源（本次实测基线 2,596ms → 目标 1,000ms）；
- 测试必须能在无网络、offscreen 下跑；
- 不许用 `pytest.skip` 绕过。

## 四、Win11 冒烟：本机没有硬件条件（如实登记）

实测本机环境：`Windows 10 专业版 10.0.19045`；`Get-VM` 不可用（Hyper-V 模块缺失）；
无 VirtualBox / VMware / QEMU；磁盘上无 Win11 ISO/VHDX。

因此 Win11 五项冒烟（安装 → 启动 → 四档缩放 → 断点 1199/1200/1400/1401 → 玻璃开关）
**在本机做不了**。三种处置，你选一个（默认第 1 种）：
1. **保持现状**：release notes 已写「Win11 待补」，不宣称已验证；
2. 你提供一台 Win11 机器/远程桌面，我或 WorkBuddy 远程跑五项；
3. 装 VirtualBox + Win11 评估版 ISO（下载 5–6 GB + 安装 1–2 小时），可跑但要占资源与时间。

## 五、验收（v3.8.5 出包门槛）

```bat
:: 1 启动耗时（同一探针复测）
python -X utf8 temp\probe_startup.py      :: 冷启动 ≤ 2.0s，构造 ≤ 1.0s
:: 2 首屏可用
:: 首帧截图：工作台正常显示，无空白/闪烁
:: 3 每页首次切换
:: 首次切到各页额外耗时 ≤ 300ms；二次切换回落到 ≤ 150ms
:: 4 全量测试
python -X utf8 -m pytest tests -q          :: 失败 ⊆ 14 条白名单 + 3 条已记录 flaky
:: 5 护栏测试
python -X utf8 -m pytest tests/test_startup_perf.py -q   :: 全绿
:: 6 八个页面 + 设置三态截图
```

达标 → 版本 3.8.5 → 重编 Inno 安装器（四页不变）→ 便携 zip → `gh release create v3.8.5` 双资产 + 新 SHA256 + release notes（沿用未签名/Win11 声明）。

## 六、红线

1. 只改 `ui/main_window.py` 的页面构建方式与新增测试，**不改任何页面内部实现**；
2. 属性访问兼容：`window.<page>_page` 必须照旧可用，不许返回 None；
3. 不许用"减少页面内容/删控件"的方式压启动时间；
4. 懒加载后不得出现切页错位、空白页、重复构建；
5. 不 force push、不改 origin，提交走 `sync_github.py`。
