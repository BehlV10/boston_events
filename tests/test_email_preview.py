"""The email preview is the intro's first sentence, not cut off at "Jr." or "Mt."."""
import importlib.util
import os
import unittest

# Loaded by path: putting scripts/ on sys.path would shadow tests/ modules of the same name.
_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "reddit_to_email.py")
_spec = importlib.util.spec_from_file_location("reddit_to_email_preview", _PATH)
rte = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rte)


class Preview(unittest.TestCase):
    def test_abbreviations_are_not_sentence_ends(self):
        s = "This weekend Tito Puente Jr. brings mambo to Somerville, and Mt. Joy play St. Ann's. More below."
        self.assertEqual(rte.first_sentence(s),
                         "This weekend Tito Puente Jr. brings mambo to Somerville, and Mt. Joy play St. Ann's.")

    def test_initials_and_plain_sentences(self):
        self.assertEqual(rte.first_sentence("J. Cole is in town! Go."), "J. Cole is in town!")
        self.assertEqual(rte.first_sentence("No full stop here"), "No full stop here")

    def test_subject_and_preview(self):
        _, preview = rte.subject_and_preview("Weekend", "Hi Boston! This weekend Tito Puente Jr. plays. More.")
        self.assertEqual(preview, "This weekend Tito Puente Jr. plays.")


if __name__ == "__main__":
    unittest.main()
