"""配置读写。

文件格式与旧版一致，便于直接兼容历史 fuxin_config.dat::

    user=<base64(AES-GCM 密文)>
    pass=<base64(AES-GCM 密文)>
    freq=600
    auto_run=1

密钥 = SHA256("fuxin-xiaowangtong|" + salt)，user/pass 使用不同 salt；
AES-GCM，12 字节随机 nonce 拼在密文前面，整体 Base64。
定位是"防随手查看"，不是强加密。
"""

from __future__ import annotations

import base64
import hashlib
import os
import tempfile
import threading

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import paths

_KEY_PREFIX = "fuxin-xiaowangtong|"
_SALT_USER = "user"
_SALT_PASS = "pass"
_NONCE_LEN = 12


def derive_key(salt: str) -> bytes:
    return hashlib.sha256((_KEY_PREFIX + salt).encode("utf-8")).digest()


def encrypt_text(plain: str, salt: str) -> str:
    nonce = os.urandom(_NONCE_LEN)
    cipher = AESGCM(derive_key(salt))
    blob = nonce + cipher.encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(blob).decode("ascii")


def decrypt_text(token: str, salt: str) -> str:
    blob = base64.b64decode(token, validate=False)
    if len(blob) <= _NONCE_LEN:
        raise ValueError("配置密文过短")
    nonce, body = blob[:_NONCE_LEN], blob[_NONCE_LEN:]
    cipher = AESGCM(derive_key(salt))
    return cipher.decrypt(nonce, body, None).decode("utf-8")


class Config:
    """内存中的配置；pass 明文只存在内存里，落盘前加密。"""

    def __init__(self, logger, base_dir: str | None = None) -> None:
        self._logger = logger
        self._lock = threading.RLock()
        # 无界面模式（SYSTEM）会显式传入目录；托盘程序保持默认（走 paths.config_path）
        self.base_dir = base_dir
        self._reset_fields()
        self.load()

    def _reset_fields(self) -> None:
        self.user = ""
        self.password = ""
        self.freq = paths.DEFAULT_FREQ
        self.autostart_scope = "user"
        self.auto_run = False
        # 系统级开机任务是否生效（软开关）。全新安装缺省关闭；
        # 老配置缺少 boot_enabled 行时由 load() 按兼容语义补成 True。
        self.boot_enabled = False
        self.load_error = ""

    def reload(self) -> None:
        """从磁盘重新读取配置，用于长期运行的进程感知外部修改。"""
        with self._lock:
            path = self._config_path()
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
            except OSError as exc:
                # 整文件读取失败时保留旧配置；否则一次瞬时失败会被 headless
                # 误读成“系统级软开关已关闭”而永久退出。
                self.load_error = f"配置文件读取失败：{exc}"
                self._logger.log(self.load_error)
                return
            # 先在临时对象上完整解析，成功后再原子替换内存字段
            temp = Config.__new__(Config)
            temp._logger = self._logger
            temp.base_dir = self.base_dir
            temp._lock = threading.RLock()
            temp._reset_fields()
            temp._apply_raw(raw)
            for name in (
                "user",
                "password",
                "freq",
                "autostart_scope",
                "auto_run",
                "boot_enabled",
                "load_error",
            ):
                setattr(self, name, getattr(temp, name))

    # ---------- 读写 ----------
    def _config_path(self) -> str:
        if self.base_dir is None:
            return paths.config_path()
        return os.path.join(self.base_dir, paths.CONFIG_NAME)

    def load(self) -> None:
        path = self._config_path()
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_error = f"配置文件读取失败：{exc}"
            self._logger.log(self.load_error)
            return

        self._apply_raw(raw)

    def _apply_raw(self, raw: str) -> None:
        saw_boot_enabled = False
        for line in raw.replace("\r\n", "\n").split("\n"):
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().lower()
            try:
                if key == "user":
                    self.user = decrypt_text(value, _SALT_USER)
                elif key == "pass":
                    self.password = decrypt_text(value, _SALT_PASS)
                elif key == "autostart_scope":
                    scope = value.strip().lower()
                    self.autostart_scope = scope if scope in ("user", "system") else "user"
                elif key == "auto_run":
                    self.auto_run = value.strip() == "1"
                elif key == "boot_enabled":
                    saw_boot_enabled = True
                    self.boot_enabled = value.strip() == "1"
                elif key == "freq":
                    number = int(value.strip())
                    if number < paths.MIN_FREQ:
                        number = paths.MIN_FREQ
                        self._logger.log(
                            f"检测频率低于下限，已调整为 {paths.MIN_FREQ} 秒/次"
                        )
                    self.freq = number
            except Exception as exc:  # 单行损坏不影响其它字段
                self.load_error = f"配置项 {key} 解析失败：{exc}"
                self._logger.log(self.load_error)
        if not saw_boot_enabled:
            # 兼容旧配置：没有该字段时保持历史语义（系统级任务视为生效）
            self.boot_enabled = True

    def save(self) -> None:
        with self._lock:
            lines: list[str] = []
            if self.user:
                lines.append("user=" + encrypt_text(self.user, _SALT_USER))
            if self.password:
                lines.append("pass=" + encrypt_text(self.password, _SALT_PASS))
            lines.append(f"freq={self.freq}")
            lines.append(f"autostart_scope={self.autostart_scope}")
            lines.append(f"auto_run={1 if self.auto_run else 0}")
            lines.append(f"boot_enabled={1 if self.boot_enabled else 0}")
            payload = "\n".join(lines) + "\n"
            target = self._config_path()
            directory = os.path.dirname(os.path.abspath(target))
            fd = -1
            tmp = ""
            try:
                fd, tmp = tempfile.mkstemp(
                    prefix=".fuxin_config_", suffix=".tmp", dir=directory
                )
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(payload)
                os.replace(tmp, target)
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
                self._logger.log(f"配置保存失败：{exc}")
                raise

    # ---------- 便捷访问 ----------
    def has_credentials(self) -> bool:
        with self._lock:
            return bool(self.user) and bool(self.password)

    def credentials(self) -> tuple[str, str]:
        with self._lock:
            return self.user, self.password

    def set_user(self, user: str) -> None:
        with self._lock:
            self.user = user

    def set_password(self, password: str) -> None:
        with self._lock:
            self.password = password

    def set_freq(self, freq: int) -> None:
        with self._lock:
            self.freq = max(paths.MIN_FREQ, int(freq))

    def freq_value(self) -> int:
        with self._lock:
            return self.freq

    def set_auto_run(self, value: bool) -> None:
        with self._lock:
            self.auto_run = bool(value)

    def auto_run_value(self) -> bool:
        with self._lock:
            return bool(self.auto_run)

    def set_boot_enabled(self, value: bool) -> None:
        with self._lock:
            self.boot_enabled = bool(value)

    def boot_enabled_value(self) -> bool:
        with self._lock:
            return bool(self.boot_enabled)
