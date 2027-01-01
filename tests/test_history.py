from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from history import remember, restore


class History(unittest.TestCase):
    def test_undo_redo_and_external_edit(self):
        with TemporaryDirectory() as folder:
            a,b,c,d,e,f,g,h=[Path(folder)/(name+'.gp') for name in 'abcdefgh']
            for path in (a,b,c):
                path.write_text(path.stem)
            remember(a,b)
            remember(b,c)
            for src,dst,op in [(c,d,'undo'),(d,e,'undo'),(e,f,'redo'),(f,g,'redo')]:
                restore(src,dst,op)
            self.assertEqual([p.read_text() for p in (d,e,f,g)],list('babc'))
            b.write_text('changed')
            with self.assertRaises(ValueError):
                restore(c,h,'undo')
            self.assertFalse(h.exists())

    def test_deleted_sources_and_redo_after_restart(self):
        from unittest.mock import patch
        import history
        with TemporaryDirectory() as folder, patch.dict('os.environ', GP_MCP_HOME=folder):
            a,b,c,d,e,f,g=[Path(folder)/(name+'.gp') for name in 'abcdefg']
            for path in (a,b,c):
                path.write_text(path.stem)
            remember(a,b)
            remember(b,c)
            a.unlink()
            b.unlink()
            history._LINKS.clear()
            restore(c,d,'undo')
            c.unlink()
            restore(d,e,'undo')
            history._LINKS.clear()
            restore(e,f,'redo')
            restore(f,g,'redo')
            self.assertEqual([p.read_text() for p in (d,e,f,g)],list('babc'))
