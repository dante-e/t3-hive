import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import hive


class Swarm(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.sqlite"
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE threads(thread_id, project_id, deleted_at);
            CREATE TABLE subagents(thread_id, child_thread_id);
            CREATE TABLE messages(thread_id, message_id, role, streaming, created_at, updated_at, payload_json);
            INSERT INTO threads VALUES ('root',1,NULL),('a',1,NULL),('b',1,NULL),
              ('other',1,NULL),('outside',2,NULL),('deleted',1,1);
            INSERT INTO subagents VALUES ('root','a'),('root','b'),('root','outside'),('root','deleted');
        """.replace("TABLE ", "TABLE "+hive.PREFIX).replace("INTO ", "INTO "+hive.PREFIX))
        for i, (tid, text) in enumerate([('a','cache'),('a','self'),('b','cache expired'),
                ('other','cache private'),('outside','cache outside'),('deleted','cache gone'),
                ('root','cache unfinished'),('root','cache expired'),('root','database')]):
            db.execute(f'INSERT INTO {hive.PREFIX}messages VALUES(?,?,?,?,?,?,?)',
                       (tid, i, 'user' if not i else 'assistant', int(i==6), i, i, json.dumps(dict(text=text))))
        db.commit()
        db.close()

    def test_family_and_dedup(self):
        data = hive.retrieve(path=self.path, current='a')
        self.assertEqual(data['threads'],3)
        self.assertEqual([x['excerpt'] for x in data['hits']], ['database','cache expired'])

    def test_automatic_query(self):
        data = hive.related(path=self.path, current='a')
        self.assertEqual([x['excerpt'] for x in data['hits']], ['cache expired'])

    def test_no_scope(self):
        with self.assertRaises(ValueError):
            hive.retrieve(path=self.path, current='missing')

    def test_flopwire(self):
        with patch.dict('os.environ', HIVE_FLOPWIRE_SESSION='123456789'), patch('shutil.which',return_value='flopwire'), patch('subprocess.run') as run:
            hive.flopwire('cache')
            self.assertEqual(run.call_args.args[0],['flopwire','search','--local','--session','123456789','--text','--','cache'])


if __name__ == '__main__':
    unittest.main()
