import ast
import os
import unittest


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, "scripts", "bootstrap_history.py")


class TestBootstrapHistory(unittest.TestCase):
    def test_pandas_import_matches_default_branch(self):
        with open(SCRIPT, "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source)
        has_pd = any(
            isinstance(node, ast.Import)
            and any(alias.name == "pandas" and alias.asname == "pd"
                    for alias in node.names)
            for node in tree.body
        )
        self.assertTrue(has_pd, "bootstrap_history.py 必须顶层 import pandas as pd")
        self.assertIn("pd.DataFrame()", source)


if __name__ == "__main__":
    unittest.main()
