"""Stage allowlist normalisation for hyphenated delegate tool tokens."""
import unittest

from app.business_pack_runtime.guard import _canonical_tool, _stage_view


class DelegateGuardAliasTests(unittest.TestCase):
    def test_hyphenated_delegate_token_is_canonicalised(self):
        self.assertEqual(_canonical_tool('delegate_to_web-scout'), 'delegate_to_web_scout')

    def test_other_tool_tokens_are_untouched(self):
        self.assertEqual(_canonical_tool('call_business_agent'), 'call_business_agent')
        self.assertEqual(_canonical_tool('web-search'), 'web-search')

    def test_stage_view_advertises_callable_tool_names(self):
        view = _stage_view({'title': '阶段', 'tools': ['ui_block', 'delegate_to_web-scout']})
        self.assertEqual(view['tools'], ['ui_block', 'delegate_to_web_scout'])


if __name__ == '__main__':
    unittest.main()