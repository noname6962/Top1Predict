from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell runner')
class BackupRunnerTests(unittest.TestCase):
    def test_two_runs_create_unique_verifiable_backups(self):
        runner = Path(__file__).resolve().parents[1] / 'run-backup.ps1'
        shells = [shell for name in ('powershell.exe', 'pwsh.exe') if (shell := shutil.which(name))]
        if not shells:
            self.skipTest('Brak PowerShell')
        for shell in shells:
            with self.subTest(shell=shell), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp) / 'folder with spaces'
                directory.mkdir()
                source = directory / 'source.sqlite'
                with closing(sqlite3.connect(source)) as connection:
                    connection.execute('CREATE TABLE laps (n INTEGER, ms INTEGER)')
                    connection.execute('INSERT INTO laps VALUES (1, 37928)')
                    connection.commit()
                command = [shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                           '-File', str(runner), '-PythonPath', sys.executable,
                           '-DatabasePath', str(source), '-BackupDirectory', str(directory),
                           '-LogPath', str(directory / 'backup log.txt')]
                for _ in range(2):
                    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                backups = list(directory.glob('top1-*.sqlite'))
                self.assertEqual(len(backups), 2)
                for file in backups:
                    with closing(sqlite3.connect(file)) as connection:
                        self.assertEqual(connection.execute('SELECT * FROM laps').fetchall(), [(1, 37928)])

    def test_powershell_scripts_parse_in_each_available_shell(self):
        root = Path(__file__).resolve().parents[1]
        shells = [shell for name in ('powershell.exe', 'pwsh.exe') if (shell := shutil.which(name))]
        if not shells:
            self.skipTest('Brak PowerShell')
        for shell in shells:
            for name in ('run-collector.ps1', 'manage-task.ps1', 'run-backup.ps1', 'manage-backup-task.ps1'):
                with self.subTest(shell=shell, script=name):
                    path = str(root / name).replace("'", "''")
                    statement = (f"$errorsFound = @(); [System.Management.Automation.Language.Parser]::ParseFile('{path}', "
                                 '[ref]$null, [ref]$errorsFound) | Out-Null; '
                                 'if ($errorsFound.Count -gt 0) { $errorsFound; exit 1 }')
                    result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', statement],
                                            capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
