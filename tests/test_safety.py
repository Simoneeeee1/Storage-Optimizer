"""Regressioni sulle proposte: solo cartelle temporanee, mai cestino reale."""
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from backend import init_db, main, policies, scanner, simulations
from backend.config import cfg
from backend.protection import ProtectionRules
from backend.runtime import file_operation_lock


class SafetyTests(unittest.TestCase):
    def patched(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.files = self.base / 'files'
        self.files.mkdir()
        settings = dict(DB_PATH=self.base / 'test.db', SCAN_SETTINGS_PATH=self.base / 'settings.json',
                        LOG_DIR=self.base / 'logs', BACKUP_DIR=self.base / 'backups',
                        SCAN_TARGETS=[str(self.files)], MIN_SIZE_GB=0, RECURSIVE=False,
                        DRY_RUN=False, AUTO_DELETE_EXPIRED=True,
                        # Su Windows le cartelle temporanee stanno in AppData: i test dedicati
                        # alle cartelle tecniche impostano l'elenco da soli.
                        TECHNICAL_FOLDERS=frozenset())
        for key, value in settings.items():
            original = getattr(cfg, key)
            self.addCleanup(setattr, cfg, key, original)
            setattr(cfg, key, value)
        self.patched(patch.object(init_db, 'DB_NAME', str(cfg.DB_PATH)))
        init_db.init_db()
        self.db = init_db.get_connection()
        self.addCleanup(self.db.close)
        self.trash = self.patched(patch.object(main, 'move_to_trash', return_value=True))
        self.policy_trash = self.patched(patch.object(policies, 'move_to_trash', return_value=True))
        self.backup = self.patched(patch.object(main, 'create_database_backup'))
        self.policy_backup = self.patched(patch.object(policies, 'create_database_backup'))
        self.simulation_trash = self.patched(patch.object(simulations, 'move_to_trash', return_value=True))
        self.simulation_backup = self.patched(patch.object(simulations, 'create_database_backup'))

    def candidate(self, name='old.bin', folder=None, directory=False):
        path = (folder or self.files) / name
        if directory:
            path.mkdir()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'content')
        old = time.time() - 200 * 86400
        os.utime(path, (old, old))
        item = self.db.execute("INSERT INTO items(name,type,size_gb,last_used,real_path) VALUES(?,?,?,datetime('now','-200 days'),?)",
                               (name, 'FOLDER' if directory else 'FILE', 1, str(path))).lastrowid
        notification = self.db.execute("INSERT INTO notifications(item_id,expires_at) VALUES(?,datetime('now','-1 day'))", (item,)).lastrowid
        self.db.commit()
        return path, item, notification

    def scan(self):
        with patch.object(scanner, 'check_duplicates'), patch.object(scanner, 'collect_space'):
            scanner.scan()

    def assert_rejected(self, notification):
        with self.assertRaises(HTTPException) as raised:
            main.delete_item(notification, self.db)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertFalse(self.db.in_transaction)
        self.trash.assert_not_called()

    def test_scan_withdraws_recent_proposal_and_notification(self):
        path, item, _ = self.candidate()
        os.utime(path, None)
        self.scan()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM items WHERE id=?', (item,)).fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM notifications').fetchone()[0], 0)

    def test_scan_withdraws_folder_even_with_old_directory_date(self):
        path, item, _ = self.candidate(directory=True)
        (path / 'current.txt').write_text('in use')
        old = time.time() - 200 * 86400
        os.utime(path, (old, old))
        self.scan()
        self.assertIsNone(self.db.execute('SELECT id FROM items WHERE id=?', (item,)).fetchone())

    def test_scan_withdraws_below_minimum(self):
        _, item, _ = self.candidate()
        cfg.MIN_SIZE_GB = 1
        self.scan()
        self.assertIsNone(self.db.execute('SELECT id FROM items WHERE id=?', (item,)).fetchone())

    def test_manual_rejects_recent_file_without_backup(self):
        path, _, notification = self.candidate()
        os.utime(path, None)
        self.assert_rejected(notification)
        self.backup.assert_not_called()

    def test_manual_rejects_directory(self):
        _, _, notification = self.candidate(directory=True)
        self.assert_rejected(notification)

    def test_simulation_also_rejects_recent_proposal(self):
        path, _, notification = self.candidate()
        os.utime(path, None)
        cfg.DRY_RUN = True
        self.assert_rejected(notification)

    def test_notifications_hide_stale_candidates_without_rescanning(self):
        path, _, _ = self.candidate()
        os.utime(path, None)
        self.candidate('folder', directory=True)
        self.assertEqual(main.get_notifications(self.db), [])

    def test_manual_rechecks_after_backup(self):
        path, _, notification = self.candidate()
        self.backup.side_effect = lambda *args: path.write_bytes(b'changed during backup')
        self.assert_rejected(notification)

    def test_valid_old_file_uses_mocked_trash_and_audit(self):
        path, item, notification = self.candidate()
        self.assertEqual(main.delete_item(notification, self.db)['status'], 'ok')
        self.trash.assert_called_once_with(str(path))
        self.assertEqual(self.db.execute('SELECT status FROM items WHERE id=?', (item,)).fetchone()[0], 'DELETED')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit_logs WHERE action='DELETE' AND moved_to_trash=1").fetchone()[0], 1)
        self.assertTrue(path.exists(), 'Il test non deve spostare davvero il file')

    def test_policy_skips_recent_files_and_directories(self):
        path, _, _ = self.candidate()
        os.utime(path, None)
        self.candidate('folder', directory=True)
        policies.process_expired_notifications()
        self.policy_trash.assert_not_called()
        self.policy_backup.assert_not_called()

    def test_policy_rechecks_after_backup(self):
        path, _, _ = self.candidate()
        self.policy_backup.side_effect = lambda *args: path.write_bytes(b'changed')
        policies.process_expired_notifications()
        self.policy_trash.assert_not_called()

    def test_policy_valid_file_is_processed_once(self):
        path, _, _ = self.candidate()
        policies.process_expired_notifications()
        policies.process_expired_notifications()
        self.policy_trash.assert_called_once_with(str(path))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit_logs WHERE action='DELETE'").fetchone()[0], 1)

    def test_manual_backup_failure_never_moves_file(self):
        _, _, notification = self.candidate()
        self.backup.side_effect = OSError('backup unavailable')
        with self.assertRaises(HTTPException):
            main.delete_item(notification, self.db)
        self.trash.assert_not_called()
        self.assertFalse(self.db.in_transaction)

    def test_simulated_proposal_cannot_be_applied_after_use(self):
        path, _, _ = self.candidate()
        from backend.file_snapshot import capture_file_snapshot
        from backend.audit import log_action
        snapshot = capture_file_snapshot(str(path))
        log_action(self.db, path.name, 'DELETE', 'simulation', 1, str(path), snapshot=snapshot, dry_run=True)
        audit_id = self.db.execute('SELECT last_insert_rowid()').fetchone()[0]
        self.db.commit()
        os.utime(path, None)
        with self.assertRaises(HTTPException) as raised:
            simulations.apply_simulation(self.db, audit_id)
        self.assertEqual(raised.exception.status_code, 409)
        self.simulation_trash.assert_not_called()
        self.simulation_backup.assert_not_called()

    def test_space_simulation_is_not_an_inactivity_proposal(self):
        path, _, _ = self.candidate()
        os.utime(path, None)
        from backend.file_snapshot import capture_file_snapshot
        from backend.audit import log_action
        snapshot = capture_file_snapshot(str(path))
        log_action(self.db, path.name, 'DELETE', 'Spazio', 1, str(path), snapshot=snapshot, dry_run=True)
        audit_id = self.db.execute('SELECT last_insert_rowid()').fetchone()[0]
        self.db.execute('INSERT INTO space_actions(path_key,size_bytes,mtime_ns,dry_run,audit_id) VALUES(?,?,?,?,?)',
                        (str(path), snapshot['file_size_bytes'], snapshot['file_mtime_ns'], 1, audit_id))
        self.db.commit()
        self.assertEqual(simulations.apply_simulation(self.db, audit_id)['status'], 'ok')
        self.simulation_trash.assert_called_once()

    def test_keep_distinguishes_same_names_and_removal_releases_only_one(self):
        first, first_item, first_n = self.candidate(folder=self.files / 'a')
        second, _, second_n = self.candidate(folder=self.files / 'b')
        main.keep_item(first_n, self.db)
        main.keep_item(second_n, self.db)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM exceptions').fetchone()[0], 2)
        rules = ProtectionRules(self.db)
        self.assertTrue(rules.matches(str(first)))
        self.assertTrue(rules.matches(str(second)))
        exception = self.db.execute('SELECT id FROM exceptions WHERE real_path=?', (str(first),)).fetchone()[0]
        main.remove_exception(exception, self.db)
        self.assertIsNone(self.db.execute('SELECT id FROM items WHERE id=?', (first_item,)).fetchone())
        rules = ProtectionRules(self.db)
        self.assertFalse(rules.matches(str(first)))
        self.assertTrue(rules.matches(str(second)))

    def test_startup_recovers_legacy_missing_keep_protection(self):
        first, _, _ = self.candidate(folder=self.files / 'a')
        second, _, _ = self.candidate(folder=self.files / 'b')
        self.db.execute("UPDATE items SET status='KEPT'")
        self.db.execute("INSERT INTO exceptions(name,type,real_path) VALUES(?,'FILE',?)", (first.name, str(first)))
        self.db.commit()
        init_db.init_db()
        init_db.init_db()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM exceptions').fetchone()[0], 2)
        self.assertTrue(ProtectionRules(self.db).matches(str(second)))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM items WHERE status='KEPT'").fetchone()[0], 2)

    def test_busy_write_returns_immediately(self):
        started = threading.Event()
        release = threading.Event()
        def hold():
            with file_operation_lock:
                started.set()
                release.wait(2)
        thread = threading.Thread(target=hold)
        thread.start()
        started.wait(2)
        begin = time.monotonic()
        try:
            with self.assertRaises(HTTPException) as raised:
                main.update_scan_folders(main.ScanFolders(folders=[str(self.files)]))
            self.assertEqual(raised.exception.status_code, 409)
            self.assertLess(time.monotonic() - begin, 0.5)
        finally:
            release.set()
            thread.join(3)


if __name__ == '__main__':
    unittest.main()
