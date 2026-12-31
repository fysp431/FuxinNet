"""日志脱敏与导出。"""

from __future__ import annotations

import re

import pytest

from fuxin import logger


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("mac=001122334455", "mac=0011****"),
        ("macAddress=001122334455", "macAddress=0011****"),
        ("wlanuserip=10.1.2.3&x=1", "wlanuserip=10.1****&x=1"),
        (
            "indexParams=wlanuserip%3D10.1.2.3%26mac%3D001122334455",
            "indexParams=wlanuserip%3D10.1****%26mac%3D0011****",
        ),
        ("password=secret123", "password=****"),
        ("ticket=abc%2Fdef", "ticket=****"),
        ("accessToken=abc123", "accessToken=****"),
        ("refreshToken=abc123", "refreshToken=****"),
        ("sessionTicket=abc123", "sessionTicket=****"),
        ("X-Auth-Token=abc123", "X-Auth-Token=****"),
        ("X-Auth-Token: abc123", "X-Auth-Token: ****"),
        ('{"accessToken":"abc123"}', '{"accessToken":"****"}'),
        ("newPassword=xx", "newPassword=****"),
        ("secret=abcd", "secret=****"),
        (
            'pageInfo={"mac":"001122334455","wlanuserip":"10.1.2.3"}',
            'pageInfo={"mac":"0011****","wlanuserip":"10.1****"}',
        ),
        ('{"password":"secret123"}', '{"password":"****"}'),
        ("compass=abc", "compass=abc"),
        ("普通日志没有敏感字段", "普通日志没有敏感字段"),
    ],
)
def test_mask_sensitive(raw: str, expected: str) -> None:
    assert logger.mask_sensitive(raw) == expected


def test_export_includes_rotated_history_and_full_timestamp(tmp_path) -> None:
    path = tmp_path / "fuxin_log.txt"
    log = logger.Logger(str(path))
    log.log("第一条")
    log.log("第二条")

    # 模拟已轮转的更早日志（带完整日期时间戳）
    (tmp_path / "fuxin_log.txt.1").write_text(
        "[2026-01-01 00:00:00] 昨天的记录\r\n", encoding="utf-8", newline=""
    )

    dest = tmp_path / "export.txt"
    log.export(str(dest))

    with open(dest, encoding="utf-8", newline="") as fh:
        text = fh.read()

    assert "昨天的记录" in text
    assert "第一条" in text and "第二条" in text
    assert re.search(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", text)


def test_fetch_since_cursor_does_not_lose_entries(tmp_path) -> None:
    log = logger.Logger(str(tmp_path / "fuxin_log.txt"))
    for index in range(305):
        log.log(f"entry-{index}")
    entries, cursor = log.fetch_since(0)
    assert len(entries) == 300
    assert cursor == entries[-1]["seq"] == 300
    rest, cursor2 = log.fetch_since(cursor)
    assert [item["text"] for item in rest] == [f"entry-{i}" for i in range(300, 305)]
    assert cursor2 == 305
    assert log.fetch_since(cursor2) == ([], cursor2)


def test_snapshot_with_cursor_is_consistent(tmp_path) -> None:
    log = logger.Logger(str(tmp_path / "fuxin_log.txt"))
    for index in range(5):
        log.log(f"msg-{index}")
    rows, cursor = log.snapshot_with_cursor(3)
    assert [item["seq"] for item in rows] == [3, 4, 5]
    assert cursor == 5


def test_memory_fallback_export_has_full_date(tmp_path) -> None:
    # 日志目录不存在 → 文件写入失败，只能走内存快照导出
    log = logger.Logger(str(tmp_path / "missing" / "fuxin_log.txt"))
    log.log("仅内存中的记录")
    dest = tmp_path / "export.txt"
    log.export(str(dest))
    text = dest.read_text(encoding="utf-8")
    assert re.search(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] 仅内存中的记录", text)


def test_write_error_entry_respects_max_entries(tmp_path) -> None:
    log = logger.Logger(str(tmp_path / "missing" / "fuxin_log.txt"), max_entries=1)
    log.log("first")
    log.log("second")
    assert len(log._entries) == 1
