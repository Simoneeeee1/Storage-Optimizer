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


    def test_technical_folders_are_never_proposed(self):
        from backend.config import Config
        # Senza 'appdata': su Windows la cartella temporanea del test e dentro AppData.
        cfg.TECHNICAL_FOLDERS = Config.TECHNICAL_FOLDERS - {'appdata'}
        cfg.RECURSIVE = True
        self.old_file('normale.bin', b'a' * 100)
        for folder in ('node_modules', 'Cache'):
            (self.files / folder).mkdir()
            path = self.files / folder / 'interno.bin'
            path.write_bytes(b'b' * 100)
            os.utime(path, (OLD, OLD))
        with patch.object(scanner, 'collect_space'):
            scanner.scan()
        names = [row[0] for row in self.db.execute('SELECT name FROM items')]
        self.assertEqual(names, ['normale.bin'])

    def test_technical_paths_are_protected(self):
        from backend.config import Config
        cfg.TECHNICAL_FOLDERS = Config.TECHNICAL_FOLDERS
        rules = ProtectionRules(self.db)
        home = os.path.join('C:' + os.sep, 'Users', 'x') if os.name == 'nt' else '/home/x'
        self.assertTrue(rules.matches(os.path.join(home, 'AppData', 'Local', 'grande.bin')))
        self.assertTrue(rules.matches(os.path.join(home, 'progetto', 'node_modules', 'pacchetto', 'file.bin')))
        self.assertFalse(rules.matches(os.path.join(home, 'Documents', 'grande.bin')))

    def test_sync_folders_are_detected(self):
        from backend import sync_folders
        root = self.base / 'OneDriveTest'
        (root / 'Documenti').mkdir(parents=True)
        with patch.dict(os.environ, {'OneDrive': str(root)}):
            for variable in ('OneDriveConsumer', 'OneDriveCommercial'):
                os.environ.pop(variable, None)
            self.assertEqual(sync_folders.provider_for(str(root / 'Documenti' / 'a.bin')), 'OneDrive')
            self.assertIsNone(sync_folders.provider_for(str(self.files / 'a.bin')))
            report = sync_folders.sync_report([str(root / 'Documenti'), str(self.base)], recursive=True)
            self.assertTrue(report['folders'][str(root / 'Documenti')]['inside'])
            self.assertFalse(report['folders'][str(self.base)]['inside'])
            self.assertNotIn(str(self.files), sync_folders.sync_report([str(self.files)], recursive=True)['folders'])
        self.assertEqual(sync_folders.provider_for(str(self.base / 'OneDrive - Azienda' / 'x.bin')), 'OneDrive')

    def test_trash_usage_reports_size(self):
        from backend import trash
        usage = trash.trash_usage(max_age=0)
        if os.name == 'nt':
            # Su Windows legge il cestino reale: basta che la chiamata di sistema risponda.
            self.assertTrue(usage is None or (usage['bytes'] >= 0 and usage['items'] >= 0))
            return
        data = self.base / 'xdg'
        (data / 'Trash' / 'files' / 'cartella').mkdir(parents=True)
        (data / 'Trash' / 'files' / 'a.bin').write_bytes(b'x' * 10)
        (data / 'Trash' / 'files' / 'cartella' / 'b.bin').write_bytes(b'y' * 5)
        with patch.dict(os.environ, {'XDG_DATA_HOME': str(data)}), patch.object(trash.platform, 'system', return_value='Linux'):
            self.assertEqual(trash.trash_usage(max_age=0), {'bytes': 15, 'items': 2})


if __name__ == '__main__':
    unittest.main()
