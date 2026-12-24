"""Everything here runs against a throwaway data folder, never the real one.

Run from backend/ with `uv run python -m unittest`.
"""

import os
import tempfile

os.environ["COTEJO_DATA_DIR"] = tempfile.mkdtemp(prefix="cotejo_test_")
os.environ.pop("COTEJO_DB_PATH", None)
os.environ["COTEJO_ZOTERO_URL"] = "http://127.0.0.1:9"  # nothing listens there: the Zotero open on this computer is the user's
os.environ["COTEJO_DEEPL_URL"] = "http://127.0.0.1:9"
