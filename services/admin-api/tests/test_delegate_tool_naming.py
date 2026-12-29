"""The admin compiler must emit runtime-registerable delegate tool names."""
import re
import unittest

from app.business_packs.compiler import delegate_tool_name


class DelegateToolNamingTests(unittest.TestCase):
    def test_delegate_tool_name_normalises_hyphenated_agent_key(self):
        name = delegate_tool_name('web-scout')
        self.assertEqual(name, 'delegate_to_web_scout')
        self.assertIsNotNone(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,127}', name))

    def test_delegate_tool_name_keeps_plain_key_unchanged(self):
        self.assertEqual(delegate_tool_name('researcher'), 'delegate_to_researcher')


if __name__ == '__main__':
    unittest.main()