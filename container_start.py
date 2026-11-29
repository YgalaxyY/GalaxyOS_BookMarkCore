"""Prepare the mounted queue volume and exec the bot as a non-root user."""
import os
import sys
from pathlib import Path

from bot_state import state_directory


if __name__ == '__main__':
    directory = state_directory()
    if os.geteuid() == 0:
        # The image manages only its dedicated queue mount.
        if directory != Path('/var/data') or os.environ.get('BOT_REQUIRE_MOUNT') != '1':
            raise SystemExit('Для запуска контейнера требуется постоянный том /var/data.')
        os.chown(directory, 10001, 10001)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    os.execv(sys.executable, [sys.executable, '-u', 'main.py', *sys.argv[1:]])
