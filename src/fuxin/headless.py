"""无界面模式：开机未登录时由计划任务以 SYSTEM 启动，只跑认证循环。

约束（必须遵守）：
- 绝不 import webview / pystray / System.Windows.Forms —— session 0 没有桌面，
  加载 WebView2 会直接崩；
- 绝不调用 paths.data_dir() 去写日志 —— SYSTEM 视角下可能写进 exe 目录，
  与托盘程序抢同一个 fuxin_log.txt；
- 绝不参与单实例互斥量 —— 否则会和登录后的托盘程序互斥，二选一必死；
- 绝不改写用户的 auto_run 意图 —— 见 worker.Monitor.start(persist_intent)。
"""

from __future__ import annotations

import ctypes
import glob
import os
import time
import traceback
from ctypes import wintypes

from . import paths
from .config import Config
from .logger import Logger
from .worker import Monitor

POLL_GAP = 20          # 会话状态轮询间隔（秒）
RETRY_GAP = 60         # 启动失败后的重试间隔（秒）
HEADLESS_LOG_NAME = "fuxin_headless_log.txt"

_wtsapi32 = ctypes.WinDLL("wtsapi32")
_wtsapi32.WTSQuerySessionInformationW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.DWORD),
]
_wtsapi32.WTSQuerySessionInformationW.restype = wintypes.BOOL
_wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]
_wtsapi32.WTSFreeMemory.restype = None
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.WTSGetActiveConsoleSessionId.argtypes = []
_kernel32.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
_WTS_CURRENT_SERVER = 0
_WTS_USER_NAME = 5
_INVALID_SESSION = 0xFFFFFFFF


def interactive_user_present() -> bool:
    """当前控制台会话是否存在已登录用户。

    登录界面阶段返回 False，用户登录后返回 True。
    任何异常都按「有用户」处理 —— 宁可少认证一轮，也不要和托盘程序抢。
    """
    try:
        session = _kernel32.WTSGetActiveConsoleSessionId()
        if session == _INVALID_SESSION:
            return False
        buf = ctypes.c_void_p()
        size = wintypes.DWORD()
        ok = _wtsapi32.WTSQuerySessionInformationW(
            _WTS_CURRENT_SERVER,
            session,
            _WTS_USER_NAME,
            ctypes.byref(buf),
            ctypes.byref(size),
        )
        if not ok:
            # 查询失败按“有用户”失败安全处理，避免和托盘程序抢认证
            return True
        try:
            name = ctypes.wstring_at(buf.value, size.value // 2).rstrip("\x00")
            return bool(name.strip())
        finally:
            _wtsapi32.WTSFreeMemory(buf)
    except Exception:
        return True


def headless_log_dir() -> str:
    """无界面模式日志目录：ProgramData，与用户日志分开。"""
    base = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
    target = os.path.join(base, "FuxinNet")
    try:
        os.makedirs(target, exist_ok=True)
        # 目录存在 ≠ 可写：部分安全软件会拦截未签名进程写 ProgramData，
        # 这里实际试开一次日志文件，不可写就回退到 exe 目录，避免日志被静默丢弃
        with open(os.path.join(target, HEADLESS_LOG_NAME), "a", encoding="utf-8"):
            pass
    except OSError:
        target = paths.app_dir()
    return target


def resolve_config_dir() -> str:
    """SYSTEM 视角下寻找 fuxin_config.dat。

    顺序：exe 目录 → ProgramData\\FuxinNet → 各用户 %LOCALAPPDATA%\\FuxinNet。
    说明：exe 目录优先，因为托盘程序默认就把配置写在那里；
          程序目录不可写而回退到用户目录时，才会命中第三条。
          多用户机器上取排序后的第一个，属已知限制（个人机无影响）。
    """
    candidates = [paths.app_dir(), headless_log_dir()]
    candidates += sorted(glob.glob(r"C:\Users\*\AppData\Local\FuxinNet"))
    for directory in candidates:
        if os.path.exists(os.path.join(directory, paths.CONFIG_NAME)):
            return directory
    return candidates[0]


def main() -> int:
    directory = headless_log_dir()
    logger = Logger(os.path.join(directory, HEADLESS_LOG_NAME))
    logger.log(
        f"========== 无界面模式启动 pid={os.getpid()} "
        f"exe={paths.app_dir()} =========="
    )

    config_dir = resolve_config_dir()
    config = Config(logger, base_dir=config_dir)
    logger.log(f"[环境] 配置目录={config_dir}")

    if not config.boot_enabled_value():
        logger.log("系统级开机自启已关闭（软开关），无界面模式不做任何事，退出")
        return 0

    if not config.has_credentials():
        logger.log("未找到已保存的学号/密码，无界面模式不做任何事，退出")
        return 0

    monitor = Monitor(config, logger)
    logger.log(f"[环境] 检测频率={config.freq_value()}秒/次 账号={config.user[:3]}***")
    logger.log(f"[环境] 当前是否有已登录用户：{interactive_user_present()}")

    while True:
        try:
            config.reload()
            if not config.boot_enabled_value():
                if monitor.running or monitor.stopping:
                    monitor.stop(
                        by_user=False,
                        reason="系统级自启已关闭",
                        wait=True,
                        timeout=3.0,
                    )
                logger.log("系统级开机自启已关闭（软开关），无界面模式退出")
                return 0

            if interactive_user_present():
                if monitor.running or monitor.stopping:
                    monitor.stop(
                        by_user=False,
                        reason="用户已登录，交由托盘程序接管",
                        wait=True,
                        timeout=3.0,
                    )
                    logger.log("检测到用户登录，已暂停无界面认证")
                time.sleep(POLL_GAP)
                continue

            if not monitor.running and not monitor.stopping:
                ok, message = monitor.start(persist_intent=False)
                if not ok:
                    logger.log(f"无界面认证启动失败：{message}，{RETRY_GAP} 秒后重试")
                    time.sleep(RETRY_GAP)
                    continue
                logger.log("未检测到已登录用户，已开始无界面认证")

            time.sleep(POLL_GAP)
        except Exception:
            logger.log_block("无界面主循环异常：" + traceback.format_exc(limit=5))
            time.sleep(RETRY_GAP)


if __name__ == "__main__":
    raise SystemExit(main())
