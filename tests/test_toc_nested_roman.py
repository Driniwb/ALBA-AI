"""Regression for Article 1 nested Roman subpoints and OJ PDF line wraps.

Uses synthetic phrases modelled on legal numbering patterns; the user's full
PDF is not committed to the repository.
"""
import unittest
from toc_units import split_toc_units


class NestedLegalPointsTests(unittest.TestCase):
    def test_multilevel_roman_points_and_top_level_letter_i_are_unique(self):
        source = "\n".join([
            "DRAFT DECISION",
            "HAS ADOPTED THIS DECISION:",
            "Article 1",
            "Definitions",
            "1. For the purposes of this Decision:",
            "(a) 'Agreement' means a legal agreement;",
            "(b) 'Regulation' means the applicable Regulation;",
            "(c) 'implementing Regulation' means the implementing act;",
            "(d) 'Member State' means a Member State;",
            "(e) 'worker' means:",
            "(i) an employee in a Member State;",
            "(ii) an employee in Albania;",
            "(f) 'family member' means:",
            "(i) a member within the meaning of EU law;",
            "(ii) a member within national law;",
            "(g) 'legislation' means:",
            "(i) the applicable national legislation;",
            "(ii) the relevant Albanian legislation;",
            "(h) 'benefits' means:",
            "- old-age pensions;",
            "- family allowances;",
            "(i) 'exportable benefits' means:",
            "(i) in relation to the Member States:",
            "- old-age pensions;",
            "(ii) in relation to Albania:",
            "- the equivalent national benefits;",
            "2. Other terms shall have the meaning assigned to them:",
            "(a) in the Regulation;",
            "(b) in the legislation of Albania.",
        ])
        units = split_toc_units(source)
        refs = [u.reference for u in units
                if u.reference != "Introductory text / recitals"]
        self.assertEqual(refs, [
            "1.1", "1.1.a", "1.1.b", "1.1.c", "1.1.d",
            "1.1.e", "1.1.e.i", "1.1.e.ii",
            "1.1.f", "1.1.f.i", "1.1.f.ii",
            "1.1.g", "1.1.g.i", "1.1.g.ii",
            "1.1.h", "1.1.i", "1.1.i.i", "1.1.i.ii",
            "1.2", "1.2.a", "1.2.b",
        ])
        self.assertEqual(len(refs), len(set(refs)))
        self.assertEqual("\n".join(u.text for u in units), source)

    def test_wrapped_cross_references_remain_in_previous_letter(self):
        source = "\n".join([
            "Article 2",
            "Persons covered",
            "This Decision shall apply to:",
            "(a) workers employed in a Member State;",
            "(b) family members referred to in point",
            "(a) provided that they are resident with the worker;",
            "(c) workers employed in Albania;",
            "(d) family members referred to in point",
            "(c) provided that they are resident with the worker.",
            "Article 3",
            "Equality",
            "1. Workers shall enjoy equal treatment.",
        ])
        units = split_toc_units(source)
        refs = [u.reference for u in units]
        self.assertEqual(refs, ["2.a", "2.b", "2.c", "2.d", "3.1"])
        self.assertIn("(a) provided", units[1].text)
        self.assertIn("(c) provided", units[3].text)
        self.assertEqual("\n".join(u.text for u in units), source)

    def test_direct_roman_items_without_letter_parent_have_sibling_refs(self):
        source = "\n".join([
            "Article 4",
            "Exportable benefits",
            "1. A person may reside:",
            "(i) in the territory of a Member State;",
            "(ii) in the territory of Albania.",
            "2. Other rules shall apply.",
        ])
        self.assertEqual(
            [u.reference for u in split_toc_units(source)],
            ["4.1", "4.1.i", "4.1.ii", "4.2"],
        )

    def test_nonwrapped_repeated_letter_remains_an_error(self):
        source = "\n".join([
            "Article 1",
            "1. The following rules apply:",
            "(a) First obligation.",
            "(b) Second obligation.",
            "(a) Unexplained repeated list marker.",
        ])
        with self.assertRaisesRegex(ValueError, "Ambiguous repeated"):
            split_toc_units(source)


if __name__ == "__main__":
    unittest.main()
