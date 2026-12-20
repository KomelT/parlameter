import unittest

from scripts.collect_komen_materials import extract_materials


def attachment(number, name):
    return f'<p><a href="/mma/{name}/{number:014d}/">{name}</a></p>'


def article(contents):
    return f'<main>{attachment(8, "Zunaj.pdf")}<div class="news-content">{contents}</div></main>'


class CollectKomenMaterialsTest(unittest.TestCase):
    def test_exact_agenda_assignments_and_unrelated_final_minutes(self):
        rows = extract_materials(
            article(
                attachment(1, "Sklic.pdf")
                + "<p>1. Predlog odloka;</p>"
                + attachment(2, "Predlog.pdf")
                + "<p>Dopolnjeni predlog 23. 2. 2026</p>"
                + attachment(3, "Dopolnitev.pdf")
                + "<p>2. Drug naslov po spremembi;</p>"
                + attachment(4, "Drugo.pdf")
                + "<p>3. Proračun;</p>"
                + attachment(5, "Zapisnik odbora.pdf")
                + attachment(6, "Proračun.pdf")
                + attachment(7, "Zapisnik seje.pdf")
            ),
            ["Predlog odloka", "Prvotni naslov", "Proračun"],
        )
        self.assertEqual([r.get("agenda_order") for r in rows], [None, 1, 1, None, 3, 3, None])

    def test_repeated_attachment_is_not_assigned_ambiguously(self):
        repeated = attachment(1, "Poročilo.pdf")
        rows = extract_materials(
            article("<p>1. Prva točka</p>" + repeated + "<p>2. Druga točka</p>" + repeated),
            ["Prva točka", "Druga točka"],
        )
        self.assertEqual(len(rows), 1)
        self.assertNotIn("agenda_order", rows[0])
        reviewed = [{**rows[0], "agenda_order": 2}]
        self.assertEqual(
            extract_materials(article(repeated), ["Prva točka", "Druga točka"], reviewed)[0]["agenda_order"],
            2,
        )


if __name__ == "__main__":
    unittest.main()
