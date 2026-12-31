"""开机任务：以 SYSTEM 身份在开机后运行 --headless，未登录也能认证。

设计要点：
- 用 Task Scheduler 的 BootTrigger，不用服务 —— 单文件 exe 能直接跑
- 任务 XML 里四个默认值是坑，必须显式覆盖（见 _task_xml 注释）
- 安装/卸载需要管理员：通过 ShellExecuteW("runas") 拉起自身 helper 进程，
  结果写入临时文件回传（不依赖控制台输出，避免编码问题）
- 查询不需要管理员，界面据此显示「已安装 / 路径失效」
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from xml.sax.saxutils import escape, unescape

TASK_NAME = "FuxinNetBootAuth"
_FLAG = "--boottask"
_RESULT = "--result"
_SID = "--sid"
_CREATE_NO_WINDOW = 0x08000000
_UAC_TIMEOUT = 60.0


# 显式声明 shell32 原型：ShellExecuteW 返回 HINSTANCE，64 位下默认 c_int 会截断
try:
    _shell32 = ctypes.windll.shell32
    _shell32.ShellExecuteW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.c_int,
    ]
    _shell32.ShellExecuteW.restype = ctypes.c_void_p
    _shell32.IsUserAnAdmin.argtypes = []
    _shell32.IsUserAnAdmin.restype = wintypes.BOOL
except Exception:  # pragma: no cover - 非 Windows 或测试替身
    pass


# ---------------------------------------------------------------- 任务 XML
def _task_xml(exe: str) -> str:
    """生成任务定义。

    四个必须显式覆盖的默认值（不改就会静默失败）：
      DisallowStartIfOnBatteries  默认 true  → 笔记本电池供电时任务根本不启动
      ExecutionTimeLimit          默认 PT72H → 三天后任务被强杀
      MultipleInstancesPolicy     默认并行  → 与手动 /run 叠加出双进程
      StopIfGoingOnBatteries      默认 true  → 切到电池就杀掉进程
    """
    return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <SecurityDescriptor>D:(A;;FA;;;BA)(A;;FA;;;SY)(A;;FR;;;AU)</SecurityDescriptor>
    <Description>福信校网通：开机后在未登录状态自动完成校园网认证</Description>
    <Author>fysp431</Author>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT15S</Delay>
    </BootTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(exe)}</Command>
      <Arguments>--headless</Arguments>
    </Exec>
  </Actions>
</Task>'''


# ---------------------------------------------------------------- 进程工具
def _decode(raw: bytes) -> str:
    """schtasks 输出编码不确定（UTF-16 / GBK），按特征逐个尝试。

    这里显式用 gbk 而不是 mbcs：mbcs 是「系统 ANSI 代码页」的别名，
    中文系统上是 cp936(GBK)，英文系统上是 cp1252 —— 同一份中文
    schtasks 输出在英文系统上会被解成乱码。gbk 编解码器在所有
    Windows Python 上都内置，与系统区域设置无关。
    """
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    gbk_text = raw.decode("gbk", "replace")
    # 无 BOM 的 UTF-16LE：纯中文可能没有任何 \x00，因此比较两种解码的
    # 替换字符/控制字符数量，选择更干净的一种（GBK 正常文本平局时保持 GBK）。
    if len(raw) >= 2 and len(raw) % 2 == 0:
        u16_text = raw.decode("utf-16-le", "replace")

        def _bad(text: str) -> int:
            return text.count("\ufffd") + sum(
                1 for ch in text if ord(ch) < 0x20 and ch not in "\r\n\t"
            )

        if _bad(u16_text) < _bad(gbk_text):
            return u16_text
    return gbk_text


def _run(args: list[str], timeout: float = 30.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"命令执行失败：{exc}"
    return proc.returncode, _decode(proc.stdout) + _decode(proc.stderr)


# ---------------------------------------------------------------- 安装 / 卸载
def install(exe: str) -> tuple[bool, str]:
    """写入任务（需管理员）。返回 (是否成功, 说明)。"""
    if not exe or not os.path.exists(exe):
        return False, f"程序路径无效：{exe}"
    fd, xml_path = tempfile.mkstemp(prefix="fuxin_boot_task_", suffix=".xml")
    try:
        # schtasks 对 XML 编码敏感：UTF-16 + BOM 最稳
        with os.fdopen(fd, "w", encoding="utf-16", newline="\r\n") as fh:
            fh.write(_task_xml(exe))
    except OSError as exc:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(xml_path)
        except OSError:
            pass
        return False, f"写入任务定义失败：{exc}"

    try:
        code, output = _run(["schtasks", "/create", "/tn", TASK_NAME, "/xml", xml_path, "/f"])
    finally:
        try:
            os.remove(xml_path)
        except OSError:
            pass
    if code != 0:
        return False, f"创建开机任务失败：{output.strip()[:200]}"
    return True, TASK_NAME


def remove() -> tuple[bool, str]:
    """删除任务（需管理员）。任务本来就不存在视为成功。"""
    # 先查询是否存在，避免匹配不同语言版本的错误文案
    query_code, _query_out = _run(["schtasks", "/query", "/tn", TASK_NAME], timeout=5.0)
    if query_code != 0:
        return True, ""
    code, output = _run(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
    if code == 0:
        return True, ""
    # 删除失败后再查询确认：可能已被其它进程移除
    check_code, _check_out = _run(
        ["schtasks", "/query", "/tn", TASK_NAME], timeout=5.0
    )
    if check_code != 0:
        return True, ""
    return False, f"删除开机任务失败：{output.strip()[:200]}"


def installed_exe(timeout: float = 5.0) -> str:
    """读取任务当前指向的 exe 路径（不需要管理员）；未安装返回空串。"""
    code, output = _run(["schtasks", "/query", "/tn", TASK_NAME, "/xml"], timeout=timeout)
    if code != 0:
        return ""
    match = re.search(r"<Command>(.*?)</Command>", output, re.S)
    return unescape(match.group(1).strip()) if match else ""


def is_installed_for_current_exe() -> bool:
    """任务存在且指向当前 exe。换目录/换版本后会返回 False。"""
    task_exe = installed_exe()
    current = _current_exe()
    if not task_exe or not current:
        return False
    return os.path.normcase(os.path.abspath(task_exe)) == os.path.normcase(current)


# ---------------------------------------------------------------- 提权调用
def _current_exe() -> str:
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return ""


def _current_user_sid() -> str:
    """返回当前进程用户的字符串 SID；失败返回空串（helper 退回 HKCU）。"""
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [
            wintypes.LPVOID,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
        ):
            return ""
        try:
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if not size.value:
                return ""
            buf = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(
                token, 1, buf, size.value, ctypes.byref(size)
            ):
                return ""
            sid_ptr = ctypes.c_void_p.from_buffer(buf).value
            sid_text = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(
                sid_ptr, ctypes.byref(sid_text)
            ):
                return ""
            try:
                return sid_text.value or ""
            finally:
                kernel32.LocalFree(sid_text)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return ""


def _perform(action: str, exe: str, sid: str = "") -> tuple[bool, str]:
    """在当前（可能是提权后的）进程里执行动作。"""
    if action == "install":
        return install(exe)
    if action == "remove":
        return remove()
    if action in ("userrun", "removeuserrun"):
        # 用户级 Run 键的低层实现放在 autostart，避免两处维护同一份写入逻辑
        from . import autostart

        return (
            autostart._enable_user(sid)
            if action == "userrun"
            else autostart._disable_user(sid)
        )
    return False, f"未知动作：{action}"


def _elevated(action: str) -> tuple[bool, str]:
    """提权拉起自身 helper 执行动作，并等待结果文件。"""
    exe = _current_exe()
    if not exe:
        return False, "源码运行模式不支持安装开机任务，请使用打包后的 exe"

    if ctypes.windll.shell32.IsUserAnAdmin():
        # 已经是管理员，直接做，省掉一次 UAC
        return _perform(action, exe)

    result_dir = tempfile.mkdtemp(prefix="fuxin_uac_")
    result_path = os.path.join(result_dir, "result.txt")
    params = f'{_FLAG}={action} {_RESULT}="{result_path}"'
    if action in ("userrun", "removeuserrun"):
        sid = _current_user_sid()
        if sid:
            params += f' {_SID}="{sid}"'
    try:
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, params, None, 0
            )
        except Exception as exc:
            return False, f"提权启动失败：{exc}"
        if rc is None or rc <= 32:
            return False, "已取消提权或提权失败，开机任务未生效"

        deadline = time.monotonic() + _UAC_TIMEOUT
        while time.monotonic() < deadline:
            if os.path.exists(result_path):
                try:
                    with open(
                        result_path, encoding="utf-8", errors="replace"
                    ) as fh:
                        text = fh.read()
                except OSError:
                    text = ""
                ok = text.startswith("ok=1")
                detail = text.split("\n", 1)[-1].strip()
                return ok, detail
            time.sleep(0.2)
        return False, f"未收到授权结果（{int(_UAC_TIMEOUT)} 秒），请重试"
    finally:
        _cleanup(result_path, result_dir)


def _cleanup(path: str, directory: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
    try:
        os.rmdir(directory)
    except OSError:
        pass


def run_helper(argv: list[str]) -> int:
    """被提权进程调用：--boottask=install|remove [--result=<file>]"""
    action = ""
    for item in argv:
        if item.startswith(_FLAG + "="):
            action = item.split("=", 1)[1].strip().lower()
    result_path = ""
    for item in argv:
        if item.startswith(_RESULT + "="):
            result_path = item.split("=", 1)[1].strip('"')
    sid = ""
    for item in argv:
        if item.startswith(_SID + "="):
            sid = item.split("=", 1)[1].strip('"')

    exe = _current_exe()
    ok, message = _perform(action, exe, sid)

    if result_path:
        tmp_path = result_path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(("ok=1\n" if ok else "ok=0\n") + (message or ""))
            os.replace(tmp_path, result_path)
        except OSError:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return 0


# ---------------------------------------------------------------- 对外接口
def install_elevated() -> tuple[bool, str]:
    return _elevated("install")


def remove_elevated() -> tuple[bool, str]:
    return _elevated("remove")


def enable_user_run_elevated() -> tuple[bool, str]:
    """由提权 helper 写当前用户的 HKCU\\...\\Run。

    部分安全软件（如联想电脑管家的启动项保护）会拦截非提权进程写 Run 键；
    提权 helper 与当前用户属于同一账户，HKCU 仍是同一份配置单元。
    """
    return _elevated("userrun")


def remove_user_run_elevated() -> tuple[bool, str]:
    """由提权 helper 删除当前用户 Run 键里的自启值。"""
    return _elevated("removeuserrun")


def status(timeout: float = 5.0) -> dict:
    """界面用状态：是否已安装、是否指向当前 exe。"""
    task_exe = installed_exe(timeout)
    current = _current_exe()
    return {
        "installed": bool(task_exe),
        "taskExe": task_exe,
        "pathOk": bool(task_exe)
        and bool(current)
        and os.path.normcase(os.path.abspath(task_exe)) == os.path.normcase(current),
    }
