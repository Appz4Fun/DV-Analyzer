import unittest

from scripts.dv_analyze import classify


def scan(active, mel=0):
    return dict(status="ok", total_rpus=200, base_frames=200, complete_stream=True,
                fel_frames=200-mel, mel_frames=mel, rpu_classification_counts={
                    "profile=7|el_type=FEL|disable_residual_flag=False": 200-mel,
                    "profile=7|el_type=MEL|disable_residual_flag=False": mel},
                residual_check=dict(decoded_frames=200, non_neutral_frames=active,
                                    neutral_frames=200-active, pixel_format="yuv420p10le",
                                    neutral_sample_value=512, ffmpeg_errors=""))


class TestClassification(unittest.TestCase):
    def test_labels(self):
        for active, mel, expected in [(0, 0, "FEL – Flat"), (1, 0, "FEL – Sparse"),
                                      (2, 0, "FEL – Active"), (200, 200, "MEL"), (0, 1, "Mixed")]:
            self.assertEqual(classify(scan(active, mel)), expected)

    def test_incomplete(self):
        for change in [dict(status="error"), dict(base_frames=199), dict(complete_stream=False),
                       dict(rpu_classification_counts={"profile=8": 200}), dict(residual_check=None),
                       dict(mel_frames=1), dict(residual_check={"ffmpeg_errors": "error"})]:
            self.assertEqual(classify(scan(0) | change), "Unverified")
