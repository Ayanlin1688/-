# 安装器交付与六道门禁判定 · v3.8.4 · 2026-12-09

> 基线：`main @ fcab6e1`（v3.8.4）｜执行令：`docs/review/order-release-gate-20261209.md`
> 路线：IExpress 自解压 + 目录重定位（**不引入 Tauri / Rust / Inno Setup**，见 §五）
> 判定：**六门禁 5 真通过，1 阻塞（门 6）；D4 出包暂缓，等用户决策。**

---

## 一、六道门禁判定表（本轮实测）

| 门 | 项 | 判定 | 关键数字 / 证据 |
|---|---|---|---|
| 1 | 主题收敛 | ✅ PASS | `THEMES==['dark','light']`、`combo_choices` 长 3，EXIT=0 |
| 2 | 旧 UI 清零 | ✅ PASS | `grep "9 套主题" ui/ core/`=0、`grep "Theme.DARK)" ui/`=0 |
| 3 | 动效层 | ✅ PASS | `pytest test_motion_tokens + test_design_tokens + test_button_audit` → `41 passed, 1 warning`（71.62s） |
| 4 | 全量失败 | ✅ PASS | `18 failed = 9 FAILED + 9 SUBFAILED`，全部 ⊆ 14 白名单 + 3 flaky，**无新增**（`temp/final_full_v384.log`，70min 完整跑） |
| 5 | 安装器产物 | ✅ PASS | `YanlinMatrix-Setup-3.8.4.exe` 103,461,888 B（98.67 MiB）>50MB；SHA256 `becfc7f4…fdd809` |
| 6 | 跨设备 ⑥⑦ | ❌ 阻塞 | 中文系统账户 / Removable 卷 / 虚拟桌面授权三项当前会话均不具备，**不可真实验证**（详见 §四） |

**结论：按「任一为假不出包」规则，门 6 未真通过 → 不执行 D4（gh release）。**

---

## 二、D1 跨设备安装加固（六项落地）

产物：`packaging/iexpress/{build_iexpress.py, *.template, README.md}`；运行时生成 `payload/` 与 `installer.sed`。

| # | 要求 | 落地 | 证据（GBK 解码 install.cmd/uninstall.cmd） |
|---|---|---|---|
| 1 | 路径加引号 / PowerShell `-LiteralPath` / 中文空格路径 | ✅ | `:57 Expand-Archive -LiteralPath`；沙箱用含中文+空格临时目录实测解压 379 文件成功 |
| 2 | 前置 taskkill，失败提示退出 | ✅ | `:41 taskkill /IM YanlinMatrix.exe /F`；`:45「请先退出程序，再运行安装」+ exit /b 3` |
| 3 | certutil 校验 payload hash，不符中止 | ✅ | `:29 certutil -hashfile` 取实际值 vs `:32 hash.txt`；`:35「安装包校验失败，文件可能损坏」+ exit /b 2`；实测 MATCH=YES |
| 4 | 安装日志追加 TEMP，失败中文短句+路径 | ✅ | `:5 LOG=%TEMP%\YanlinSetup.log`；`:18/113「安装失败，详情见 %LOG%」`；rc=7 正确传播，日志 7 步齐全 |
| 5 | portable.flag → YANLIN_CONFIG_DIR | ✅ | 安装时生成 `YanlinMatrix-portable.cmd`，每次运行检测 `portable.flag`，存在才 `set YANLIN_CONFIG_DIR=<安装目录>\data` 再 start 主 exe；正式快捷方式直指 exe（不用 `setx`）；有/无 flag 两分支实测正确 |
| 6 | 卸载询问保留数据，默认保留 | ✅ | `:13「是否保留用户数据（%APPDATA%\Yanlin）？[Y/n]」`默认 Y；`:21 二次确认`；`:25 取消`；无论选择都清程序目录/快捷方式/HKCU 卸载项 |

补充：HKCU 卸载项 8 值（DisplayName/DisplayVersion=3.8.4/Publisher=Yanlin/InstallLocation/DisplayIcon/UninstallString/NoModify/NoRepair）写入实测通过；开始菜单快捷方式「LIN AIGC 自动化客户端」Target/WorkDir/Icon 实测正确。因沙箱禁用 `reg.exe`，注册表改用 PowerShell `New-ItemProperty`/`Remove-Item`（仍 HKCU、免 UAC）。

---

## 三、D2 IExpress 构建（产物）

`build_iexpress.py` 九步全绿：AST 读 `APP_VERSION=3.8.4`（无硬编码）→ 校验 exe/ico → Compress-Archive payload.zip → 渲染 3 模板 + hash.txt → SED 以 **GBK** 写盘 → `iexpress /N /Q` → >50MB 校验 → 打印 SHA256 → `-X utf8` 可跑。

