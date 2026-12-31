"""开机任务：XML 关键字段、路径比对、卸载容错。"""

from __future__ import annotations

from fuxin import boot_task


def test_task_xml_overrides_dangerous_defaults() -> None:
    xml = boot_task._task_xml(r"D:\Apps\FuxinNet.exe")
    # 笔记本电池供电必须能启动
    assert "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>" in xml
    assert "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>" in xml
    # 不能有 72 小时上限
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml
    # 不能并行实例
    assert "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" in xml
    # SYSTEM 身份 + 开机触发 + headless 参数
    assert "<UserId>S-1-5-18</UserId>" in xml
    assert "<BootTrigger>" in xml
    assert "<Arguments>--headless</Arguments>" in xml
    assert r"D:\Apps\FuxinNet.exe" in xml
    # 非管理员也要能查询任务状态（否则界面永远显示未启用）
    assert "(A;;FR;;;AU)" in xml


def test_installed_exe_parses_command(monkeypatch) -> None:
    xml = (
        "<Task><Actions><Exec><Command>"
        r"D:\a\FuxinNet.exe"
        "</Command></Exec></Actions></Task>"
    )
    monkeypatch.setattr(boot_task, "_run", lambda *a, **k: (0, xml))
    assert boot_task.installed_exe() == r"D:\a\FuxinNet.exe"


def test_installed_exe_empty_when_missing(monkeypatch) -> None:
    monkeypatch.setattr(boot_task, "_run", lambda *a, **k: (1, "ERROR: 找不到"))
    assert boot_task.installed_exe() == ""


def test_remove_tolerates_missing_task(monkeypatch) -> None:
    monkeypatch.setattr(boot_task, "_run", lambda *a, **k: (1, "ERROR: 系统找不到指定的文件"))
    ok, _detail = boot_task.remove()
    assert ok is True


def test_install_rejects_bad_path() -> None:
    ok, message = boot_task.install(r"Z:\nope\nope.exe")
    assert ok is False
    assert "路径无效" in message


def test_is_installed_for_current_exe_compares_normcase(monkeypatch) -> None:
    monkeypatch.setattr(boot_task, "installed_exe", lambda: r"D:\Apps\FuxinNet.exe")
    monkeypatch.setattr(boot_task.sys, "frozen", True, raising=False)
    monkeypatch.setattr(boot_task.sys, "executable", r"d:\apps\fuxinnet.exe")
    assert boot_task.is_installed_for_current_exe() is True

    monkeypatch.setattr(boot_task.sys, "executable", r"D:\Other\FuxinNet.exe")
    assert boot_task.is_installed_for_current_exe() is False


def test_decode_handles_utf16_and_gbk() -> None:
    assert "福信" in boot_task._decode("福信".encode("utf-16"))
    # 必须用显式 gbk：mbcs 在英文版 Windows（如 CI 的 windows-latest）上
    # 是 cp1252，编不了中文，会让这条用例在 runner 上抛 UnicodeEncodeError
    assert "福信" in boot_task._decode("福信".encode("gbk"))


def test_decode_does_not_depend_on_system_codepage() -> None:
    """回归保护：_decode 不能依赖 mbcs（随系统区域设置漂移）。

    mbcs 在英文版 Windows（CI 的 windows-latest）上是 cp1252，
    同一份中文输出会被解成乱码；这里直接断言实现里没有出现 mbcs。
    """
    import inspect

    source = inspect.getsource(boot_task._decode)
    assert '.decode("mbcs"' not in source and ".decode('mbcs'" not in source, (
        "_decode 不应使用 mbcs 解码，请改用显式 gbk"
    )
    assert '"gbk"' in source or "'gbk'" in source


def test_enable_system_only_installs_task(monkeypatch) -> None:
    from fuxin import autostart

    monkeypatch.setattr(boot_task, "install_elevated", lambda: (True, "FuxinNetBootAuth"))
    monkeypatch.setattr(
        autostart,
        "_enable_user_or_elevated",
        lambda: (_ for _ in ()).throw(AssertionError("系统级不应顺带开启用户级")),
    )
    ok, detail = autostart._enable_system()
    assert ok is True
    assert "开机任务已安装" in detail


