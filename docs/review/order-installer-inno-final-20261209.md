# 安装器定案：Inno Setup 向导式（对齐 Concat 那种安装体验）· 2026-12-09

> 起草：lead（审核）｜执行：WorkBuddy（当前在跑任务，本令排队，不打断）
> 基线：`main @ 590f7f2`，v3.8.4｜证据：本机已实机验证工具链并成功编译出 71 MB 安装包

## 一、先看我在本机实测到的事实

| 步骤 | 结果 |
|---|---|
| 安装 Inno Setup | `winget install JRSoftware.InnoSetup` 成功，落在 **`%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`**（per-user，不在 Program Files） |
| 中文语言文件 | 官方 Inno 6.7.3 **不带** `ChineseSimplified.isl`；从 `jrsoftware/issrc` 的 `Files/Languages/ChineseSimplified.isl` 取到（**21,516 字节**） |
| 编译验证 | 用 `ISCC /DAppVersion=3.8.4` 编译成功（**82.7 秒**）→ `YanlinMatrix-Setup-3.8.4.exe` **71 MB** |
| 结论 | **向导式安装器这条路完全走得通**，而且正好就是 Concat 那种页面（许可→模式→路径→完成） |

> 注意：`packaging/build_release.py` 目前只找 `Program Files` 两处，找不到上面的 per-user 路径 → 必须补一条候选路径。
> IExpress 自解压没有向导页（只有解压进度），**满足不了你截图里那种"选路径/选模式/同意协议/运行程序"的体验**，降为备选（无工具链环境用）。

## 二、要对 `packaging/installer.iss` 做的 5 处改动（对齐截图）

```ini
[Setup]
; 1) 出现「仅为我安装 / 为所有用户安装」选择页（截图 2）
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

; 2) 始终显示「选择目标位置 + 浏览」（截图 3）；per-user 时 {autopf} 自动映射到
;    C:\Users\<你>\AppData\Local\Programs\YanlinMatrix（与 Concat 一致）
DefaultDirName={autopf}\YanlinMatrix
DisableDirPage=no

; 3) 中文语言指向随包文件（不再依赖安装目录里的 Languages）
[Languages]
Name: "chinese"; MessagesFile: "Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
```

```ini
; 4) 许可协议页（截图 1）：必须存在 legal\eula.txt，否则整页被跳过
LicenseFile=..\legal\eula.txt
```

```ini
; 5) 完成页「运行 LIN AIGC 自动化客户端」勾选（截图 4）——现有 [Run] 已具备，仅确认文案
[Run]
Filename: "{app}\{#ExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
```

配套新增文件：
- `packaging/Languages/ChineseSimplified.isl`（21,516 字节，来自官方 issrc，随包提交）；
- `legal/eula.txt`（许可协议正文；没有就写「最终用户许可协议」正式文本，**不要**放占位符/假协议）。

## 三、构建脚本要改的两处

```python
# packaging/build_release.py
candidates = [
    Path(r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'),
    Path(r'C:\Program Files\Inno Setup 6\ISCC.exe'),
    Path(os.path.expandvars(r'%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe')),  # ← 新增
]
```
```python
# 语言文件随包：编译前确认 packaging\Languages\ChineseSimplified.isl 存在，缺失即报错退出
```

## 四、验收（10 项，逐项截图；这是"我自己核验"的口径）

1. 双击 Setup → 语言选择/中文向导，左上角是项目图标；
2. **许可协议页**：可滚动、中文、「我同意/我不同意」单选，未同意时「下一步」不可点；
3. **安装模式页**：「仅为我安装（推荐）/ 为所有用户安装」两项都在；
4. **目标位置页**：路径默认 `C:\Users\<用户>\AppData\Local\Programs\YanlinMatrix`，有「浏览」，底部显示所需磁盘空间；
5. 安装中显示进度；完成页有「运行 LIN AIGC 自动化客户端」勾选；
6. 装完开始菜单有项、控制面板「应用」显示 3.8.4 / Yanlin、可卸载；
7. 覆盖安装 3.8.3 → 3.8.4：`%APPDATA%\Yanlin\config.json` 修改时间不变；
8. 中文/空格用户名路径（`C:\Users\测试 用户`）安装并启动成功；
9. 卸载：程序目录/快捷方式/注册表清空，`%APPDATA%\Yanlin` 保留；
10. 静默安装 `/VERYSILENT /NORESTART` 成功（企业部署）。

## 五、打包门禁（在上一份门禁基础上替换第 5 条）

```bat
:: 5 安装器（Inno）
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" /DAppVersion=3.8.4 packaging\installer.iss
packaging\dist\YanlinMatrix-Setup-3.8.4.exe 存在且 > 50MB（本机实测 71MB）
:: 5b 语言文件随包
Test-Path packaging\Languages\ChineseSimplified.isl    :: True
:: 5c 许可页可达
Test-Path legal\eula.txt                                :: True
```

## 六、红线

1. `legal/eula.txt` 必须是真实协议文本，不许放"占位"或空文件（那等于骗用户）；
2. 不改 `AppId`（`{{5E8A2C41-...}}` 保持不变，否则不能覆盖升级）；
3. 安装目录只放程序，用户数据只落 `%APPDATA%\Yanlin`（便携模式另行显式开启）；
4. 未签名必须如实写在 release notes；
5. IExpress 方案保留为"无 Inno 环境"备选，不作为主发布形态。
