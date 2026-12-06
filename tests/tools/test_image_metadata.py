# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/image_metadata.py: images must not say whose computer made them (standard library only).

Blender writes render metadata into JPEG comments, among them the .blend's full path (C:\\Users\\<name>\\...).
The real thing is tested in tests/blender/test_docs_images.py; these are hand-made files covering each case."""

import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import image_metadata  # noqa: E402

FAKE_LOCAL_PATH = b"C:\\Users\\someone\\AppData\\Local\\Temp\\private_project.blend"


def seg(marker, payload):
    return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


JFIF = seg(0xE0, b"JFIF\0\x01\x01\x01\x00H\x00H\x00\x00")
ICC = seg(0xE2, b"ICC_PROFILE\0\x01\x01mntrRGB XYZ acsp sRGB CC0")
TABLES = seg(0xDB, b"\x00" + bytes(range(64))) + seg(0xC0, b"\x08\x00\x10\x00\x10\x01\x01\x11\x00") + \
    seg(0xC4, b"\x00" + bytes(16))
SOS = seg(0xDA, b"\x01\x01\x00\x00\x3f\x00")
SCAN = b"\x12\x34\xff\x00\x56\xff\xd0\x78\x9a"  # pixel data with a stuffed 0xFF00 and a restart marker in it
BLENDER_COMMENTS = seg(0xFE, b"Blender:File:" + FAKE_LOCAL_PATH) + seg(0xFE, b"Blender:Date:2026/12/06 23:10:30")
EXIF = seg(0xE1, b"Exif\0\0MM\0*\0\0\0\x08")
NEOGEO = seg(0xE1, b"NeoGeo\0\0\0Z")


def jpeg(*extra, icc=ICC, scans=1, between=b"", tail=b""):
    body = b"\xff\xd8" + JFIF + icc + b"".join(extra) + TABLES + SOS + SCAN
    for _ in range(scans - 1):  # a progressive JPEG has several scans, and segments may sit between them
        body += between + SOS + SCAN
    return body + b"\xff\xd9" + tail


def chunk(kind, data):
    return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")


IHDR = chunk(b"IHDR", b"\0\0\0\x01\0\0\0\x01\x08\x02\0\0\0")
IDAT = chunk(b"IDAT", zlib.compress(b"\0\xff\0\0"))
IEND = chunk(b"IEND", b"")
SRGB_PROFILE = chunk(b"iCCP", b"sRGB\0\0" + zlib.compress(b"mntrRGB XYZ acsp sRGB CC0"))


def png(*extra, icc=SRGB_PROFILE):
    return image_metadata.PNG_SIGNATURE + IHDR + icc + b"".join(extra) + IDAT + IEND


class TestImageMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def file(self, data, name="image.jpg"):
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        return path

    def assert_not_repeated(self, leaks):
        text = " ".join(leaks)
        for word in ("someone", "Users", "private_project", "AppData", "2026"):
            self.assertNotIn(word, text)  # reports never repeat the metadata, so CI logs do not publish it

    def test_clean_jpeg(self):
        path = self.file(jpeg())
        self.assertEqual(image_metadata.find_leaks(path), [])
        self.assertEqual(image_metadata.strip(path), [])
        self.assertEqual(path.read_bytes(), jpeg())

    def test_blender_render_comments_are_found_and_removed(self):
        path = self.file(jpeg(NEOGEO, BLENDER_COMMENTS, EXIF))
        leaks = image_metadata.find_leaks(path)
        self.assertEqual(len(leaks), 4, leaks)
        self.assertEqual(sum("JPEG comment (COM)" in leak for leak in leaks), 2)
        self.assertTrue(any("APP1 segment (NeoGeo)" in leak for leak in leaks))
        self.assertTrue(any("APP1 segment (Exif)" in leak for leak in leaks))
        self.assert_not_repeated(leaks)
        self.assertEqual(len(image_metadata.strip(path)), 4)
        self.assertEqual(path.read_bytes(), jpeg())  # everything else, pixel data included, byte for byte
        self.assertEqual(image_metadata.find_leaks(path), [])

    def test_comment_between_scans(self):
        path = self.file(jpeg(scans=2, between=BLENDER_COMMENTS))
        self.assertEqual(len(image_metadata.find_leaks(path)), 2)
        image_metadata.strip(path)
        self.assertEqual(path.read_bytes(), jpeg(scans=2))

    def test_data_after_the_image(self):
        path = self.file(jpeg(tail=FAKE_LOCAL_PATH))
        self.assertEqual(image_metadata.find_leaks(path), [f"data after the end of the image, {len(FAKE_LOCAL_PATH)} bytes"])
        image_metadata.strip(path)
        self.assertEqual(path.read_bytes(), jpeg())

    def test_local_path_inside_kept_colour_profile(self):
        data = jpeg(icc=seg(0xE2, b"ICC_PROFILE\0\x01\x01desc " + FAKE_LOCAL_PATH))
        path = self.file(data)
        leaks = image_metadata.find_leaks(path)
        self.assertEqual(len(leaks), 1)
        self.assertIn("looks like a local path", leaks[0])
        self.assert_not_repeated(leaks)
        with self.assertRaises(ValueError):
            image_metadata.strip(path)
        self.assertEqual(path.read_bytes(), data)  # left as it was

    def test_png_text_chunks_are_found_and_removed(self):
        extra = [chunk(b"tEXt", b"Comment\0" + FAKE_LOCAL_PATH), chunk(b"iTXt", b"Source\0\0\0\0\0" + FAKE_LOCAL_PATH),
                 chunk(b"tIME", b"\x07\xea\x0c\x06\x17\x0a\x1e"), chunk(b"eXIf", b"MM\0*\0\0\0\x08"),
                 chunk(b"pHYs", b"\0\0\x0b\x12\0\0\x0b\x12\x01")]
        path = self.file(png(*extra), "image.png")
        leaks = image_metadata.find_leaks(path)
        self.assertEqual([leak.split(" chunk")[0] for leak in leaks], ["PNG tEXt", "PNG iTXt", "PNG tIME", "PNG eXIf"])
        self.assert_not_repeated(leaks)
        image_metadata.strip(path)
        self.assertEqual(path.read_bytes(), png(extra[-1]))  # pHYs (pixel size) stays
        self.assertEqual(image_metadata.find_leaks(path), [])

    def test_png_local_path_inside_colour_profile(self):
        path = self.file(png(icc=chunk(b"iCCP", b"x\0\0" + zlib.compress(b"desc " + FAKE_LOCAL_PATH))), "image.png")
        self.assertIn("looks like a local path", image_metadata.find_leaks(path)[0])
        with self.assertRaises(ValueError):
            image_metadata.strip(path)

    def test_not_an_image(self):
        with self.assertRaises(ValueError):
            image_metadata.find_leaks(self.file(b"GIF89a", "image.gif"))

    def test_command_line(self):
        leaky, clean = self.file(jpeg(BLENDER_COMMENTS), "a.jpg"), self.file(jpeg(), "b.jpg")
        self.assertEqual(image_metadata.main(["check", str(clean)]), 0)
        self.assertEqual(image_metadata.main(["check", str(leaky)]), 1)
        self.assertEqual(image_metadata.main(["strip", str(leaky)]), 0)
        self.assertEqual(leaky.read_bytes(), jpeg())

    def test_documentation_images_are_clean(self):
        images = sorted((ROOT / "docs" / "images").glob("*.*"))
        self.assertTrue(images)
        for image in images:
            with self.subTest(image=image.name):
                self.assertEqual(image_metadata.find_leaks(image), [])
                self.assertNotIn(b"Blender:", image.read_bytes())


if __name__ == "__main__":
    unittest.main()