def test_disable_system_only_removes_task(monkeypatch) -> None:
    from fuxin import autostart

    monkeypatch.setattr(boot_task, "remove_elevated", lambda: (True, ""))
    monkeypatch.setattr(
        autostart,
        "_disable_user_or_elevated",
        lambda: (_ for _ in ()).throw(AssertionError("系统级不应顺带关闭用户级")),
    )
    ok, _detail = autostart._disable_system()
    assert ok is True


def test_headless_log_dir_falls_back_when_programdata_not_writable(
    monkeypatch, tmp_path
) -> None:
    from fuxin import headless, paths

    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    monkeypatch.setattr(paths, "app_dir", lambda: str(tmp_path / "app"))
    blocked = str(tmp_path / "FuxinNet")
    real_open = open

    def fake_open(path, *args, **kwargs):
        if str(path).startswith(blocked):
            raise PermissionError(13, "拒绝访问", str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", fake_open)
    assert headless.headless_log_dir() == str(tmp_path / "app")


def test_config_boot_enabled_defaults_false_and_roundtrips(tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import config as fconfig

    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert cfg.boot_enabled_value() is False
    cfg.set_boot_enabled(True)
    cfg.save()
    again = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert again.boot_enabled_value() is True
    again.set_boot_enabled(False)
    again.save()
    third = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert third.boot_enabled_value() is False


def test_config_legacy_missing_boot_enabled_line_defaults_true(tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import config as fconfig

    (tmp_path / "fuxin_config.dat").write_text(
        "freq=20\nautostart_scope=user\n", encoding="utf-8"
    )
    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert cfg.boot_enabled_value() is True


def test_fresh_install_is_clean_for_normalize_state(monkeypatch, tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import autostart
    from fuxin import config as fconfig

    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: False)
    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert cfg.boot_enabled_value() is False
    assert autostart.normalize_state(cfg) is False


def test_system_scope_toggle_off_turns_off_all(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "system"
    config.boot_enabled = True
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    calls: list[str] = []
    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(boot_task, "is_installed_for_current_exe", lambda: True)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(
        autostart,
        "disable",
        lambda scope=autostart.SCOPE_USER: (calls.append(scope) or (True, "")),
    )
    monkeypatch.setattr(
        boot_task,
        "install_elevated",
        lambda: (_ for _ in ()).throw(AssertionError("关闭不应触发提权安装")),
    )
    reply = api.set_autostart(False, "system")
    assert reply["ok"] is True
    assert config.boot_enabled is False
    assert calls == [autostart.SCOPE_USER]
    assert reply["autostart"] is False


def test_system_autostart_toggle_on_uses_soft_switch_when_ready(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "system"
    config.boot_enabled = False
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    # 用户级已开启、任务已就绪时，开启系统级只改软开关，不触发提权
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(boot_task, "is_installed_for_current_exe", lambda: True)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    monkeypatch.setattr(
        autostart,
        "enable",
        lambda scope=autostart.SCOPE_USER: (_ for _ in ()).throw(
            AssertionError("任务已就绪不应重新安装")
        ),
    )
    reply = api.set_autostart(True, "system")
    assert reply["ok"] is True
    assert config.boot_enabled is True
    assert reply["autostart"] is True


def test_system_autostart_toggle_on_installs_when_task_missing(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "system"
    config.boot_enabled = False
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    ready = {"task": False}
    calls: list[str] = []
    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(boot_task, "is_installed_for_current_exe", lambda: ready["task"])
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": ready["task"], "taskExe": "x", "pathOk": ready["task"]},
    )

    def fake_enable(scope=autostart.SCOPE_USER):
        calls.append(scope)
        ready["task"] = True
        return True, "FuxinNetBootAuth"

    monkeypatch.setattr(autostart, "enable", fake_enable)
    reply = api.set_autostart(True, "system")
    assert reply["ok"] is True
    assert calls == [autostart.SCOPE_SYSTEM]
    assert config.boot_enabled is True
    assert reply["autostart"] is True


def test_headless_exits_when_boot_switch_off(monkeypatch, tmp_path) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import headless

    cfg = FakeConfig(user="2025000001", password="pw")
    cfg.boot_enabled = False
    log = FakeLogger()
    monkeypatch.setattr(headless, "headless_log_dir", lambda: str(tmp_path))
    monkeypatch.setattr(headless, "resolve_config_dir", lambda: str(tmp_path))
    monkeypatch.setattr(headless, "Logger", lambda path: log)
    monkeypatch.setattr(headless, "Config", lambda logger, base_dir=None: cfg)
    monkeypatch.setattr(
        headless,
        "Monitor",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("软开关关闭不应启动监控")),
    )
    assert headless.main() == 0
    assert any("已关闭" in line for line in log.lines)


def test_user_scope_toggle_on_closes_system_flag(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.boot_enabled = True
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    calls: list[str] = []
    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(
        autostart,
        "enable",
        lambda scope=autostart.SCOPE_USER: (calls.append(scope) or (True, "x")),
    )
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    reply = api.set_autostart(True, "user")
    assert reply["ok"] is True
    assert calls == [autostart.SCOPE_USER]
    assert config.boot_enabled is False
    assert reply["autostart"] is True


def test_scope_switch_on_user_to_system_enables_system(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "user"
    config.boot_enabled = False
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(boot_task, "is_installed_for_current_exe", lambda: True)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    monkeypatch.setattr(
        autostart,
        "enable",
        lambda scope=autostart.SCOPE_USER: (_ for _ in ()).throw(
            AssertionError("用户级已开、任务已就绪，切换不应触发安装/写入")
        ),
    )
    reply = api.set_autostart_scope("system")
    assert reply["ok"] is True
    assert config.autostart_scope == "system"
    assert config.boot_enabled is True
    assert reply["autostart"] is True


def test_scope_switch_on_system_to_user_keeps_user_on(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "system"
    config.boot_enabled = True
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    monkeypatch.setattr(boot_task, "is_installed_for_current_exe", lambda: True)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    monkeypatch.setattr(
        autostart,
        "disable",
        lambda scope=autostart.SCOPE_USER: (_ for _ in ()).throw(
            AssertionError("切回用户级不应关闭用户级自启")
        ),
    )
    reply = api.set_autostart_scope("user")
    assert reply["ok"] is True
    assert config.autostart_scope == "user"
    assert config.boot_enabled is False
    assert reply["autostart"] is True


def test_scope_switch_while_off_changes_nothing(monkeypatch) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import autostart, boot_task, worker
    from fuxin.api import Api

    config = FakeConfig(user="2025000001", password="pw")
    config.autostart_scope = "user"
    config.boot_enabled = False
    log = FakeLogger()
    api = Api(config, log, worker.Monitor(config, log))

    monkeypatch.setattr(autostart, "is_supported", lambda scope: True)
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: False)
    monkeypatch.setattr(
        boot_task,
        "status",
        lambda: {"installed": True, "taskExe": "x", "pathOk": True},
    )
    monkeypatch.setattr(
        autostart,
        "enable",
        lambda scope=autostart.SCOPE_USER: (_ for _ in ()).throw(
            AssertionError("关闭状态切换作用域不应开启任何自启")
        ),
    )
    monkeypatch.setattr(
        autostart,
        "disable",
        lambda scope=autostart.SCOPE_USER: (_ for _ in ()).throw(
            AssertionError("关闭状态切换作用域不应改动任何自启")
        ),
    )
    reply = api.set_autostart_scope("system")
    assert reply["ok"] is True
    assert config.autostart_scope == "system"
    assert config.boot_enabled is False
    assert reply["autostart"] is False


def test_normalize_state_clears_stale_system_flag(monkeypatch) -> None:
    from fakes import FakeConfig

    from fuxin import autostart

    cfg = FakeConfig()
    cfg.autostart_scope = "user"
    cfg.boot_enabled = True
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: False)
    assert autostart.normalize_state(cfg) is True
    assert cfg.boot_enabled is False

    cfg2 = FakeConfig()
    cfg2.autostart_scope = "system"
    cfg2.boot_enabled = True
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: True)
    assert autostart.normalize_state(cfg2) is False
    assert cfg2.boot_enabled is True

    cfg3 = FakeConfig()
    cfg3.autostart_scope = "system"
    cfg3.boot_enabled = True
    monkeypatch.setattr(autostart, "_is_enabled_user", lambda: False)
    assert autostart.normalize_state(cfg3) is True
    assert cfg3.boot_enabled is False


def test_task_xml_escapes_and_installed_exe_unescapes(monkeypatch) -> None:
    path = r"D:\A&B\C<D>\FuxinNet.exe"
    xml = boot_task._task_xml(path)
    assert "<Command>D:\\A&amp;B\\C&lt;D&gt;\\FuxinNet.exe</Command>" in xml

    raw = (
        "<Task><Actions><Exec><Command>"
        "D:\\A&amp;B\\C&lt;D&gt;\\FuxinNet.exe"
        "</Command></Exec></Actions></Task>"
    )
    monkeypatch.setattr(boot_task, "_run", lambda *a, **k: (0, raw))
    assert boot_task.installed_exe() == path


def test_boot_task_query_timeouts_are_short(monkeypatch) -> None:
    seen: list[float] = []

    def fake_run(args, timeout=30.0):
        seen.append(timeout)
        return (1, "")

    monkeypatch.setattr(boot_task, "_run", fake_run)
    assert boot_task.installed_exe() == ""
    assert seen[-1] == 5.0
    assert boot_task.status()["installed"] is False
    assert seen[-1] == 5.0
    assert boot_task.installed_exe(timeout=2.0) == ""
    assert seen[-1] == 2.0


def test_config_reload_picks_up_external_changes(tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import config as fconfig

    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    assert cfg.boot_enabled_value() is False
    cfg.set_boot_enabled(True)
    cfg.set_user("2025000001")
    cfg.set_password("oldpass")
    cfg.save()

    writer = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    writer.set_user("2025999999")
    writer.set_password("newpass")
    writer.set_freq(45)
    writer.set_boot_enabled(False)
    writer.save()

    cfg.reload()
    assert cfg.boot_enabled_value() is False
    assert cfg.credentials() == ("2025999999", "newpass")
    assert cfg.freq_value() == 45


def test_headless_loop_exits_when_boot_switch_turned_off(monkeypatch, tmp_path) -> None:
    from fakes import FakeConfig, FakeLogger

    from fuxin import headless

    cfg = FakeConfig(user="2025000001", password="pw")
    cfg.boot_enabled = True
    log = FakeLogger()

    def fake_reload() -> None:
        cfg.boot_enabled = False

    monkeypatch.setattr(cfg, "reload", fake_reload, raising=False)
    stopped: list[str] = []

    class FakeMonitor:
        def __init__(self, config, logger):
            self.running = True
            self.stopping = False

        def stop(self, **kwargs):
            stopped.append(kwargs.get("reason", ""))
            self.running = False
            return True, ""

    monkeypatch.setattr(headless, "headless_log_dir", lambda: str(tmp_path))
    monkeypatch.setattr(headless, "resolve_config_dir", lambda: str(tmp_path))
    monkeypatch.setattr(headless, "Logger", lambda path: log)
    monkeypatch.setattr(headless, "Config", lambda logger, base_dir=None: cfg)
    monkeypatch.setattr(headless, "Monitor", FakeMonitor)
    monkeypatch.setattr(headless, "interactive_user_present", lambda: False)
    assert headless.main() == 0
    assert stopped == ["系统级自启已关闭"]
    assert any("无界面模式退出" in line for line in log.lines)


def test_user_run_value_matches_exact_exe(monkeypatch) -> None:
    from fuxin import autostart

    monkeypatch.setattr(autostart, "_exe_path", lambda: r"D:\Apps\FuxinNet.exe")
    assert autostart._value_points_to_current_exe(r'"D:\Apps\FuxinNet.exe" --min') is True
    assert autostart._value_points_to_current_exe(r"D:\Apps\FuxinNet.exe --min") is True
    assert (
        autostart._value_points_to_current_exe(r'"D:\Apps\FuxinNet.exe.bak" --min')
        is False
    )
    assert (
        autostart._value_points_to_current_exe(r'"D:\Apps\FuxinNet.exe2" --min')
        is False
    )


def test_uac_timeout_is_60s_and_message(monkeypatch) -> None:
    assert boot_task._UAC_TIMEOUT == 60.0

    class FakeShell:
        def IsUserAnAdmin(self):
            return False

        def ShellExecuteW(self, *args):
            return 33

    monkeypatch.setattr(boot_task, "_current_exe", lambda: r"D:\Apps\FuxinNet.exe")
    monkeypatch.setattr(boot_task.ctypes.windll, "shell32", FakeShell())
    monkeypatch.setattr(boot_task, "_UAC_TIMEOUT", 0.05)
    ok, detail = boot_task._elevated("install")
    assert ok is False
    assert "未收到授权结果" in detail


def test_decode_without_bom_chinese_utf16_matches_gbk() -> None:
    text = "福信校网通：开机后在未登录状态自动完成校园网认证"
    assert boot_task._decode(text.encode("utf-16-le")) == text
    assert boot_task._decode(text.encode("gbk")) == text


def test_remove_checks_existence_without_matching_locale_text(monkeypatch) -> None:
    calls: list[list[str]] = []
    responses = iter([(0, ""), (1, "Vorgang konnte nicht gefunden werden"), (1, "")])

    def fake_run(args, timeout=30.0):
        calls.append(args)
        return next(responses)

    monkeypatch.setattr(boot_task, "_run", fake_run)
    ok, _detail = boot_task.remove()
    assert ok is True
    assert calls[0][:2] == ["schtasks", "/query"]
    assert calls[1][:2] == ["schtasks", "/delete"]


def test_config_reload_keeps_old_values_on_read_error(tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import config as fconfig

    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    cfg.set_boot_enabled(True)
    cfg.set_user("2025000001")
    cfg.set_password("oldpass")
    cfg.save()
    (tmp_path / "fuxin_config.dat").unlink()
    cfg.reload()
    assert cfg.boot_enabled_value() is True
    assert cfg.user == "2025000001"
    assert cfg.password == "oldpass"
    assert cfg.load_error


def test_config_save_leaves_no_temp_files(tmp_path) -> None:
    from fakes import FakeLogger

    from fuxin import config as fconfig

    cfg = fconfig.Config(FakeLogger(), base_dir=str(tmp_path))
    cfg.set_user("2025000001")
    cfg.save()
    assert [path.name for path in tmp_path.iterdir()] == ["fuxin_config.dat"]


def test_run_helper_passes_target_sid(monkeypatch, tmp_path) -> None:
    result_path = tmp_path / "result.txt"
    captured: dict[str, str] = {}

    def fake_perform(action: str, exe: str, sid: str = ""):
        captured["action"] = action
        captured["sid"] = sid
        return True, "ok-detail"

    monkeypatch.setattr(boot_task, "_perform", fake_perform)
    monkeypatch.setattr(boot_task, "_current_exe", lambda: r"D:\Apps\FuxinNet.exe")
    code = boot_task.run_helper(
        [
            "--boottask=userrun",
            f"--result={result_path}",
            "--sid=S-1-5-21-1000",
        ]
    )
    assert code == 0
    assert captured == {"action": "userrun", "sid": "S-1-5-21-1000"}
    assert result_path.read_text(encoding="utf-8").startswith("ok=1")
