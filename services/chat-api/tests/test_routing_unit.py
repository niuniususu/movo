"""Pure-logic tests for default-chat -> business-agent intent routing."""
from __future__ import annotations

import unittest

from app.business_agents import _intent_documents, _candidate_score, pick_routing_candidate, routing_metadata


def _candidate(name, keywords, examples=(), capabilities=(), description=''):
    agent = {
        'name': name,
        'description': description,
        'entry': {
            'routing': {'enabled': True, 'keywords': list(keywords)},
            'examples': list(examples),
            'capabilities': [{'title': t, 'description': d, 'prompt': p} for t, d, p in capabilities],
        },
    }
    meta = routing_metadata(agent)
    meta['documents'] = _intent_documents(agent, meta)
    return {'agent': agent, 'meta': meta}


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [
            _candidate(
                '视觉设计师',
                ['海报', '封面', '配图', '主视觉', '视觉设计', '做一张图', '设计一张'],
                examples=['帮我给云南 5 天 4 晚慢游线路做一张旅行海报，主标题「云南慢游」，亮点苍山洱海、丽江古城。'],
                capabilities=[('云南旅行海报', '按所选风格与比例生成一张旅行主题海报，先在设计配置抽屉确认。', '生成海报')],
                description='面向旅游、科技产品、餐饮美食与社媒营销的通用视觉设计 Agent：先确认需求，再生成图片。',
            ),
            _candidate(
                '路书规划师',
                ['路书', '行程规划', '旅行攻略'],
                examples=['帮我规划一次云南旅行：从杭州出发，2027年3月18日出发，5天4晚，2人同行，预算舒适，节奏轻松。'],
            ),
        ]

    def test_generic_table_request_does_not_route_to_image_designer(self):
        text = '帮我做一个 表格 盘点今年 最热门的游戏榜单'
        self.assertIsNone(pick_routing_candidate(self.candidates, text))

    def test_short_message_sharing_one_bigram_does_not_route(self):
        self.assertIsNone(pick_routing_candidate(self.candidates, '帮我生成一个图表'))
        self.assertIsNone(pick_routing_candidate(self.candidates, '做个表格'))

    def test_explicit_keyword_still_routes(self):
        picked = pick_routing_candidate(self.candidates, '帮我做一张云南旅行海报')
        self.assertEqual(picked['name'], '视觉设计师')

    def test_agent_name_still_routes(self):
        picked = pick_routing_candidate(self.candidates, '请让路书规划师帮我看看')
        self.assertEqual(picked['name'], '路书规划师')

    def test_near_verbatim_example_prompt_routes(self):
        text = '帮我规划一次云南旅行：从杭州出发，2027年3月18日出发，5天4晚，2人同行，预算舒适，节奏轻松。'
        picked = pick_routing_candidate(self.candidates, text)
        self.assertEqual(picked['name'], '路书规划师')

    def test_keyword_documents_are_not_used_for_fuzzy_overlap(self):
        candidate = self.candidates[0]
        self.assertNotIn('做一张图', candidate['meta']['documents'])
        score, qualifies = _candidate_score('帮我做一个 表格 盘点今年 最热门的游戏榜单', candidate['agent'], candidate['meta'])
        self.assertFalse(qualifies)


if __name__ == '__main__':
    unittest.main()