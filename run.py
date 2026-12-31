"""启动入口（源码运行与 PyInstaller 打包共用）。

注意：必须在 import fuxin / webview 之前写好 .NET 的 app.config。
部分机器/目录（如从网络位置、某些虚拟盘或带来源标记的目录）会让
.NET Framework 以"远程程序集"为由拒绝加载 pythonnet 的 Python.Runtime.dll，
需要 loadFromRemoteSources 开关。这里在启动时补一个 <exe>.config 解决。
"""

from __future__ import annotations

import os
import sys
import tempfile

_APP_CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <startup useLegacyV2RuntimeActivationPolicy="true">
    <supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.8"/>
  </startup>
  <runtime>
    <loadFromRemoteSources enabled="true"/>
  </runtime>
</configuration>
"""


def _ensure_dotnet_config() -> None:
    if not getattr(sys, "frozen", False):
        return
    exe_path = sys.executable
    config_path = exe_path + ".config"
    try:
        if os.path.exists(config_path):
            with open(config_path, encoding="utf-8", errors="replace") as fh:
                existing = fh.read()
            # 仅在内容完整有效时短路；半截/空文件需重写修复
            if "<loadFromRemoteSources" in existing and 'enabled="true"' in existing:
                return
    except OSError:
        pass
    directory = os.path.dirname(os.path.abspath(config_path))
    fd = -1
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(
            prefix=".fuxin_appconfig_", suffix=".tmp", dir=directory
        )
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_APP_CONFIG)
        os.replace(tmp, config_path)
    except OSError as exc:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        # 此时日志系统尚未初始化，向 stderr 输出可诊断警告
        print(f"警告：无法写入 {config_path}：{exc}", file=sys.stderr)


_ensure_dotnet_config()

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(_HERE, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)


def _dispatch(argv: list[str]) -> int | None:
    """headless / boottask 分支在加载 GUI 依赖之前分流。"""
    if "--headless" in argv:
        from fuxin import headless

        return headless.main()
    if any(item.startswith("--boottask=") for item in argv):
        from fuxin import boot_task

        return boot_task.run_helper(argv)
    return None


if __name__ == "__main__":
    _code = _dispatch(sys.argv[1:])
    if _code is not None:
        sys.exit(_code)

    from fuxin.main import main  # noqa: E402

    sys.exit(main())
