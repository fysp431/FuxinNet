"""开机自启。

两种作用域（界面下拉可选）：

1. 用户级（已实现，默认）—— 当前用户登录后启动，写
       HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
   无需管理员权限，不弹 UAC。值内容形如：
       "D:\\path\\福信校网通.exe" --min
   带 --min 表示开机后直接驻留托盘，不弹主窗口。

2. 系统级（计划任务，BootTrigger + SYSTEM）—— 由 boot_task 安装任务
   FuxinNetBootAuth：开机后即使没有人登录，也以 SYSTEM 身份运行 --headless
   完成校园网认证；需要管理员权限（UAC 提权）。
   系统级以用户级为前置：由 api 层负责先补齐用户级 Run 键，登录后的托盘由
   用户级自启单独负责。任务只在首次启用/路径失效时安装；日常开关由
   config.boot_enabled 软开关控制，不再删除/重建任务，因此不触发 UAC。
   headless 启动会读取该标志。本文件把调用面固定成 `scope="system"`，
   具体实现委托给 boot_task。
"""

from __future__ import annotations

import os
import sys

SCOPE_USER = "user"
SCOPE_SYSTEM = "system"
SCOPES = (SCOPE_USER, SCOPE_SYSTEM)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def normalize_scope(scope: str | None) -> str:
    value = (scope or SCOPE_USER).strip().lower()
    return value if value in SCOPES else SCOPE_USER


def is_supported(scope: str) -> bool:
    """两种作用域都依赖打包环境：源码运行没有有意义的 exe 路径可写入。"""
    return bool(_exe_path())


def _exe_path() -> str:
    """当前可执行文件路径（打包后即 exe 本身）。"""
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    # 源码运行时用 pythonw.exe 没有意义，返回空串交给上层拒绝
    return ""


def _value_data() -> str | None:
    exe = _exe_path()
    if not exe:
        return None
    from . import paths

    return f'"{exe}" {paths.MINIMIZED_FLAG}'


def _value_name() -> str:
    from . import paths

    return paths.RUN_VALUE_NAME


# ---------------------------------------------------------------- 用户级实现
def _value_points_to_current_exe(value: str) -> bool:
    """判断 Run 键值是否正好指向当前 exe（解析引号/空格，不做子串匹配）。"""
    exe = _exe_path()
    if not exe:
        return False
    text = value.strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        target = text[1:end] if end > 0 else text
    else:
        target = text.split(" ")[0]
    return os.path.normcase(os.path.abspath(target)) == os.path.normcase(exe)


def _is_enabled_user() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            try:
                value, _ = winreg.QueryValueEx(key, _value_name())
            except FileNotFoundError:
                return False
    except OSError:
        return False

    # 只认指向当前 exe 的条目，换目录/换版本后需重新打开开关
    return _value_points_to_current_exe(str(value))


def _run_key_root(winreg, sid: str = "") -> tuple[int, str]:
    """指定 SID 时写 HKEY_USERS\\<SID>（跨账户提权 helper 用），否则写 HKCU。"""
    if sid:
        return winreg.HKEY_USERS, f"{sid}\\{RUN_KEY}"
    return winreg.HKEY_CURRENT_USER, RUN_KEY


def _enable_user(sid: str = "") -> tuple[bool, str]:
    data = _value_data()
    if not data:
        return False, "源码运行模式不支持写入自启，请使用打包后的 exe"
    try:
        import winreg

        root, subkey = _run_key_root(winreg, sid)
        with winreg.CreateKeyEx(
            root, subkey, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, _value_name(), 0, winreg.REG_SZ, data)
        # 读回校验，避免提权 helper 写错配置单元却返回成功
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
            actual, _ = winreg.QueryValueEx(key, _value_name())
        if str(actual) != data:
            return False, "写入注册表后校验不一致，开机自启未生效"
        return True, data
    except OSError as exc:
        return False, f"写入注册表失败：{exc}"


def _disable_user(sid: str = "") -> tuple[bool, str]:
    try:
        import winreg

        root, subkey = _run_key_root(winreg, sid)
        with winreg.OpenKey(
            root, subkey, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, _value_name())
        return True, ""
    except FileNotFoundError:
        return True, ""
    except OSError as exc:
        return False, f"删除注册表项失败：{exc}"


# ------------------------------------------------------- 系统级（计划任务）
def _enable_user_or_elevated() -> tuple[bool, str]:
    """写当前用户 Run 键；被启动项保护拦截时退回提权 helper 写入。"""
    ok, detail = _enable_user()
    if ok:
        return ok, detail
    from . import boot_task

    elev_ok, elev_detail = boot_task.enable_user_run_elevated()
    if elev_ok:
        return True, elev_detail or "已通过提权写入用户级自启"
    return False, elev_detail or detail


def _disable_user_or_elevated() -> tuple[bool, str]:
    ok, detail = _disable_user()
    if ok:
        return ok, detail
    from . import boot_task

    elev_ok, elev_detail = boot_task.remove_user_run_elevated()
    if elev_ok:
        return True, ""
    return False, elev_detail or detail


def _is_enabled_system() -> bool:
    from . import boot_task

    return boot_task.is_installed_for_current_exe()


def _enable_system() -> tuple[bool, str]:
    """系统级：只安装/修复开机任务（不再顺带开启用户级，两者互相独立）。"""
    from . import boot_task

    ok, detail = boot_task.install_elevated()
    if not ok:
        return False, detail
    return True, f"开机任务已安装（{detail}）"


def _disable_system() -> tuple[bool, str]:
    """系统级：只移除开机任务（不触碰用户级 Run 键）。"""
    from . import boot_task

    return boot_task.remove_elevated()


def normalize_state(config) -> bool:
    """修正旧版本可能留下的不一致状态，返回是否发生了修改。

    规则：系统级必须建立在用户级已开启之上；开关关闭（或作用域是用户级）时，
    系统级软开关不应残留为开。
    """
    user_on = _is_enabled_user()
    scope = normalize_scope(getattr(config, "autostart_scope", SCOPE_USER))
    if config.boot_enabled_value() and (scope == SCOPE_USER or not user_on):
        config.set_boot_enabled(False)
        return True
    return False


# ---------------------------------------------------------------- 对外接口
def is_enabled(scope: str = SCOPE_USER, boot_enabled: bool = False) -> bool:
    """当前作用域是否已启用；系统级还需软开关为开。"""
    if normalize_scope(scope) == SCOPE_SYSTEM:
        return boot_enabled and _is_enabled_system()
    return _is_enabled_user()


def enable(scope: str = SCOPE_USER) -> tuple[bool, str]:
    if normalize_scope(scope) == SCOPE_SYSTEM:
        return _enable_system()
    return _enable_user_or_elevated()


def disable(scope: str = SCOPE_USER) -> tuple[bool, str]:
    if normalize_scope(scope) == SCOPE_SYSTEM:
        return _disable_system()
    return _disable_user_or_elevated()
