"""Select and validate the storage directory before opening the bot queue."""
import os
import re
from pathlib import Path


def mounted(directory):
    if directory.is_mount():
        return True
    # os.path.ismount can miss a Linux bind mount on the same filesystem.
    path = str(directory.resolve())
    try:
        lines = Path('/proc/self/mountinfo').read_text(encoding='utf-8').splitlines()
    except OSError:
        return False
    for line in lines:
        fields = line.split()
        if len(fields) > 4:
            mount = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
            if mount == path:
                return True
    return False


def state_directory():
    configured = os.getenv('BOT_STATE_DIR')
    require_mount = os.getenv('BOT_REQUIRE_MOUNT') == '1'
    if not configured and require_mount:
        raise ValueError('Укажи BOT_STATE_DIR для постоянного диска.')
    if not configured:
        return Path(__file__).parent / '.local'
    directory = Path(configured)
    if not directory.is_absolute():
        raise ValueError('BOT_STATE_DIR должен быть абсолютным путём.')
    if require_mount and not mounted(directory):
        raise ValueError('Постоянный диск BOT_STATE_DIR не примонтирован.')
    return directory
