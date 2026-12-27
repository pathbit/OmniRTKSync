"""Testes unitários de normalização de datas para OmniRoute."""

import unittest
from omni_rtksync.normalizer import parse_expiry_to_ms


class TestNormalizer(unittest.TestCase):
    def test_parse_expiry_iso_string(self):
        iso = "2026-09-12T12:00:00Z"
        ms = parse_expiry_to_ms(iso)
        self.assertIsNotNone(ms)
        self.assertGreater(ms, 1700000000000)

    def test_parse_expiry_numeric_string(self):
        ms_str = "1789000000000"
        ms = parse_expiry_to_ms(ms_str)
        self.assertEqual(ms, 1789000000000)

    def test_parse_expiry_seconds_int(self):
        sec = 1789000000
        ms = parse_expiry_to_ms(sec)
        self.assertEqual(ms, 1789000000000)

    def test_parse_expiry_invalid(self):
        self.assertIsNone(parse_expiry_to_ms(None))
        self.assertIsNone(parse_expiry_to_ms(""))
        self.assertIsNone(parse_expiry_to_ms("invalido"))
        self.assertIsNone(parse_expiry_to_ms(-10))


class TestANumberThatIsNotAnInstant(unittest.TestCase):
    """Infinito, NaN ou um inteiro grande demais para um float não levantam: não são um instante."""

    def test_the_parser_answers_none(self):
        from omni_rtksync.models import to_epoch_ms

        for valor in (10 ** 400, -(10 ** 400), float("inf"), float("-inf"), float("nan"), "inf", "-inf", "nan", "1e999", "9" * 400):
            with self.subTest(valor=str(valor)[:12]):
                self.assertIsNone(parse_expiry_to_ms(valor))
                self.assertIsNone(to_epoch_ms(valor))


class TestABooleanIsNotAnInstant(unittest.TestCase):
    """True é um int em Python: lido como o segundo 1 de 1970, a credencial contava como vencida e a trava como expirada."""

    def test_the_parser_answers_none(self):
        from omni_rtksync.models import to_epoch_ms

        for valor in (True, False):
            with self.subTest(valor=valor):
                self.assertIsNone(parse_expiry_to_ms(valor))
                self.assertIsNone(to_epoch_ms(valor))


if __name__ == "__main__":
    unittest.main()
