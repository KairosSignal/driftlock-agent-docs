"""Round-trip and real multi-process checks for Markdown index editing."""
import argparse
import concurrent.futures
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from driftlock_next import doc_edit
from driftlock_next.common import GovernanceError, sha


# Each child signals after seeing the old file, before doc apply consumes stdin.
WRITER = """
import argparse, sys
from driftlock_next.doc_edit import configure, run
from driftlock_next.common import GovernanceError
p = argparse.ArgumentParser()
configure(p.add_subparsers(dest='command'))
args = p.parse_args(sys.argv[1:])
class StartGate:
    def read(self, limit):
        print('ready', flush=True)
        return sys.__stdin__.buffer.read(limit)
sys.stdin = StartGate()
try:
    print('updated' if run(args)['changed'] else 'unchanged')
except GovernanceError as exc:
    print(exc.code)
"""


class DocEditCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / '本地资料' / '00_资料索引.md'
        self.path.parent.mkdir()
        self.rel = self.path.relative_to(self.root).as_posix()
        self.original = '# 资料索引\r\n\r\n[链接](../notes.md)\r\n'.encode()
        self.path.write_bytes(self.original)
        self.sha = sha(self.original)
        (self.root / 'notes.md').write_bytes(b'# Existing\n')
        self.parser = argparse.ArgumentParser()
        doc_edit.configure(self.parser.add_subparsers(dest='command'))

    def execute(self, name=None, payload=None, digest=None, approve=True):
        command = 'apply' if payload is not None else 'snapshot'
        argv = ['doc', command, str(self.root), '--path', name or self.rel, '--format', 'json']
        if command == 'apply':
            argv += ['--expected-sha', digest if digest is not None else self.sha]
            if approve:
                argv += ['--approve']
        elif digest is not None:
            argv += ['--expected-sha', digest]
        stream = io.TextIOWrapper(io.BytesIO(payload or b''), encoding='utf-8')
        with stream, patch.object(sys, 'stdin', stream):
            return doc_edit.run(self.parser.parse_args(argv))

    def test_read_checks_and_no_side_effects(self):
        files = list(self.root.rglob('*'))
        result = self.execute(digest=self.sha)
        self.assertEqual(self.original, result['text'].encode())
        self.assertEqual(self.sha, result['sha256'])
        self.assertEqual(len(self.original), result['bytes'])
        for digest in ('bad', 'a' * 64):
            with self.assertRaises(GovernanceError):
                self.execute(digest=digest)
        self.assertEqual(files, list(self.root.rglob('*')))

    def test_apply_requires_approval_and_snapshot_then_allows_noop(self):
        update = self.original + b'new line\r\n'
        with self.assertRaises(GovernanceError) as ctx:
            self.execute(payload=update, approve=False)
        self.assertEqual('APPROVAL_REQUIRED', ctx.exception.code)
        self.assertEqual(self.original, self.path.read_bytes())
        self.assertTrue(self.execute(payload=update)['changed'])
        self.assertEqual(self.path.read_bytes(), update)
        self.assertFalse(self.execute(payload=update, digest=sha(update))['changed'])
        with self.assertRaises(GovernanceError) as ctx:
            self.execute(payload=update)
        self.assertEqual('VERSION_CONFLICT', ctx.exception.code)
        self.assertEqual(sha(update), self.execute()['sha256'])

    def test_agreement_conflict_and_utf8(self):
        self.path.write_bytes(self.original.replace(b'\r\n', b'\n'))
        with self.assertRaises(GovernanceError) as ctx:
            self.execute(payload=self.original)
        self.assertEqual('VERSION_CONFLICT', ctx.exception.code)
        self.path.write_bytes(self.original)
        for bad in (b'', b' ', b'\xff', b'\xfe\xff', b'x\x00', b'\xef\xbb\xbf' + self.original,
                    self.original + b'<<<<<<< mine\n=======\n>>>>>>> theirs',
                    b'lost title and link', self.original + b'x' * doc_edit.LIMIT):
            with self.assertRaises(GovernanceError):
                self.execute(payload=bad)
        self.assertEqual(self.original, self.path.read_bytes())

    def test_index_links(self):
        for linked in (b'[lost](gone.md)', b'[out](../../README.md)', b'[unsafe](file:///C:/hi)',
                       b'[url](//server/path)', b'[escape](%2e%2e/%2e%2e/INDEX.md)'):
            with self.assertRaises(GovernanceError):
                self.execute(payload=self.original + linked)
        with self.assertRaises(GovernanceError) as ctx:
            self.execute(payload=b'# Lost an entry\n')
        self.assertEqual('LINK_REMOVED', ctx.exception.code)
        new = self.original + b'[note](../notes.md#test) [site](https://example.org/)\n'
        self.assertTrue(self.execute(payload=new)['changed'])

    def test_protected_files_and_path_aliases(self):
        instructions = self.root / 'AGENTS.md'
        instructions.write_bytes(self.original)
        self.assertEqual(self.execute('AGENTS.md', digest=self.sha)['sha256'], self.sha)
        for name in ('AGENTS.md', 'AGENTS.override.md', 'README.md', 'SKILL.md', 'other.md'):
            (self.root / name).write_bytes(self.original)
            with self.assertRaises(GovernanceError):
                self.execute(name, payload=self.original + b'unsafe')
            self.assertEqual((self.root / name).read_bytes(), self.original)
        for name in ('../INDEX.md', '/INDEX.md', str(self.path), 'c:/INDEX.md',
                     r'docs\INDEX.md', '.git/INDEX.md', 'docs/../INDEX.md',
                     'NUL.md/INDEX.md', 'AGENTS.md:INDEX.md', 'INDEX.md.', 'TARGET~1/INDEX.md'):
            with self.subTest(name=name), self.assertRaises(GovernanceError):
                self.execute(name, payload=self.original + b'bad')
        self.assertFalse((self.root / 'INDEX.md').exists())

    def test_linked_file_or_guard(self):
        guard = self.path.with_name('.' + self.path.name + '.driftlock-write.lock')
        alias = self.root / 'INDEX.md'
        os.link(self.path, alias)
        with self.assertRaises(GovernanceError):
            self.execute()
        alias.unlink()
        notes = self.root / 'notes.md'
        os.link(notes, guard)
        with self.assertRaises(GovernanceError):
            self.execute(payload=self.original + b'bad')
        self.assertEqual(b'# Existing\n', notes.read_bytes())
        self.assertEqual(self.original, self.path.read_bytes())

    def test_symlinks_or_windows_junctions(self):
        alias = self.root / 'alias'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(self.path.parent), str(alias))
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(self.path.parent, target_is_directory=True)
            (self.root / 'INDEX.md').symlink_to(self.path)
            with self.assertRaises(GovernanceError):
                self.execute('INDEX.md', payload=self.original + b'bad')
        with self.assertRaises(GovernanceError) as ctx:
            self.execute('alias/' + self.path.name, payload=self.original + b'bad')
        self.assertEqual('UNSAFE_FILE', ctx.exception.code)

    def test_public_cli(self):
        base = [sys.executable, '-B', '-X', 'utf8', str(ROOT / 'scripts' / 'driftlock.py'), 'doc']
        opts = [str(self.root), '--path', self.rel, '--format', 'json']
        read = subprocess.run(base + ['snapshot'] + opts, capture_output=True, timeout=20)
        self.assertEqual(0, read.returncode, read.stderr)
        snap = json.loads(read.stdout)
        self.assertEqual('doc.snapshot', snap['command'])
        self.assertEqual(self.original, snap['text'].encode())
        args = base + ['apply'] + opts + ['--expected-sha', snap['sha256'], '--approve']
        proposal = self.original + b'new entry\n'
        done = subprocess.run(args, input=proposal, capture_output=True, timeout=20)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(sha(proposal), json.loads(done.stdout)['sha256'])
        stale = subprocess.run(args, input=self.original, capture_output=True, timeout=20)
        self.assertEqual(2, stale.returncode, stale.stderr)
        self.assertEqual('VERSION_CONFLICT', json.loads(stale.stdout)['error']['code'])
        self.assertEqual(proposal, self.path.read_bytes())

    def test_machine_metadata_preserved(self):
        entry = dict(schema_version=2, id='entry', level=0, role='project_entry',
                     lifecycle_status='active', authority_key='root.entry')
        block = ('# Docs\n~~~driftlock-index\n' + json.dumps(entry) + '\n~~~\n').encode()
        readme = self.root / 'README.md'
        readme.write_bytes(block)
        for bad in (b'# Gone\n', block + block, block.replace(b'entry', b'other', 1)):
            with self.assertRaises(GovernanceError):
                self.execute('README.md', payload=bad, digest=sha(block))
        self.assertTrue(self.execute('README.md', payload=block + b'more', digest=sha(block))['changed'])
        for bad in (block.replace(b'active', b'archived'), block.replace(b'"level": 0', b'"level": 1'),
                    block.replace(b'project_entry', b'status'), block.replace(b'"level": 0', b'"level": 0, "level": 0')):
            readme.write_bytes(bad)
            with self.assertRaises(GovernanceError):
                self.execute('README.md', payload=bad + b'more', digest=sha(bad))

    def test_replaced_during_stage_preserves_other_writer(self):
        other = self.original + b'another writer\n'
        real = os.fsync

        def inject(fd):
            real(fd)
            self.path.write_bytes(other)

        with patch.object(doc_edit.os, 'fsync', side_effect=inject):
            with self.assertRaises(GovernanceError) as ctx:
                self.execute(payload=self.original + b'bad')
        self.assertEqual('VERSION_CONFLICT', ctx.exception.code)
        self.assertEqual(other, self.path.read_bytes())
        self.assertFalse(list(self.path.parent.glob('.driftlock-doc-*')))

    def test_replace_error_is_clean(self):
        with patch.object(doc_edit.os, 'replace', side_effect=PermissionError('unavailable')):
            with self.assertRaises(GovernanceError):
                self.execute(payload=self.original + b'bad')
        self.assertEqual(self.original, self.path.read_bytes())
        self.assertFalse(list(self.path.parent.glob('.driftlock-doc-*')))

    def test_competing_processes_one_winner(self):
        cmd = [sys.executable, '-B', '-X', 'utf8', '-c', WRITER, 'doc', 'apply', str(self.root),
               '--path', self.rel, '--expected-sha', self.sha, '--approve']
        payloads = [self.original + f'append {n}\n'.encode() for n in range(4)]
        children = []
        try:
            for _ in payloads:
                children.append(subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                                                 stderr=subprocess.PIPE, stdin=subprocess.PIPE))
            with concurrent.futures.ThreadPoolExecutor(len(children)) as pool:
                ready = [pool.submit(child.stdout.readline) for child in children]
                self.assertTrue(all(f.result(timeout=12).strip() == b'ready' for f in ready))
                results = list(pool.map(lambda pair: pair[0].communicate(pair[1], timeout=25),
                                        zip(children, payloads)))
            for child, (_, err) in zip(children, results):
                self.assertEqual(0, child.returncode, err)
            states = [out.strip() for out, _ in results]
            self.assertCountEqual(states, [b'updated'] + [b'VERSION_CONFLICT'] * 3)
            self.assertEqual(payloads[states.index(b'updated')], self.path.read_bytes())
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
