"""Regressioni sulle correzioni: hash e data di accesso, collegamenti, statistiche, spazio."""
import os
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from backend import init_db, main, scanner, space
from backend.audit import log_action
from backend.audit_queries import real_statistics
from backend.config import cfg
from backend.protection import ProtectionRules
from tests import test_safety

OLD = time.time() - 200 * 86400


class FixTests(unittest.TestCase):
    patched = test_safety.SafetyTests.patched
    setUp = test_safety.SafetyTests.setUp

    def old_file(self, name, content=b'same content'):
        path = self.files / name
        path.write_bytes(content)
        os.utime(path, (OLD, OLD))
        return path

    def test_hashing_keeps_access_time(self):
        path = self.old_file('a.bin', os.urandom(300 * 1024))
        before = os.stat(path).st_atime_ns
        self.assertTrue(scanner.get_full_hash(str(path)))
        self.assertTrue(scanner.get_partial_hash(str(path)))
        self.assertEqual(os.stat(path).st_atime_ns, before)

    def test_partial_hash_reads_file_end(self):
        head = os.urandom(200 * 1024)
        first = self.old_file('a.bin', head + b'A' * 200 * 1024)
        second = self.old_file('b.bin', head + b'B' * 200 * 1024)
        self.assertNotEqual(scanner.get_partial_hash(str(first)), scanner.get_partial_hash(str(second)))

    @unittest.skipUnless(hasattr(os, 'link'), 'collegamenti fisici non disponibili')
    def test_hard_links_are_not_duplicates(self):
        original = self.old_file('a.bin')
        os.link(original, self.files / 'b.bin')
        scanner.check_duplicates(self.db)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM duplicates').fetchone()[0], 0)

    def test_symlink_is_never_the_surviving_copy(self):
        original = self.old_file('a.bin')
        link = self.files / 'link.bin'
        try:
            link.symlink_to(original)
        except (OSError, NotImplementedError):
            self.skipTest('collegamenti simbolici non disponibili')
        # Stato come lo lascerebbe una versione precedente dello scanner.
        digest = scanner.get_full_hash(str(original))
        for path in (original, link):
            self.db.execute('INSERT INTO duplicates(file_hash,name,size_gb,real_path,mtime) VALUES(?,?,?,?,?)',
                            (digest, path.name, 0, str(path), os.path.getmtime(path)))
        dup_id = self.db.execute('SELECT id FROM duplicates WHERE real_path=?', (str(original),)).fetchone()[0]
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            main.delete_duplicate(dup_id, self.db)
        self.assertEqual(raised.exception.status_code, 409)
        self.trash.assert_not_called()

    def test_restored_files_leave_statistics(self):
        path = self.old_file('a.bin', b'x' * 1024)
        log_action(self.db, path.name, 'DELETE', 'reale', 0, str(path), moved_to_trash=1,
                   snapshot={'file_size_bytes': 1024 ** 3, 'file_mtime_ns': 1, 'file_hash': 'h'}, dry_run=False)
        audit_id = self.db.execute('SELECT last_insert_rowid()').fetchone()[0]
        self.db.commit()
        self.assertEqual(real_statistics(self.db, month_count=1)['movedCount'], 1)
        self.assertEqual(main.get_status(self.db)['total_saved'], 1.0)
        log_action(self.db, path.name, 'REINSTALL', 'ripristino', -1, str(path), source_audit_id=audit_id, dry_run=False)
        self.db.commit()
        self.assertEqual(real_statistics(self.db, month_count=1)['movedCount'], 0)
        self.assertEqual(main.get_status(self.db)['total_saved'], 0.0)

    def test_application_folder_is_protected(self):
        rules = ProtectionRules(self.db)
        self.assertTrue(rules.matches(str(cfg.APP_DIR / 'frontend' / 'node_modules' / 'big.exe')))
        self.assertFalse(rules.matches(str(self.files / 'a.bin')))

    def test_space_keeps_totals_without_small_rows(self):
        self.old_file('small.bin', b'x' * 10)
        large = self.files / 'large.bin'
        with open(large, 'wb') as handle:
            handle.truncate(space.SPACE_MIN_FILE_BYTES)
        space.collect_space(self.db, [str(self.files)])
        report = space.space_report(self.db)
        self.assertEqual([item['name'] for item in report['files']], ['large.bin'])
        self.assertEqual(report['run']['file_count'], 2)
        self.assertEqual(report['run']['size_bytes'], space.SPACE_MIN_FILE_BYTES + 10)

    def test_migration_compacts_old_inventory_with_same_totals(self):
        self.old_file('small.bin', b'x' * 10)
        space.collect_space(self.db, [str(self.files)])
        run = self.db.execute('SELECT id FROM space_runs').fetchone()[0]
        # Simula un DB versione 6: ogni file salvato, nessun totale.
        self.db.execute('DELETE FROM space_roots')
        self.db.execute('INSERT INTO space_files(run_id,path,path_key,root,size_bytes,mtime_ns) VALUES(?,?,?,?,?,?)',
                        (run, str(self.files / 'small.bin'), str(self.files / 'small.bin'), str(self.files), 10, 1))
        self.db.execute('PRAGMA user_version = 6')
        self.db.commit()
        init_db.init_db()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM space_files').fetchone()[0], 0)
        self.assertEqual(space.space_report(self.db)['run']['size_bytes'], 10)

    def test_restoring_a_file_protects_it_like_keep(self):
        path = self.files / 'restored.bin'
        log_action(self.db, path.name, 'DELETE', 'reale', 0, str(path), moved_to_trash=1,
                   snapshot={'file_size_bytes': 10, 'file_mtime_ns': 1, 'file_hash': 'h'}, dry_run=False)
        audit_id = self.db.execute('SELECT last_insert_rowid()').fetchone()[0]
        self.db.commit()
        with patch.object(main, 'restore_from_trash', return_value=True), patch.object(main.platform, 'system', return_value='Windows'):
            main.reinstall_item(audit_id, self.db, main.RestoreRequest(confirm_real=True))
        self.assertTrue(ProtectionRules(self.db).matches(str(path)))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM exceptions').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
