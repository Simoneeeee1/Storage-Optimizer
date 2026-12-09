"""File e cartelle vuoti: cosa viene proposto, cosa no, e come si gestisce."""
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from backend import empty_items
from backend.config import cfg
from backend.protection import ProtectionRules
from tests import test_safety


class EmptyItemsTests(unittest.TestCase):
    patched = test_safety.SafetyTests.patched
    setUp = test_safety.SafetyTests.setUp

    def build(self):
        cfg.RECURSIVE = True
        (self.files / 'vuoto.txt').write_bytes(b'')
        (self.files / 'pieno.txt').write_bytes(b'dati')
        (self.files / '__init__.py').write_bytes(b'')
        (self.files / 'app.lock').write_bytes(b'')
        (self.files / 'Vecchia' / 'Sotto' / 'Ancora').mkdir(parents=True)
        (self.files / 'ConFile' / 'Dentro').mkdir(parents=True)
        (self.files / 'ConFile' / 'Dentro' / 'nota.txt').write_bytes(b'x')
        (self.files / 'ConNascosto').mkdir()
        (self.files / 'ConNascosto' / 'desktop.ini').write_bytes(b'')
        (self.files / 'ConFile' / 'Vuota').mkdir()

    def found(self):
        empty_items.collect_empty(self.db, cfg.SCAN_TARGETS, cfg.RECURSIVE)
        return {os.path.relpath(row['path'], self.files): row['kind'] for row in empty_items.list_empty(self.db)}

    def test_finds_only_really_empty_items(self):
        self.build()
        self.assertEqual(self.found(), {
            'vuoto.txt': 'FILE',
            'Vecchia': 'FOLDER',  # solo la piu esterna, non le cartelle vuote al suo interno
            os.path.join('ConFile', 'Vuota'): 'FOLDER',
        })

    def test_without_subfolders_only_first_level(self):
        self.build()
        cfg.RECURSIVE = False
        self.assertEqual(self.found(), {'vuoto.txt': 'FILE', 'Vecchia': 'FOLDER'})

    def test_scan_root_and_protected_items_are_skipped(self):
        self.build()
        # La cartella scelta non viene mai proposta, le sue sottocartelle vuote si.
        cfg.SCAN_TARGETS = [str(self.files / 'Vecchia')]
        self.assertEqual(self.found(), {os.path.join('Vecchia', 'Sotto'): 'FOLDER'})
        cfg.SCAN_TARGETS = [str(self.files)]
        self.db.execute("INSERT INTO exceptions(name,type,real_path,label) VALUES (?,?,?,?)",
                        (str(self.files / 'Vecchia'), 'FOLDER', str(self.files / 'Vecchia'), 'Vecchia'))
        self.db.commit()
        self.assertNotIn('Vecchia', self.found())

    def test_trash_real_and_simulated(self):
        self.build()
        self.found()
        rows = {row['name']: row['id'] for row in empty_items.list_empty(self.db)}
        cfg.DRY_RUN = True
        with patch.object(empty_items, 'move_to_trash', return_value=True) as trash:
            empty_items.trash_empty(self.db, rows['vuoto.txt'])
            trash.assert_not_called()
            cfg.DRY_RUN = False
            with self.assertRaises(HTTPException):
                empty_items.trash_empty(self.db, rows['Vecchia'])  # senza conferma
            empty_items.trash_empty(self.db, rows['Vecchia'], confirm_real=True)
            trash.assert_called_once_with(os.path.normpath(str(self.files / 'Vecchia')))
        actions = self.db.execute('SELECT action, dry_run, moved_to_trash, file_hash FROM audit_logs ORDER BY id').fetchall()
        self.assertEqual([tuple(row) for row in actions], [('DELETE', 1, 0, None), ('DELETE', 0, 1, None)])
        self.assertNotIn('Vecchia', [row['name'] for row in empty_items.list_empty(self.db)])

    def test_item_filled_after_scan_is_not_moved(self):
        self.build()
        self.found()
        row = next(r for r in empty_items.list_empty(self.db) if r['name'] == 'Vecchia')
        (self.files / 'Vecchia' / 'Sotto' / 'nuovo.txt').write_bytes(b'importante')
        with patch.object(empty_items, 'move_to_trash', return_value=True) as trash:
            with self.assertRaises(HTTPException):
                empty_items.trash_empty(self.db, row['id'], confirm_real=True)
            trash.assert_not_called()

    def test_keep_adds_exception(self):
        self.build()
        self.found()
        row = next(r for r in empty_items.list_empty(self.db) if r['name'] == 'vuoto.txt')
        empty_items.keep_empty(self.db, row['id'])
        self.assertTrue(ProtectionRules(self.db).matches(row['path']))
        self.assertNotIn('vuoto.txt', self.found())


if __name__ == '__main__':
    unittest.main()
