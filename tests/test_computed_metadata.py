import unittest
from unittest.mock import MagicMock, patch

from welearn_database.data.models import WeLearnDocument

from welearn_datastack.modules import computed_metadata


class TestComputedMetadata(unittest.TestCase):
    def setUp(self):
        self.text_en = "This is a simple test sentence. It is written in English."
        self.text_fr = (
            "Ceci est une phrase de test simple. Elle est écrite en français."
        )
        self.text_zh = "这是一句简单的测试语句。它用法语写成"
        self.doc_en = WeLearnDocument(
            id=1,
            url="https://example.org/test_en",
            full_content=self.text_en,
            description="A test document in English.",
        )
        self.doc_fr = WeLearnDocument(
            id=2,
            url="https://example.org/test_fr",
            full_content=self.text_fr,
            description="Un document de test en français.",
        )

    def test_remove_punctuation_removes_all_except_apostrophes(self):
        text = "Hello, world! It's a test."
        result = computed_metadata.remove_punctuation(text)
        self.assertEqual("Hello world It's a test", result)

    def test_lexicon_count_counts_words(self):
        text = "Hello world! This is a test."
        self.assertEqual(computed_metadata.lexicon_count(text), 6)

    def test_syllable_count_en(self):
        count = computed_metadata.syllable_count("Hello world", "en")
        self.assertTrue(isinstance(count, int))
        self.assertTrue(count, 2)

    def test_predict_readability_en(self):
        score = computed_metadata.predict_readability(self.text_en, "en")
        self.assertTrue(80.0 <= float(score) <= 100.0)

    def test_predict_readability_zh(self):
        score = computed_metadata.predict_readability(self.text_zh, "zh")
        self.assertIsNone(score)

    def test_predict_duration_en(self):
        duration = computed_metadata.predict_duration(self.text_en, "en")
        self.assertTrue(duration.isdigit())
        self.assertEqual(duration, "2")

    def test_identify_document_language_sets_lang_and_details(self):
        doc = WeLearnDocument(
            id=3,
            url="https://example.org/test_lang",
            full_content=self.text_en,
            description="A test document in English.",
            details={},
        )
        result = computed_metadata.identify_document_language(doc)
        self.assertEqual(result.lang, "en")
        self.assertIn("content_and_description_lang", result.details)
        self.assertFalse(
            result.details["content_and_description_lang"]["are_different"]
        )

    def test_identify_document_language_detects_difference(self):
        doc = WeLearnDocument(
            id=4,
            url="https://example.org/test_diff",
            full_content=self.text_en,
            description=self.text_fr,
            details={},
        )
        result = computed_metadata.identify_document_language(doc)
        self.assertEqual(result.lang, "en")
        self.assertTrue(result.details["content_and_description_lang"]["are_different"])

    def test_get_lang_detection_sample_removes_urls(self):
        text = (
            "See https://doi.org/10.1038/s41558-022-01383-9 and www.zenon.ngo/en here"
        )

        sample = computed_metadata.get_lang_detection_sample(text)

        self.assertNotIn("doi.org", sample)
        self.assertNotIn("zenon.ngo", sample)
        self.assertIn("See", sample)
        self.assertIn("here", sample)

    def test_get_lang_detection_sample_is_capped(self):
        text = "word " * 10_000

        sample = computed_metadata.get_lang_detection_sample(text)

        self.assertEqual(len(sample), computed_metadata.LANG_DETECTION_MAX_CHARS)

    def test_get_lang_detection_sample_only_urls_keeps_text(self):
        text = "https://www.zenon.ngo"

        self.assertEqual(computed_metadata.get_lang_detection_sample(text), text)

    def test_identify_document_language_uses_start_of_content(self):
        doc = WeLearnDocument(
            id=5,
            url="https://example.org/test_start",
            full_content=self.text_fr * 200 + " " + self.text_en * 2000,
            description=self.text_fr,
            details={},
        )

        result = computed_metadata.identify_document_language(doc)

        self.assertEqual(result.lang, "fr")

    def test_lexicon_count(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(computed_metadata.lexicon_count(text), 7)

    def test_sentence_count(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(computed_metadata.sentence_count(text), 1)

    def test_avg_sentence_length(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(computed_metadata.avg_sentence_length(text), 7.0)

    def test_syllable_count(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(computed_metadata.syllable_count(text, "en"), 10)

    def test_avg_syllables_per_word(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(
            computed_metadata.avg_syllables_per_word(text, "en"),
            1.4285714285714286,
        )

    def test_predict_readability(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(
            computed_metadata.predict_readability(text, "en"),
            "78.87",
        )

    def test_predict_duration(self):
        text = "Hello, World! Isn't it a beautiful day?"
        self.assertEqual(
            computed_metadata.predict_duration(text, "en"),
            "2",
        )

    def test_compute_duration_sets_estimated_reading_time(self):
        doc = WeLearnDocument(
            id=5,
            url="https://example.org/test_duration",
            full_content=self.text_en,
            description="A test document in English.",
            details={},
        )
        result = computed_metadata.compute_duration(doc)
        self.assertIn("duration", result.details)
        self.assertEqual(result.details["duration"], "3")

    def test_compute_duration_sets_estimated_reading_time_strict(self):
        doc = WeLearnDocument(
            id=7,
            url="https://example.org/test_duration_strict",
            full_content=self.text_en,
            description="A test document in English.",
            details={"duration": "5"},
        )
        result = computed_metadata.compute_duration(doc, strict=True)
        self.assertIn("duration", result.details)
        self.assertEqual(result.details["duration"], "3")

    def test_compute_duration_sets_estimated_reading_time_not_strict(self):
        doc = WeLearnDocument(
            id=10,
            url="https://example.org/test_duration_not_strict",
            full_content=self.text_en,
            description="A test document in English.",
            details={"duration": "5"},
        )
        result = computed_metadata.compute_duration(doc, strict=False)
        self.assertIn("duration", result.details)
        self.assertEqual(result.details["duration"], "5")

    def test_compute_readability_sets_readability_score(self):
        doc = WeLearnDocument(
            id=6,
            url="https://example.org/test_readability",
            full_content=self.text_en,
            lang="en",
            description="A test document in English.",
            details={},
        )
        result = computed_metadata.compute_readability(doc)
        self.assertIn("readability", result.details)
        self.assertEqual(result.details["readability"], "93.58")

    def test_compute_readability_sets_readability_score_strict(self):
        doc = WeLearnDocument(
            id=8,
            url="https://example.org/test_readability_strict",
            full_content=self.text_en,
            lang="en",
            description="A test document in English.",
            details={"readability": "50.0"},
        )
        result = computed_metadata.compute_readability(doc, strict=True)
        self.assertIn("readability", result.details)
        self.assertEqual(result.details["readability"], "93.58")

    def test_compute_readability_sets_readability_score_not_strict(self):
        doc = WeLearnDocument(
            id=9,
            url="https://example.org/test_readability_not_strict",
            full_content=self.text_en,
            lang="en",
            description="A test document in English.",
            details={"readability": "50.0"},
        )
        result = computed_metadata.compute_readability(doc, strict=False)
        self.assertIn("readability", result.details)
        self.assertEqual(result.details["readability"], "50.0")
