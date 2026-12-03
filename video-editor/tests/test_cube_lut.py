"""Strict tests for imported 3D .cube LUT files."""

import unittest

try:
    from cube_lut import CubeLutError, parse_cube_lut
except ImportError:
    CubeLutError = ValueError
    parse_cube_lut = None


def valid_cube(size=2):
    rows = [
        "# test LUT",
        'TITLE "tiny identity"',
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0 0 0",
        "DOMAIN_MAX 1 1 1",
    ]
    rows.extend("0.0 0.0 0.0" for _ in range(size ** 3))
    return ("\n".join(rows) + "\n").encode("ascii")


@unittest.skipIf(parse_cube_lut is None, "Cube LUT parser implementation is not present yet")
class CubeLutParserTests(unittest.TestCase):
    def test_parses_valid_three_dimensional_cube_and_domain(self):
        parsed = parse_cube_lut(valid_cube())
        self.assertEqual(parsed["size"], 2)
        self.assertEqual(parsed["title"], "tiny identity")
        self.assertEqual(parsed["domain_min"], (0.0, 0.0, 0.0))
        self.assertEqual(parsed["domain_max"], (1.0, 1.0, 1.0))
        self.assertEqual(len(parsed["values"]), 8)

    def test_rejects_binary_or_nul_content(self):
        for payload in (b"\x00LUT_3D_SIZE 2", b"\xffLUT_3D_SIZE 2"):
            with self.subTest(payload=payload), self.assertRaises(CubeLutError):
                parse_cube_lut(payload)

    def test_rejects_missing_or_duplicate_size_header(self):
        with self.assertRaises(CubeLutError):
            parse_cube_lut(b"0 0 0\n")
        with self.assertRaises(CubeLutError):
            parse_cube_lut(valid_cube().replace(
                b"LUT_3D_SIZE 2", b"LUT_3D_SIZE 2\nLUT_3D_SIZE 2"
            ))

    def test_rejects_dimensions_outside_supported_range(self):
        for size in ("1", "66", "2.5", "two"):
            with self.subTest(size=size), self.assertRaises(CubeLutError):
                parse_cube_lut(f"LUT_3D_SIZE {size}\n".encode("ascii"))

    def test_rejects_wrong_number_of_rgb_entries(self):
        with self.assertRaises(CubeLutError):
            parse_cube_lut(valid_cube().rsplit(b"\n", 2)[0] + b"\n")

    def test_rejects_non_finite_rgb_values(self):
        payload = valid_cube().replace(b"0.0 0.0 0.0", b"nan 0.0 0.0", 1)
        with self.assertRaises(CubeLutError):
            parse_cube_lut(payload)

    def test_rejects_unsupported_directives(self):
        payload = valid_cube().replace(b"LUT_3D_SIZE 2", b"LUT_1D_SIZE 2")
        with self.assertRaises(CubeLutError):
            parse_cube_lut(payload)

    def test_rejects_invalid_or_reversed_domain(self):
        payload = valid_cube().replace(b"DOMAIN_MAX 1 1 1", b"DOMAIN_MAX 0 1 1")
        with self.assertRaises(CubeLutError):
            parse_cube_lut(payload)

    def test_rejects_oversized_file_before_parsing(self):
        with self.assertRaises(CubeLutError):
            parse_cube_lut(b"#" + b"x" * (16 * 1024 * 1024 + 1))

    def test_rejects_data_before_headers_and_malformed_rgb_rows(self):
        with self.assertRaises(CubeLutError):
            parse_cube_lut(b"0 0 0\nLUT_3D_SIZE 2\n")
        malformed = valid_cube().replace(b"0.0 0.0 0.0", b"0.0 0.0", 1)
        with self.assertRaises(CubeLutError):
            parse_cube_lut(malformed)


class CubeLutParserRedPhaseTests(unittest.TestCase):
    def test_cube_lut_parser_entrypoint_exists(self):
        self.assertTrue(
            callable(parse_cube_lut),
            "Expected cube_lut.parse_cube_lut to validate untrusted .cube file bytes.",
        )


if __name__ == "__main__":
    unittest.main()
