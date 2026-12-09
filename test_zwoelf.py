# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from datetime import datetime

from zwoelf import TZ, check


def t(day, hh, mm):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def p(price, status="open"):
    return {"S1": {"status": status, "e5": price, "e10": False, "diesel": False}}


class RegelTest(unittest.TestCase):
    def run_seq(self, seq):
        state, out = {}, []
        for now, prices in seq:
            out += check(state, prices, now, grace_minutes=10)
        return out

    def test_erhoehung_am_nachmittag_ist_verstoss(self):
        v = self.run_seq([(t(9, 14, 0), p(1.799)), (t(9, 14, 5), p(1.829))])
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["delta_ct"], "3.0")

    def test_erhoehung_um_12_ist_erlaubt(self):
        v = self.run_seq([(t(9, 11, 55), p(1.759)), (t(9, 12, 5), p(1.829)),
                          (t(9, 12, 10), p(1.829))])
        self.assertEqual(v, [])

    def test_meldung_kurz_nach_toleranz_basis_vor_ende(self):
        # Letzter Wert um 12:05 (im Fenster) -> Erhöhung um 12:15 nicht sicher zuordenbar
        v = self.run_seq([(t(9, 12, 5), p(1.759)), (t(9, 12, 15), p(1.829))])
        self.assertEqual(v, [])

    def test_senkung_ist_erlaubt(self):
        v = self.run_seq([(t(9, 15, 0), p(1.829)), (t(9, 15, 5), p(1.799))])
        self.assertEqual(v, [])

    def test_wieder_hoch_nach_senkung_ist_verstoss(self):
        v = self.run_seq([(t(9, 15, 0), p(1.829)), (t(9, 15, 5), p(1.799)),
                          (t(9, 18, 0), p(1.829))])
        self.assertEqual(len(v), 1)

    def test_polling_luecke_ueber_12_uhr_kein_fehlalarm(self):
        # Rechner war von 10 Uhr bis 13 Uhr aus
        v = self.run_seq([(t(9, 10, 0), p(1.759)), (t(9, 13, 0), p(1.829))])
        self.assertEqual(v, [])

    def test_oeffnung_mit_hoeherem_preis_wird_markiert(self):
        v = self.run_seq([(t(8, 21, 55), p(1.759)), (t(8, 22, 0), p(1.759, "closed")),
                          (t(9, 6, 0), p(1.789))])
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["note"], "nach_schliessung")
        self.assertEqual(v[0]["day"], "2026-12-08")  # Preistag beginnt um 12 Uhr


if __name__ == "__main__":
    unittest.main()
