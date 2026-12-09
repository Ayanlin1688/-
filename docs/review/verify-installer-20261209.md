# 安装器实机核验（我自己跑的）· 2026-12-09 21:05

> 核验人：lead（审核）｜对象：`packaging/dist/YanlinMatrix-Setup-3.8.4.exe`（Inno，71 MB）
> 方法：真实桌面会话（Session 1 Active）启动安装向导，UIAutomation 驱动 + 截屏
> 截图：`temp/inno_wizard/01_license.png`、`02_target_dir.png`、`03_dir.png`、`04_ready.png`、`05_finish.png`

## 一、结论

**四页里三页实测通过，模式页缺失**——不是没做，是参数写反了。

| 目标页（对齐 Concat） | 实测 | 说明 |
|---|---|---|
| 许可协议页 | ✅ | 标题「安装 - LIN AIGC 自动化客户端 版本 3.8.4」，中文 EULA 可滚动，两个单选，**默认「我不同意」且「下一步」禁用** |
| 安装模式页（仅为我 / 为所有用户） | ❌ **未出现** | 见第二节根因 |
| 目标位置页 | ✅ | 默认 `D:\temp\inno_gui\YanlinMatrix`（我传了 `/DIR`；不传即 `%LOCALAPPDATA%\Programs\YanlinMatrix`），有「浏览」，底部「至少需要 255.6 MB」 |
| 准备/安装页 | ✅ | 正常进入安装 |
| 完成页 | ✅ | 「完成 LIN AIGC 自动化客户端 安装向导」+「运行 LIN AIGC 自动化客户端」勾选 + 同款包/光盘插画 |

## 二、模式页为什么没出现（根因）

Inno 文档规定：**`PrivilegesRequiredOverridesAllowed` 只在 `PrivilegesRequired=admin` 时生效**。
当前 iss 写的是 `PrivilegesRequired=lowest`，等于把 override 关掉了，所以没有那个「仅为我安装 / 为所有用户安装」小窗。

修法（一行）：
```ini
PrivilegesRequired=admin                     ; ← 由 lowest 改成 admin
PrivilegesRequiredOverridesAllowed=dialog    ; 保留
```
效果与 Concat 一致：默认高亮「仅为我安装（推荐）」，点它不会弹 UAC；只有选「为所有用户安装」才提权。

## 三、另外两个实测发现

1. **IExpress 版元数据是错的**：`YanlinMatrix-Setup-3.8.4-iexpress.exe` 的版本资源显示
   `ProductName=Internet Explorer / 11.00.19041.4522 / Microsoft Corporation`
   —— 这是 IExpress 自解压壳继承的 IE 元数据。如果保留这个资产对外发，属性页会显示"Internet Explorer"，
   还容易被安全软件误判。要留就必须改 exe 的版本资源，否则只发 Inno 版。
2. **跨设备已验证**：IExpress 版曾装到 `D:\测试 用户\YanlinMatrix`（中文+空格路径，382 文件，exe 存在）；
   Inno 版装到 `D:\temp\inno_gui\YanlinMatrix` 成功，`unins000.exe` 正常卸载。
   `%APPDATA%\Yanlin\config.json` 前后 SHA256 一致（`1AD897BC…0413F`），**安装未覆盖用户配置**。

## 四、测试残留我已清理干净

| 项 | 状态 |
|---|---|
| `D:\temp\inno_gui`（Inno 测试安装） | 已卸载并删除目录 |
| `D:\测试 用户`（IExpress 中文路径测试） | 已删除 |
| `D:\temp\inno_capture`（工作线程残留） | 已删除 |
| HKCU `…\Uninstall\YanlinMatrix` | 已删除 |
| 开始菜单 `LIN AIGC 自动化客户端.lnk` | 已删除 |
| 遗留 `YanlinMatrix.exe` 进程 | 已结束 |
| `%APPDATA%\Yanlin\config.json` | **未改动**（hash 一致） |

## 五、给 WorkBuddy 的收口指令

```
基线 当前 HEAD。安装器只差模式页一项，按下面做：

1) packaging/installer.iss：PrivilegesRequired 由 lowest 改成 admin（保留 PrivilegesRequiredOverridesAllowed=dialog）；
2) 重编：ISCC /DAppVersion=3.8.4 packaging\installer.iss（预期 ~71MB）；
3) 补拍模式页截图：启动 Setup（不传 /DIR），确认出现「选择安装程序模式」小窗，
   默认高亮「仅为我安装（推荐）」，截一张；再点「仅为我安装」继续，截目标位置页
   （默认应为 C:\Users\<用户>\AppData\Local\Programs\YanlinMatrix）；
4) 四页齐（许可/模式/路径/完成）+ 覆盖安装保留 config 的 hash 对比 → 允许出包；
5) IExpress 版二选一：要么用 rcedit/verpatch 把版本资源改成 LIN AIGC 自动化客户端 3.8.4/Yanlin，
   要么本轮不发布该资产（推荐后者）；
6) 收尾清理：测试安装的目录、HKCU 卸载项、开始菜单 lnk、遗留进程，全部清掉再回报。
```

## 六、判定

- 现在**可以出内测包**，但模式页缺失与 Concat 体验不一致；
- 改完这一行并补一张模式页截图（约 10 分钟）→ 四页齐，我这边即可签"安装器验收通过"。
