"""pc_control/squeeze.py: pure functions, no windows are opened."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc_control import squeeze


class Squeeze(unittest.TestCase):
    def setUp(self):
        squeeze._seen.clear()
        os.environ.pop("PC_CONTROL_SQUEEZE", None)

    def test_noise_is_folded(self):
        got = squeeze.text("\x1b[32mok\x1b[0m   \r\n10%\r50%\r100%\n" + "retry\n" * 6 + "\n\n\n\nend")
        self.assertEqual(got, "ok\n100%\nretry\n(the line above, 6 times in a row)\n\n\nend")

    def test_short_runs_and_indentation_stay(self):
        s = "  a\n  a\n  a\n\tb"
        self.assertEqual(squeeze.text(s), s)

    def body(self, n=60):
        return "\n".join(f"[{i}:Element number {i}]" for i in range(n))

    def test_same_look_is_short_once_then_whole(self):
        b = self.body()
        self.assertIsNone(squeeze.repeat(1, b))
        self.assertIn("same elements", squeeze.repeat(1, b))
        self.assertIsNone(squeeze.repeat(1, b))             # asked again: the whole list

    def test_small_change_sends_only_the_difference(self):
        b = self.body()
        squeeze.repeat(1, b)
        got = squeeze.repeat(1, b.replace("number 7]", "number seven]"))
        self.assertIn("- [7:Element number 7]", got)
        self.assertIn("+ [7:Element number seven]", got)
        self.assertNotIn("number 8]", got)

    def test_reordering_is_never_the_same(self):
        b = self.body()
        squeeze.repeat(1, b)
        lines = b.split("\n"); lines[3], lines[4] = lines[4], lines[3]
        got = squeeze.repeat(1, "\n".join(lines))
        self.assertNotIn("same elements", got)
        self.assertIn("after «[2:Element number 2]»", got)

    def test_big_change_short_text_and_other_windows_are_whole(self):
        squeeze.repeat(1, self.body())
        self.assertIsNone(squeeze.repeat(1, self.body().replace("Element", "Item")))
        self.assertIsNone(squeeze.repeat(2, self.body()))
        squeeze.repeat(3, "[1:OK]")
        self.assertIsNone(squeeze.repeat(3, "[1:OK]"))

    def test_off_switch(self):
        os.environ["PC_CONTROL_SQUEEZE"] = "0"
        s = "a  \n" * 9
        self.assertEqual(squeeze.text(s), s)
        squeeze.repeat(1, self.body())
        self.assertIsNone(squeeze.repeat(1, self.body()))
        os.environ.pop("PC_CONTROL_SQUEEZE")


class Bounded(unittest.TestCase):
    def test_only_the_last_windows_are_remembered(self):
        squeeze._seen.clear()
        for key in range(1500):
            squeeze.repeat(key, "[1:OK]")
        self.assertEqual(len(squeeze._seen), squeeze._SEEN_MAX)
        self.assertIn(1499, squeeze._seen)


if __name__ == "__main__":
    unittest.main()
