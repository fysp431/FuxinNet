# 福信校网通 · FJPIT 校园网自动认证助手

> 断网自动重连，告别手动点「登录」。一个常驻托盘的小工具，专为 **福建信息职业技术学院平潭校区（FJPIT）** 校园网 ePortal 认证打造。

<p>  
  <img alt="version" src="https://img.shields.io/badge/version-v2.1.0--alpha2-2f6fed">  
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d4">  
  <img alt="python" src="https://img.shields.io/badge/python-3.11-3776ab">  
  <img alt="ui" src="https://img.shields.io/badge/UI-pywebview%20%2B%20WebView2-18a058">  
</p>

<p align="center">
  <a href="docs/screenshot.png"><img src="docs/screenshot.png" alt="界面截图" width="520"></a>
</p>

---

[这是什么](#这是什么) · [功能特性](#功能特性) · [下载与安装](#下载与安装) · [快速上手](#快速上手) · [使用说明](#使用说明) · [开机自启](#开机自启) · [工作原理](#工作原理) · [常见问题](#常见问题) · [技术栈](#技术栈) · [目录结构](#目录结构) · [本地开发](#本地开发) · [打包](#打包) · [运行期文件](#运行期文件) · [免责声明](#免责声明) · [许可证](#许可证) · [作者](#作者)

---

## 这是什么

连上校园 WiFi 后，认证过期往往不会有任何提示——浏览器打不开、游戏掉线，得手动打开网关页面重新登录。  
这个小工具会在后台按设定的频率探测网络，一旦发现「连着 WiFi 但没认证」，就自动完成 ePortal 网页认证，  
网络恢复后继续静默守护。

界面用 **Python + pywebview** 重写（原生 WebView2 渲染），托盘常驻、免安装；Release 同时提供约 21 MB 的单文件版和约 46 MB 的免解压目录版（两者区别见[开机自启](#开机自启)）。

## 功能特性

**自动认证**

- 三源并发探测（gstatic `generate_204` / msftconnecttest / captive.apple，Apple 页按 200+Success 校验），显式直连绕过系统代理，避免被劫持页误判在线
- 自动跟随门户跳转链获取 `index.jsp?…` 认证参数，并按网关要求做 **RSA PKCS#1 v1.5** 密码加密

**守护与诊断**

- 检测到断网自动认证，失败自动重试或停止（策略见[使用说明](#使用说明)）
- 状态变化与每次检测都记运行数据；认证失败时额外落盘脱敏诊断文件（`fuxin_dump_*.txt`，最多保留最近 10 份），便于对照网关行为

**开机自启**

- 支持用户级（登录后静默驻留托盘）和系统级（开机未登录也自动完成认证）两种作用域
- 系统级使用 Windows 任务计划程序 + 无界面模式（`--headless`），首次安装需一次管理员授权，之后开关只改配置软开关，不再弹 UAC
- 作用域与开关的联动规则、单文件版/目录版的区别见[开机自启](#开机自启)

**界面**

- 卡片式状态面板：状态徽标、在线/离线、上次检测、失败次数一屏可见
- 运行中锁定账号、密码与频率；保存按钮两态、密码显隐
- 学号/密码输入即时过滤中文、空格与不可见字符
- 配置文件损坏时页面顶部提示；保存失败给出可读原因并回滚本次修改；未保存的编辑不会被后台轮询覆盖
- 在运行途中保存与自启开关按钮保持禁用，避免重复提交；轮询失败静默处理，启动连接失败自动重试

**安全**

- 学号密码用 `AES-GCM` 本地加密，配置以唯一临时文件 + 原子替换方式保存，不联网上传
- 日志与诊断自动脱敏（密码/token/ticket/secret、MAC、IP 等）；主日志不记录完整认证参数 URL
- 单实例运行：重复双击只会唤醒已有窗口

## 下载与安装

1. 到 [Releases](https://github.com/fysp431/FuxinNet/releases/latest) 下载任一版本（或自行编译，见[打包](#打包)）：
   - **单文件版**：`FuxinNet_v2.1.0-alpha2.exe`，单个文件，下载即用；
   - **免解压目录版**：`FuxinNet_v2.1.0-alpha2\` 整个文件夹（`exe` + `_internal\`），必须整个文件夹一起保存/移动，不能只拿走 exe。
2. **建议放到独立文件夹**，不要直接在压缩包里双击运行；两种版本功能一致，选哪版见[开机自启](#开机自启)
3. 双击启动。首次运行可能出现「Windows 已保护你的电脑」→ 点「更多信息」→「仍要运行」  
   （程序没有购买代码签名证书，属正常现象）
4. 需要 **WebView2 运行时**：Win11 与较新的 Win10 自带 Edge 即可；若提示无法初始化界面内核，  
   安装 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 后重试

> 运行期会生成哪些文件、存放在哪里，见[运行期文件](#运行期文件)。

## 快速上手

1. 填「学号」→ 点右侧 **保存**
2. 填「密码」→ 点 **保存**（保存后输入框提示「已保存，留空则不修改」）
3. 点顶部绿色 **启 动**

运行后按钮变红「停 止」，账号信息锁定。要改设置先点停止；若此时正在认证，界面会显示「正在停止」，后台收尾完成后自动恢复可编辑状态。

**断网验证**：连上校园网但处于「需要登录」状态 → 点启动 → 日志应依次出现  
`检测到断网（第N次检测），开始认证` → `已获取认证跳转URL: host=… 参数键=[…] 长度=…` → `[认证] 认证成功，网络已恢复 用时=…ms`。

## 使用说明

| 项    | 说明                                    |
| ---- | ------------------------------------- |
| 检测频率 | 单位 **秒/次**，最小 **10**（默认 600）、必须整数、**不设上限**；停止状态下修改，下次启动生效；旧配置低于 10 时按 10 读取 |
| 自动运行 | 启动时若上次退出前监控在运行且已保存账号密码，自动开始检测；手动点「停止」后下次启动保持停止 |
| 等待网络 | 开机/启动时门户不可达会先等待，最长 **180 秒**（每 5 秒重试），不计入失败次数 |
| 认证失败 | 间隔 **30 秒**重试，连续 **3 次**自动停止；不可恢复错误立即停止，错误分类见[常见问题](#常见问题) |
| 开机自启 | 下拉框选择作用域（用户级 / 系统级），开关控制当前作用域是否开启；开启状态下切换作用域会联动（用户级→系统级：开启系统级并保留用户级；系统级→用户级：只关闭系统级、保留用户级）；关闭状态下切换只记住选择。首次开启系统级需一次管理员授权，之后开关不再弹 UAC；换过 exe 路径需重新打开一次开关。详见[开机自启](#开机自启) |
| 关闭窗口 | 隐藏到托盘，后台继续运行                          |
| 真正退出 | 托盘右键 →「退出」（会先停止检测并写日志）                |
| 关机/注销 | 记录「系统关机或注销，非用户操作」后放行，不阻塞关机；被强杀下次启动补记异常关闭 |
| 查看版本 | 右键 exe →「属性」→「详细信息」看「文件版本 / 产品版本」（`version_info.py` 会把预发布后缀归一化为纯数字版本）；界面底部页脚、托盘悬停提示、启动日志显示 `v2.1.0-alpha2` |
| 日志   | 位置与轮转见[运行期文件](#运行期文件)；界面可「导出日志」      |

## 开机自启

界面只有**一个作用域下拉框**（用户级 / 系统级）和**一个开关**：下拉框选择作用域，开关控制该作用域是否开启。

### 用户级自启

- 在注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 写入值 `福信校网通`，数据为 `"<当前 exe 路径>" --min`
- 登录 Windows 后由系统拉起程序；`--min` 表示直接驻留托盘、不弹主窗口
- 普通情况下不需要管理员权限；若写入 Run 键被安全软件（如联想电脑管家的启动项保护）拦截，会退回用提权 helper 完成同一次写入，并按目标用户 SID 写入请求者的 `HKEY_USERS\<SID>\Software\Microsoft\Windows\CurrentVersion\Run` 后读回校验
- 判断是否开启时，会解析 Run 值里的 exe 路径并与当前 exe 做全等比较（不是子串匹配），换目录/换文件名后需要重新打开一次开关

### 系统级自启

- 通过 Windows 任务计划程序注册任务 `FuxinNetBootAuth`：开机触发（延迟 15 秒）、`SYSTEM` 身份、最高权限，运行 `<当前 exe> --headless`
- 任务 XML 显式覆盖了电池供电不启动、切电池停止、72 小时运行上限、多实例并行等默认限制，并配置失败自动重启；同时写入安全描述符让非管理员也能查询任务状态
- 安装/删除任务需要管理员权限（UAC）：程序用 `ShellExecuteW("runas")` 拉起自身 helper 执行并回传结果；取消授权或 60 秒未收到结果会提示重试
- **软开关**：任务安装完成后，日常开关只改配置文件 `fuxin_config.dat` 里的 `boot_enabled`（0/1），不删除/重建任务，所以之后开关不再触发 UAC；关闭时任务保留，下次开机不再执行认证
- **无界面模式（`--headless`）**：由 `headless.py` 以 `SYSTEM` 身份运行，不加载 WebView / 托盘 / WinForms 等桌面依赖；登录界面阶段即可完成认证，日志写到 `C:\ProgramData\FuxinNet\fuxin_headless_log.txt`（不可写时回退到程序目录）
- **登录交接**：每 20 秒通过 `WTSGetActiveConsoleSessionId` + `WTSQuerySessionInformationW` 检查控制台会话是否已有用户登录。有人登录时暂停无界面认证，改由用户级自启拉起的托盘程序接管；用户注销后再恢复；会话查询失败时按“有用户”失败安全处理
- **配置热加载**：主循环每一轮重新读取配置文件，学号/密码/检测频率的修改以及软开关状态无需重启机器即可生效；单次读取失败会保留旧配置并记录错误，不会误判软开关关闭而退出；软开关关闭后循环会停止监控并退出，注销后也不会继续认证
- **登录前认证的前提**：WiFi 配置需为「所有用户」级（`netsh wlan show profiles` 可查看），否则 SYSTEM 会话可能连不上该 WiFi；可执行：

  ```bat
  netsh wlan add profile filename="FJPIT.xml" user=all
  ```

- **验证与彻底卸载**：`schtasks /query /tn FuxinNetBootAuth /xml` 查看任务，`schtasks /run /tn FuxinNetBootAuth` 手动触发后查看 headless 日志；界面关闭开关只停用不删任务，彻底移除用管理员执行 `schtasks /delete /tn FuxinNetBootAuth /f`，并按需关闭用户级开关

### 作用域与开关联动规则

- 开关**关闭**时切换作用域：只记住下拉框选择，不做任何实际变更
- 开关**开启**时切换作用域：
  - 用户级 → 系统级：保留用户级并开启系统级（系统级以用户级为前置，登录后由托盘接管）
  - 系统级 → 用户级：只关闭系统级（软开关置 0），用户级保持开启，开关保持开启
- 打开系统级时会先补齐用户级 Run 键；关闭开关会把系统级软开关和用户级 Run 键一起关闭
- 作用域、软开关或自启注册失败时会逐项回滚，避免内存、磁盘与注册表状态不一致
- 启动时 `normalize_state()` 会清除旧版本可能残留的不一致状态；全新安装默认关闭，老配置缺少 `boot_enabled` 行时按历史语义视为开启

### 为什么 Release 有单文件版和目录版两版

两版源码和功能完全一致，只是 PyInstaller 打包方式不同：

| | 单文件版（`fuxin.spec`） | 目录版 / 免解压版（`fuxin_portable.spec`） |
| --- | --- | --- |
| 形态 | 单个 exe（约 21 MB） | 文件夹：exe（约 5 MB）+ `_internal\`（整体约 46 MB） |
| 启动方式 | 每次启动先把 Python 运行时解压到 `%LOCALAPPDATA%\FuxinNet\tmp\_MEI*`，退出后清理 | 直接加载 `_internal\` 中的文件，无需解压 |
| 优点 | 只需拷贝一个文件，方便分享/临时使用 | 启动更快、开机更稳，不产生重复解压 |
| 注意 | 每次启动多一次解压，系统级开机任务下每次开机也要先解压；不能只保留 exe | **exe 必须与 `_internal\` 保持同级**；只带走 exe 会报 `Failed to load Python DLL ...\python311.dll` |

因此 Release 同时提供两种版本：只需要一个文件、随手运行选单文件版；需要长期使用，尤其是开启系统级开机自启（开机未登录认证），建议用目录版，并把整个文件夹放到固定路径。同一台机器上只保留一份正在使用的程序目录即可（计划任务和 Run 键都只指向一个 exe 路径）。

## 工作原理

```
等待门户可达（超时照常继续，参数见「使用说明」）
    ↓
探测在线？ ──是──> 安静等待下一轮
    │
    否
    ↓
跟随跳转链（≤6 跳）拿到 index.jsp?wlanuserip=…&mac=…    ← 参数原样回传，不解码再编码
    ↓
GET  /eportal/InterFace.do?method=pageInfo&indexParams=…  ← 取 passwordEncrypt / 公钥
    ↓
RSA PKCS#1 v1.5 填充 + 裸模幂 → 十进制字符串                ← 网关要求时才加密
    ↓
POST /eportal/InterFace.do?method=login
     userId / password / service="" / passwordEncrypt / queryString
    ↓
解析 {"result":"success"} 或 {"result":"fail","message":"…"}（兼容 msg、非 JSON 文本与 \uXXXX 解码）
    ↓
立即复检，未通则每 5 秒重试，最多 60 秒；成功即恢复守护
```

补充：`pageInfo` 请求失败时直接报错，不提交登录；跳转链按标准 URL 规则解析相对路径、协议相对地址与 https 继承；落到 `redirectortosuccess` 且无参数时视为会话残留，用空参数强制刷新认证会话；  
认证失败的分类处理见[常见问题](#常见问题)。

## 常见问题

<details>

<summary><b>双击没反应 / 白屏</b></summary>

多半被杀毒软件拦截，或 SmartScreen 提示没点「仍要运行」。  
白屏通常是 WebView2 未能渲染页面：把 exe 放到不含特殊字符的普通目录（`D:\某个新文件夹`）再试，  
并把 `fuxin_log.txt` 一并反馈。

</details>

<details>

<summary><b>开机自启没生效 / 开机后没有自动检测</b></summary>

① 确认开关是绿色、作用域与预期一致；换过 exe 位置的话把开关关一次再开一次。  
② **用户级**：任务管理器 →「启动」看「福信校网通」是否被禁用；托盘自动开始检测还要求上次退出前监控在运行且已保存账号密码。  
③ **系统级**：首次开启需管理员授权；用 `schtasks /query /tn FuxinNetBootAuth /xml` 确认任务存在且路径指向当前 exe，再看 `C:\ProgramData\FuxinNet\fuxin_headless_log.txt` 是否有启动记录；未登录前认证要求已保存账号密码，且 WiFi 配置为「所有用户」级。  
④ 若使用目录版，确认 exe 与 `_internal\` 在同一文件夹内。

</details>

<details>

<summary><b>认证一直失败怎么排查</b></summary>

看日志最后几行：

| 日志                      | 含义              | 处理             |
| ----------------------- | --------------- | -------------- |
| `用户不存在` / `密码不匹配`       | 凭据错误，程序已自动停止    | 核对学号密码         |
| `密码加密失败` / `未返回公钥`        | 网关公钥异常，不可恢复，已自动停止 | 稍后重试；持续出现请反馈日志 |
| `无法连接认证服务器`             | 不在校园网 / 未连 WiFi | 检查网络           |
| `获取认证页面信息失败：…`          | 获取 `pageInfo` 失败，未提交登录请求 | 检查校园网连通性后重试     |
| `认证已提交，但等待 60 秒后网络仍未连通` | 网关收下了但没放行       | 重试一次，或手动开浏览器对比 |
| `认证服务器可达但未获取到认证参数`      | 可能网络已经恢复        | 通常可忽略          |

</details>

## 技术栈

| 层  | 选型                                         |
| -- | ------------------------------------------ |
| UI | HTML + CSS + 原生 JS（WebView2 渲染）            |
| 壳  | pywebview 6 + WinForms                     |
| 后端 | Python 3.11（`http.client` 直连，无第三方 HTTP 依赖） |
| 加密 | cryptography（AES-GCM）                      |
| 托盘 | pystray + Pillow                           |
| 打包 | PyInstaller（单文件 / 免解压目录版；`version_info.py` 自动写入版本资源） |
| 关闭判定 | WinForms `FormClosing` + `CloseReason`（区分系统关机 / 点 X / 主动退出） |
| 开机自启 | 用户级写 `HKCU\...\Run`（提权 helper 按目标用户 SID 写 `HKEY_USERS\<SID>`）；系统级用任务计划程序（BootTrigger + SYSTEM + `--headless`）+ 配置软开关 |

## 目录结构

```
.
├─ run.py                 # 入口（写 .NET app.config → headless/boottask 分流 → 起界面）
├─ fuxin.spec             # 单文件打包
├─ fuxin_portable.spec    # 免解压目录版打包
├─ requirements.txt       # 运行期依赖
├─ requirements-dev.txt   # 构建 / 测试期依赖
├─ pyproject.toml         # ruff / pytest 配置
├─ .github/workflows/
│  └─ ci.yml              # push / PR 自动跑 ruff + pytest
├─ version_info.py        # 生成 exe 的 Windows 版本资源（属性面板可看版本）
├─ assets/                # 图标
├─ docs/                  # 截图
├─ ui/                    # 前端：index.html / style.css / app.js
├─ src/fuxin/
│  ├─ main.py             # DPI、单实例、托盘、UI 线程投递、关闭策略、窗口
│  ├─ paths.py            # 路径与常量（数据目录探测 / 回退 / 迁移移动语义）
│  ├─ logger.py           # 日志：文件 + 内存 + 脱敏 + 导出（原子增量游标）
│  ├─ config.py           # 配置：AES-GCM 读写、原子保存、reload()、自启软开关
│  ├─ diagnostics.py      # 认证失败诊断落盘（脱敏、限 256 KB、最多保留 10 份）
│  ├─ net.py              # 直连 HTTP、并发探测、跳转链、TLS 策略
│  ├─ auth.py             # pageInfo / RSA / login / 完整认证
│  ├─ worker.py           # 监控线程与重试状态机
│  ├─ tray.py             # 系统托盘
│  ├─ autostart.py        # 开机自启：用户级 Run 键 / 系统级委托 boot_task
│  ├─ boot_task.py        # 系统级开机任务：任务 XML、提权安装/删除、目标用户 SID、状态查询
│  ├─ headless.py         # 无界面模式：SYSTEM 开机认证、会话检测、配置热加载
│  └─ api.py              # 前端桥（轮询 + 保存 + 启停 + 日志 + 自启状态机）
└─ tests/                 # pytest 用例（认证 / 网络 / 日志 / 配置 / 诊断 / 线程 / API / 路径 / 开机自启）
```

## 本地开发

> **必须用 Python 3.11**：pythonnet 3.2+ 只提供 netstandard2.1 程序集，.NET Framework 4.8 加载不了；  
> 只有 3.11 + pythonnet 3.0.5 才能走系统自带 .NET Framework，打包后的 exe 也才能「开箱即用」。  
> 3.12 / 3.13 下的兼容性**没有验证过**，不要用它们打包或跑测试。

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python run.py
```

运行测试与静态检查（不需要校园网；认证流程用本地 mock ePortal）：

```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

`tests/` 覆盖脱敏（含 camelCase/header 键）、URL 解析与跳转链、RSA（含奇数长度指数）、完整认证流程、
配置原子保存与读取失败保留、诊断保留策略、线程生命周期与停止竞态、api 保存/校验/日志游标、
数据目录回退与迁移、开机自启任务 XML / 自启状态机 / 提权 SID 传递、无界面模式；
CI（`.github/workflows/ci.yml`）在 Python 3.11 上跑同样的两条命令。

## 打包

```bat
python -m PyInstaller --noconfirm --clean fuxin.spec
```

产物：`dist\FuxinNet_v2.1.0-alpha2.exe`（单文件，约 21 MB）。

目录版（免解压，功能一致；exe 与 `_internal\` 一起分发）：

```bat
python -m PyInstaller --noconfirm --clean fuxin_portable.spec
```

产物：`dist\FuxinNet_v2.1.0-alpha2\`（整体约 46 MB）。

产物名来自 `src/fuxin/paths.py` 的 `APP_VERSION`；exe 的 Windows 版本资源由
`version_info.py` 根据同一常量生成（会把预发布后缀归一化为纯数字，例如
`v2.1.0-alpha2` 的「文件版本 / 产品版本」显示为 `2.1.0`）。发版时 exe 名称与版本资源只随
`APP_VERSION` 变化，无需改 spec；但前端版本号与缓存参数仍需同步更新 `ui/index.html`
（`style.css?v=`、`app.js?v=` 与页脚 `#ver`）和 `ui/app.js` 的回退版本字符串。
两种打包方式的区别见[开机自启](#开机自启)。

已经在 spec/代码里处理掉的四个坑（改配置时别删）：

| 现象                                                   | 原因                                 | 处理                                                        |
| ---------------------------------------------------- | ---------------------------------- | --------------------------------------------------------- |
| `Could not create temporary directory!`              | `runtime_tmpdir` 用了相对路径 `.`，解析的是进程当前工作目录；开机自启时 CWD 为 `C:\Windows`，普通用户不可写 | spec 里改为 `runtime_tmpdir=r"%LOCALAPPDATA%\FuxinNet\tmp"`，固定为用户可写绝对路径，与 CWD 无关 |
| `Failed to resolve Python.Runtime.Loader.Initialize` | .NET Framework 把路径判为「远程程序集」        | `run.py` 导入前原子写 `<exe>.config`（已有文件内容不完整时重写），打开 `loadFromRemoteSources`；写入失败输出 stderr 警告 |
| 窗口白屏                                                 | 中文路径 / `file://` 在 WebView2 偶发加载失败 | UI 改由本地回环服务加载（`http_server=True`），`storage_path` 固定数据目录   |
| 关机被阻塞 / 日志误记为后台运行                                   | pywebview closing 在关机时返回 False 会否决关机 | 改用 WinForms FormClosing + CloseReason 单一决策，关机分支不隐藏窗口 |

## 运行期文件

默认都在程序（exe）同目录。若该目录不可写（如 `C:\Program Files`、只读介质），
程序启动时会自动回退到 `%LOCALAPPDATA%\FuxinNet\`，并把旧位置的
`fuxin_config.dat` 迁移过去（复制成功后删除旧文件，避免两处保留过期副本；迁移失败保留回退标记，下次启动重试）。程序目录恢复可写时会依据回退标记把配置迁回；选定的目录会写进日志开头，方便排障。

| 文件                       | 说明                              |
| ------------------------ | ------------------------------- |
| `fuxin_config.dat`       | 学号/密码（AES-GCM 密文）+ 检测频率 + 自启作用域 + `boot_enabled`（系统级自启软开关）+ `auto_run`（上次退出时监控是否在运行）；保存使用唯一临时文件 + 原子替换 |
| `fuxin_running.marker`   | 运行标记，用于识别上次是否异常关闭；正常退出时自动删除 |
| `fuxin_log.txt`          | 运行日志（UTF-8 / CRLF / `[时间] 内容`），超 2 MB 自动轮转为 `.1`~`.3`；内存保留最近 1000 条供界面读取 |
| `fuxin_dump_*.txt`       | 认证失败诊断现场（pageInfo / login 原始响应 + 跳转链，已脱敏，单份 ≤ 256 KB，仅保留最近 10 份；仅在失败时生成） |
| `fuxin_headless_log.txt` | 无界面模式日志，位于 `C:\ProgramData\FuxinNet\fuxin_headless_log.txt`（目录不可写时回退到程序目录），用于排查系统级开机认证 |
| `fuxin_log_export_*.txt` | 「导出日志」的副本，包含 `.1`~`.3` 轮转历史与完整日期时间戳 |
| `webview_data\`          | WebView2 缓存，可删                  |
| `<exe>.config`           | 首次运行由 `run.py` 自动生成，为 .NET 打开 `loadFromRemoteSources`；删除或内容不完整时下次启动会重写 |

单文件版启动时还会把运行库解压到 `%LOCALAPPDATA%\FuxinNet\tmp\_MEI*`，退出后自动清理，一般无需手动处理。

## 免责声明

- 本项目为个人学习与自用工具，与学校、网络中心无任何从属关系
- 仅在你**本人已获得授权**的账号与网络环境下使用；请遵守学校网络使用规定
- 凭据只保存在本机（加密），不会上传；但因使用本工具产生的任何后果由使用者自行承担

## 许可证

MIT

## 作者

**fysp431** · 邮箱 <2872058826@qq.com>

如果这个小工具帮到了你，点个 ⭐ 就好。
