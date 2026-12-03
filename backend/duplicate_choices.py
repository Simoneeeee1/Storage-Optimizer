import os

CHOICES_DDL = """
-- La scelta riguarda un percorso preciso, non tutti i file con lo stesso nome.
CREATE TABLE IF NOT EXISTS duplicate_choices (
    file_hash TEXT PRIMARY KEY, real_path TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_duplicate_choice_path ON duplicate_choices(real_path);
"""


def is_reference(conn, path):
    if not path:
        return False
    collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
    return conn.execute(f'SELECT 1 FROM duplicate_choices WHERE real_path = ? COLLATE {collation}',
                        (os.path.abspath(path),)).fetchone() is not None
