import unittest
from unittest.mock import patch

from rag import ask


class AnswerTests(unittest.TestCase):
    @patch("rag.OllamaClient")
    @patch("rag.retrieve")
    def test_repeated_chunks_share_one_source_number(self, retrieve, client):
        retrieve.return_value = [
            {"video_id": key, "title": key.upper(), "text": "excerpt"} for key in ("a", "a", "b")
        ]
        client.return_value.chat.return_value.message.content = "Example"
        answer = ask("Question")
        prompt = client.return_value.chat.call_args.kwargs["messages"][0]["content"]
        self.assertEqual(prompt.count('[Source 1: "A"]'), 2)
        self.assertIn('[Source 2: "B"]', prompt)
        self.assertEqual([s["video_id"] for s in answer["sources"]], ["a", "b"])
