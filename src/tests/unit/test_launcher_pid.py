#  Perpetua - open-source and cross-platform KVM software.
#  Copyright (c) 2026 Federico Izzi.
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
"""The daemon PID file is written whole or not at all."""

import os

import pytest

from launcher import DaemonRunner


@pytest.fixture
def runner(tmp_path):
    runner = DaemonRunner()
    runner.pid_file = tmp_path / "run" / "daemon.pid"
    return runner


def test_write_pid_records_this_process(runner):
    runner.write_pid()

    assert runner.pid_file.read_text() == str(os.getpid())


def test_failed_write_keeps_previous_pid(runner, monkeypatch):
    runner.pid_file.parent.mkdir()
    runner.pid_file.write_text("12345")

    def boom(_src, _dst):
        raise OSError("simulated crash before rename")

    monkeypatch.setattr(os, "replace", boom)

    with pytest.raises(OSError):
        runner.write_pid()

    assert runner.pid_file.read_text() == "12345"
    assert os.listdir(runner.pid_file.parent) == ["daemon.pid"]
