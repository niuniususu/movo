"""Regression: hyphenated sub-agent keys must produce callable delegate tools."""
import unittest
from types import SimpleNamespace

from app.dsh_runtime.profile.compiler import ModelProfileCompiler


AGENT = {
    'key': 'travel-roadbook',
    'tool_allowlist': ['ui_block', 'delegate_to_web-scout'],
    'sub_agents': [{'key': 'web-scout', 'name': '联网研究员', 'description': '联网检索与网页阅读'}],
}


def _tools():
    return (SimpleNamespace(name='ui_block', restricted=False),)


class DelegateToolAliasTests(unittest.TestCase):
    def test_legacy_hyphen_allowlist_exposes_canonical_delegate_tool(self):
        out = ModelProfileCompiler._apply_agent_tool_policy(_tools(), AGENT)
        names = [t.name for t in out]
        self.assertIn('ui_block', names)
        self.assertIn('delegate_to_web_scout', names)
        self.assertNotIn('delegate_to_web-scout', names)

    def test_canonical_allowlist_still_works(self):
        agent = dict(AGENT, tool_allowlist=['ui_block', 'delegate_to_web_scout'])
        out = ModelProfileCompiler._apply_agent_tool_policy(_tools(), agent)
        self.assertIn('delegate_to_web_scout', [t.name for t in out])

    def test_allowlist_without_delegate_hides_it(self):
        agent = dict(AGENT, tool_allowlist=['ui_block'])
        out = ModelProfileCompiler._apply_agent_tool_policy(_tools(), agent)
        self.assertEqual([t.name for t in out], ['ui_block'])

    def test_prompt_delegate_names_are_normalised_to_registered_tool_names(self):
        agent = {
            'instructions': '调用 delegate_to_web-scout 查询资料；不要调用 delegate_to_web_scout_v2。',
            'sub_agents': AGENT['sub_agents'],
        }
        text = ModelProfileCompiler._agent_instructions(agent)
        self.assertIn('delegate_to_web_scout', text)
        self.assertNotIn('delegate_to_web-scout', text)
        self.assertIn('delegate_to_web_scout_v2', text)


if __name__ == '__main__':
    unittest.main()