import logging
import unittest

from slackv3.markdown import slack_markdown_converter

log = logging.getLogger(__name__)


class SlackMarkdownTests(unittest.TestCase):
    def testSlackMarkdownConverter(self):
        md = slack_markdown_converter()
        markdown = md.convert("**hello** [link](http://to.site/path)")
        self.assertEqual(markdown, "*hello* <http://to.site/path|link>")

    def testSlackMarkdownConverterCases(self):
        md = slack_markdown_converter()
        cases = [
            ("plain text", "plain text"),
            ("foo_bar_baz", "foo_bar_baz"),
            ("<@U12345> <#C12345|general>", "<@U12345> <#C12345|general>"),
            (
                "**bold** _italic_ `code` [link](https://example.com)",
                "*bold* _italic_ `code` <https://example.com|link>",
            ),
            ("*already slack bold*", "_already slack bold_"),
            (
                "<https://example.com|Slack link>",
                "https://example.com|Slack link (https://example.com|Slack link)",
            ),
            ("```\ncode\n```", "code"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(md.convert(raw), expected)
