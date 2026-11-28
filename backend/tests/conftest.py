import os
import tempfile

# Point the app at a throwaway data folder BEFORE it's imported, so tests never touch real data.
os.environ["FTC_DATA_DIR"] = tempfile.mkdtemp(prefix="ftc-test-")
