from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell runner')
class PipelineRunnerTests(unittest.TestCase):
    def test_forwards_arguments_and_exit_status(self):
        runner = Path(__file__).resolve().parents[1] / 'run-pipeline.ps1'
        shells = [shell for name in ('powershell.exe', 'pwsh.exe') if (shell := shutil.which(name))]
        if not shells:
            self.skipTest('Brak PowerShell')
        for shell in shells:
            with self.subTest(shell=shell), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / 'folder with spaces'
                root.mkdir()
                script = root / 'pipeline.py'
                script.write_text('import sys\nprint("ARGS", *sys.argv[1:], flush=True)\n'
                                  'print("ERROR", file=sys.stderr, flush=True)\nsys.exit(7)\n', encoding='utf-8')
                log = root / 'model log.txt'
                result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-File', str(runner), '-PythonPath', sys.executable, '-PipelinePath', str(script),
                    '-DatabasePath', str(root / 'db.sqlite'), '-MetadataPath', str(root / 'metadata.json'),
                    '-LogPath', str(log)], capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 7, result.stderr)
                content = log.read_text(encoding='utf-8-sig')
                self.assertIn('--interval 30', content)
                self.assertIn('metadata.json', content)
                self.assertIn('ERROR', content)
