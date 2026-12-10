# Win11 真机冒烟清单（v3.8.9）· 2026-12-10

> 用途：在一台真实 Windows 11 电脑上，用 30–40 分钟完成 5 项冒烟，产出可核验的证据包。
> 前置：从 GitHub Release 下载 `YanlinMatrix-Setup-3.8.9.exe`（75,041,385 B）。

## 0. 先记环境 + 校验文件（2 分钟）

在 Win11 上开 PowerShell 执行：

```powershell
# 系统与硬件
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber
Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion
(Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -Name AppliedDPI -ErrorAction SilentlyContinue).AppliedDPI

# 校验安装包（期望 7acfe009b1e07ef639923831fec9a68409bf1af5b6bd185da1bfe495be6bfd58）
# 用法一：文件就在当前目录
certutil -hashfile .\YanlinMatrix-Setup-3.8.9.exe SHA256
# 用法二（推荐，免去路径与连字符问题）：自动找到文件并算哈希
$f = Get-ChildItem -Path $HOME -Recurse -Filter 'YanlinMatrix-Setup-3.8.9.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
$f.FullName
(Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower()
```

把输出第一段（系统版本 + 显卡 + 当前 DPI）与哈希贴进结果表。

## 1. 安装（5 分钟）

1. 双击 Setup → 出现「选择安装程序模式」小窗，**选「仅为我安装」**（不弹 UAC）；
2. 许可协议页：先点「我不同意」，确认「下一步」是灰的；再点同意；
3. 目标路径页：默认 `C:\Users\<你>\AppData\Local\Programs\YanlinMatrix`，不修改，直接下一步；
4. 完成页：**取消勾选「运行」**，点完成（先验安装结果）；
5. 打开开始菜单，确认有「LIN AIGC 自动化客户端」；控制面板「应用」里确认版本 3.8.9、发布者 Yanlin。

截图：`01_mode.png`、`02_license.png`、`03_path.png`、`04_finish.png`、`05_startmenu.png`、`06_apps.png`

## 2. 启动与字体（5 分钟）

1. 从开始菜单启动，等主窗口出现；
2. 「关于」对话框确认版本 **v3.8.9**（截图 `07_about.png`）；
3. 逐个点左侧 8 项：工作台 / 图片生成 / 视频制作 / 爆款复刻 / 图片视频反推 / 电商图制作 / 任务历史 / 设置；
4. 重点看这四处**是否还有方块/彩色块**：上传区的上箭头、模型标题前的图标、作品预览标题图标、标题栏左上菜单图标 —— 应全是**细线矢量图标**；
5. 设置 → 外观与语言：两个开关文字应为中文「开 / 关」，不出现 On/Off。

截图：`08_pages_contact_sheet.png`（8 页拼一张即可）、`09_icons_zoom.png`（四处图标放大）

## 3. 四档缩放（10 分钟）

在 Windows「设置 → 系统 → 显示 → 缩放」依次切 **100% / 125% / 150% / 175%**，每次改完**关闭并重启应用**，检查：

- 侧栏文字、页头标题、卡片标题**不重叠、不被裁**；
- 按钮文字不换行挤成两行；
- 表格列头与内容对齐，不出现「…」截断名称以外的情况（模型名允许省略但要有 tooltip）。

每档截图：`10_scale100.png`、`11_scale125.png`、`12_scale150.png`、`13_scale175.png`

## 4. 断点（5 分钟）

把窗口宽度拖到 **1199 → 1200 → 1400 → 1401** 四个值（看窗口右下角或截图量像素即可），每次停留 2 秒：

- <1200 侧栏折叠（64px）、≥1200 展开（240px）；
- 同一宽度**来回进出 3 次**，侧栏状态必须一致（不能一次折叠一次展开）；
- 窗口最小能拖到 800×560，且不出现控件重叠。

截图：`14_w1199.png`、`15_w1200.png`、`16_w1400.png`、`17_w1401.png`

## 5. 安装/卸载与升级（8 分钟）

1. 覆盖升级：先装 3.8.8（如手上有），再装 3.8.9，确认 `%APPDATA%\Yanlin\config.json` 修改时间不变；
2. 卸载：控制面板 → 卸载 → 确认程序目录清空、开始菜单项消失；
3. 确认 `%APPDATA%\Yanlin` **仍然存在**（用户数据保留）；
4. 重新装回 3.8.9（留作日常使用可跳过）。

截图：`18_upgrade_config.png`（对比修改时间）、`19_after_uninstall.png`

## 6. 玻璃与动效（3 分钟，Win11 特有）

设置 → 外观与语言：
- 「高斯模糊玻璃」开 → 窗口背景出现系统模糊；关 → 变实底，**两者切换后界面不闪白、不残影**；
- 「减弱动效」开 → 切页/侧栏折叠变成瞬时，无动画。

截图：`20_glass_on.png`、`21_glass_off.png`

## 7. 回报格式（贴回给审阅方）

```text
环境：Windows 11 <版本> Build <xxxxx>｜显卡 <型号>｜默认缩放 <x>%
哈希：<certutil 输出，应与 7acfe009… 一致>

| 项 | 结果 | 证据 |
|---|---|---|
| 安装四页 + 开始菜单 + 应用列表 | PASS/FAIL | 01–06.png |
| 8 页打开无方块、图标矢量化 | PASS/FAIL | 08、09.png |
| 四档缩放不重叠不裁字 | PASS/FAIL | 10–13.png |
| 断点 1199/1200/1400/1401 一致 | PASS/FAIL | 14–17.png |
| 覆盖升级保留配置 / 卸载清理 | PASS/FAIL | 18、19.png |
| 玻璃开关与减弱动效 | PASS/FAIL | 20、21.png |

异常：<逐条写：页面 + 操作 + 现象 + 截图号>
```

## 8. 常见坑

- **Win11 上 `%LOCALAPPDATA%\Programs` 路径带中文用户名**是正常场景，若启动失败请记下完整路径；
- 若 SmartScreen 拦截：右键 exe → 属性 → 勾「解除锁定」→ 确定，再运行（未签名，属预期）；
- 缩放改成 175% 后某些控件若错位，**记录到具体页面与控件名**，不要只说"有问题"；
- 玻璃效果在远程桌面/虚拟 GPU 下可能不生效，**真机才有意义**——这也是为什么要 Win11 真机而不是 VM。
