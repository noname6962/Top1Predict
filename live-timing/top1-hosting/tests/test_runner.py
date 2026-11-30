from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell runner')
class RunnerTests(unittest.TestCase):
    def test_runner_forwards_stdout_stderr_and_exit_status_in_available_shells(self):
        runner = Path(__file__).resolve().parents[1] / 'run-collector.ps1'
        shells = [shell for name in ('powershell.exe', 'pwsh.exe') if (shell := shutil.which(name))]
        if not shells:
            self.skipTest('Brak PowerShell')
        for shell in shells:
            for exit_code in (0, 7):
                with self.subTest(shell=shell, exit_code=exit_code), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp) / 'folder with spaces'
                    package = root / 'top1_collector'
                    package.mkdir(parents=True)
                    (package / '__init__.py').write_text('', encoding='utf-8')
                    (package / '__main__.py').write_text(
                        'import sys\nprint("OUT-CHECK", flush=True)\n'
                        f'print("ERR-CHECK", file=sys.stderr, flush=True)\nsys.exit({exit_code})\n',
                        encoding='utf-8')
                    log = root / 'collector log.txt'
                    result = subprocess.run([
                        shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(runner),
                        '-PythonPath', sys.executable, '-CollectorDirectory', str(root),
                        '-DatabasePath', str(root / 'timing.sqlite'), '-LogPath', str(log)
                    ], capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, exit_code, result.stderr)
                    content = log.read_text(encoding='utf-8-sig')
                    self.assertIn('OUT-CHECK', content)
                    self.assertIn('ERR-CHECK', content)


if __name__ == '__main__':
    unittest.main()