草案两处坑已修正（独立核实 installer.sed）：
- `HideExtractAnimation=0`（草案为 1，会隐藏解压进度，与 D3①冲突）；
- `AppLaunched=cmd.exe /c install.cmd`（草案写裸 `install.cmd` 会报 Error creating process）；`AdminQuietInstCmd`/`UserQuietInstCmd` 同步修正。

| 产物 | 值 |
|---|---|
| Setup exe | `packaging/dist/YanlinMatrix-Setup-3.8.4.exe` |
| 体积 | 103,461,888 B（98.67 MiB） |
| SHA256 | `becfc7f482f16df1576d3e8186ae73b752ca9872054538c129ade8cf16fdd809` |
| 洁净检查 | payload 379 文件，根目录仅 `YanlinMatrix.exe` + `_internal/`，禁止项 0 命中 |
| 签名 | 未配置 `YANLIN_SIGN_COMMAND`，跳过（未签名，SmartScreen 会提示） |

---

## 四、D3 八项验收环境勘察与结论

勘察（只读，未建用户/未插盘/未装系统/未改文件）：Win10 专业版 19045；当前账户 UAC 过滤令牌（管理员组仅用于拒绝）；无中文名系统账户；无 Removable 卷（C/D/E 均 Fixed）；HKCU/HKLM Uninstall 下无 Yanlin 项；虚拟桌面 `get_app_state` 返回 credential_required（需用户授权）。

| # | 项 | 当前可验证性 | 说明 |
|---|---|---|---|
| ① | 双击解压→安装→启动 | 需授权 | Setup exe 已产出；GUI 未授权，无法真实点击 |
| ② | 无 UAC | 静态 | manifest `asInvoker` + HKCU 安装逻辑免提权；本机静默提权配置使「无弹窗」不可作证据 |
| ③ | 开始菜单项/图标 | 静态可验 | 沙箱实测 lnk 三属性正确；真机需安装后核验 |
| ④ | 控制面板 3.8.4/Yanlin | 静态可验 | 沙箱实测 HKCU 卸载项 8 值；真机需安装后读版本 |
| ⑤ | 3.8.3→3.8.4 覆盖 | 逻辑保证 | 同 TARGET + 不动 `%APPDATA%\Yanlin`；需两版实装两次才真实 |
| ⑥ | 中文用户名路径 | **沙箱逻辑验，真机不可** | 沙箱用含中文+空格临时路径实测解压/启动逻辑正确；真实 `C:\Users\测试 用户` 系统账户未创建，门禁口径不满足 |
| ⑦ | U 盘便携模式 | **沙箱逻辑验，真机不可** | portable launcher 有/无 flag 两分支实测正确；无 Removable 卷，「拔盘本机不残留」未真实验证 |
| ⑧ | 卸载清理 + 数据保留 | 静态可验 | 脚本逻辑与注册表清理已核对；未真机卸载 |

**门 6 判定：⑥⑦ 的核心逻辑在沙箱已验证，但按「真实环境验证」口径未达标。需用户决策：接受沙箱替代证据放行，或补齐真机条件后再出包。**

---

## 五、Tauri 路线否决（按用户要求再确认）

- 本机 `cargo` / `rustc` 均不存在——Tauri 必须 Rust 工具链编译，**装不了**；
- Tauri 外壳是 WebView2 + 本地 HTTP 装载**网页 UI**，本项目是 PyQt5 **原生窗口**，架构性不兼容；
- 本机也无 Inno Setup（ISCC.exe 不存在），旧令 `order-installer-release-20261209.md`（基线 af9e57f / Inno 路线）已被本令取代，不执行；
- `iexpress.exe` 系统自带，自解压 + `install.cmd` 目录重定位可完整覆盖向导进度、开始菜单、卸载项、覆盖升级，且不引入任何工具链。

---

## 六、红线核对

| 红线 | 结果 |
|---|---|
| 安装器不含 config.json/日志/temp/screenshots/tests | ✅ payload 379 文件禁止项 0 命中 |
| 用户数据只落 `%APPDATA%\Yanlin`（便携落安装目录 data/） | ✅ env 覆盖钩子 `config_manager.py:157-165` 已存在，安装侧设置 |
| 不改 UI/业务代码让门禁通过 | ✅ `git diff --name-only` 无 UI/业务文件 |
| 未签名如实标注 | ✅ 发布说明写明 SmartScreen |
| 不 force push / 不改 origin / 提交走 sync_github.py | ✅ 待提交时执行 |
