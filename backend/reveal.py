import os
import platform
import subprocess


def reveal_path(path):
    system = platform.system()
    if system == 'Windows':
        explorer = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'explorer.exe')
        command = [explorer, '/select,', path]
    elif system == 'Darwin':
        command = ['/usr/bin/open', '-R', path]
    else:
        command = ['xdg-open', os.path.dirname(path)]
    subprocess.Popen(command, shell=False)
