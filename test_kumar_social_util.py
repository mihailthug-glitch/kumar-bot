import base64
import unittest

from kumar_gameplay import RuleError
from kumar_social_util import MAX_VIDEO_BYTES, validate_attachment
from kumar_messenger import MAX_E2E_LEN


class MessengerVideoAttachmentTests(unittest.TestCase):
    def test_mp4_video_is_accepted_as_file_attachment(self):
        # Minimal ISO BMFF/MP4 header with the required ftyp signature.
        raw = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
        result = validate_attachment("file", {
            "mime": "video/mp4",
            "name": "clip.mp4",
            "data": base64.b64encode(raw).decode("ascii"),
        })
        self.assertEqual(result["mime"], "video/mp4")
        self.assertEqual(result["name"], "clip.mp4")
        self.assertEqual(base64.b64decode(result["data"]), raw)

    def test_invalid_video_signature_is_rejected(self):
        with self.assertRaises(RuleError):
            validate_attachment("file", {
                "mime": "video/mp4",
                "name": "not-a-video.mp4",
                "data": base64.b64encode(b"not an mp4").decode("ascii"),
            })

    def test_video_size_and_e2e_envelope_limits_are_explicit(self):
        self.assertEqual(MAX_VIDEO_BYTES, 450_000)
        self.assertGreaterEqual(MAX_E2E_LEN, 900_000)

    def test_video_larger_than_limit_is_rejected(self):
        raw = b"\x00\x00\x00\x18ftypisom" + (b"x" * (MAX_VIDEO_BYTES - 8))
        with self.assertRaises(RuleError):
            validate_attachment("file", {
                "mime": "video/mp4",
                "name": "too-large.mp4",
                "data": base64.b64encode(raw).decode("ascii"),
            })


if __name__ == "__main__":
    unittest.main()
