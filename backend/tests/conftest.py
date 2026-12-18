import os
import sys
import tempfile
from pathlib import Path

TEST_DATA = tempfile.TemporaryDirectory(prefix='answerwise-tests-')
os.environ['DATA_DIR'] = TEST_DATA.name
os.environ['DATABASE_BACKEND'] = 'sqlite'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
