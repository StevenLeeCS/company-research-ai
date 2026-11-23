"""Presentation regressions: website navigation, monetary units and card rows."""
from copy import deepcopy
import unittest

from company_research.html_render import render_html
from company_research.publication import publishable_profile
from html_assertions import metric_value
from html_dom import Document, Element
from test_release_v1 import v1_fixture


class DisplayStability(unittest.TestCase):
    def setUp(self):
        _, self.profile, _ = v1_fixture()

    def metric(self, key):
        return next(item for item in self.profile['basic_info'] if item['key'] == key)

    def test_coverage_value_and_time_are_separate_rows_even_without_numeric_markup(self):
        for value in (['美国'], ['美国', '日本', '韩国'], ['美国', '日本', '韩国', '德国', '法国'],
                      ['美国', '日本', '韩国', '德国', '法国', '加拿大'], '-'):
            with self.subTest(value=value):
                self.metric('sales_coverage').update(value=value)
                doc = Document(render_html(self.profile)).root
                cell = doc.find(id='metric-sales_coverage').find(tag='dd')
                children = [n for n in cell.children if isinstance(n, Element)]
                self.assertEqual(children[0].tag, 'div')
                self.assertIn('metric-primary', children[0].attrs.get('class', '').split())
                self.assertEqual(children[1].tag, 'small')
                self.assertIn('metric-period', children[1].attrs.get('class', '').split())
                self.assertNotIn('资料截至', children[0].text())
                self.assertIn(self.profile['research_as_of'], children[1].text())

    def test_header_normalizes_known_official_domain_without_mutating_public_json(self):
        for website in ('habby.com', 'www.igg.com', 'en.moonton.com/about/index.html', 'https://www.igg.com/'):
            with self.subTest(website=website):
                self.profile['input_context']['official_website'] = website
                self.profile['entity'].pop('corporate_website', None)
                self.profile['entity'].pop('corporate_website_en', None)
                public = publishable_profile(self.profile)
                before = deepcopy(public)
                actions = Document(render_html(public)).root.find(cls='company-actions')
                link = actions.find(tag='a')
                self.assertIn('企业官网', link.text())
                self.assertEqual(link.attrs['href'], website if '://' in website else 'https://' + website)
                self.assertEqual(public, before)

    def test_invalid_entity_website_does_not_mask_valid_input_fallback(self):
        self.profile['entity']['corporate_website'] = 'javascript:alert(1)'
        self.profile['entity']['corporate_website_en'] = 'https://bad host.example/'
        self.profile['input_context']['official_website'] = 'https://www.iana.org/'
        actions = Document(render_html(self.profile)).root.find(cls='company-actions')
        self.assertEqual(actions.find(tag='a').attrs['href'], 'https://www.iana.org/')

    def test_foreign_amounts_are_compact_in_html_only_with_original_values_available(self):
        for key, value, unit, expected, original in (
            ('revenue', 5497009000, 'HKD', '54.97亿港元', '5,497,009,000港元'),
            ('current_year_revenue', 2877708000, 'HKD', '28.78亿港元', '2,877,708,000港元'),
            ('international_revenue', 1234567.89, 'USD', '123.46万美元', '1,234,567.89美元'),
            ('revenue', 12.5, '万港元', '12.5万港元', '125,000港元'),
            ('revenue', 1234, 'EUR', '1,234欧元', '1,234欧元'),
            ('revenue', 0.001, 'SGD', '0.001新加坡元', '0.001新加坡元'),
        ):
            with self.subTest(key=key, value=value, unit=unit):
                self.metric(key).update(value=value, unit=unit)
                self.metric(key).pop('display', None)
                public = publishable_profile(self.profile)
                before = deepcopy(public)
                metric = next(n for n in public['basic_info'] if n['key'] == key)
                self.assertEqual(metric['display'], original)
                for data in (self.profile, public):
                    html = render_html(data)
                    self.assertEqual(metric_value(html, metric['label']), expected)
                    primary = Document(html).root.find(id='metric-' + key).find(cls='metric-primary')
                    if expected != original:
                        self.assertEqual(primary.attrs.get('title'), original)
                self.assertEqual(public, before)
                self.assertEqual(metric['value'], value)

    def test_compact_foreign_amounts_keep_qualifiers_and_unstructured_explanations(self):
        self.metric('revenue').update(value=5497009000, unit='HKD', operator='>')
        self.assertEqual(metric_value(render_html(self.profile), '营业收入'), '超过54.97亿港元')
        self.metric('revenue').update(value='约54.97亿港元（含其他业务）')
        self.metric('revenue').pop('unit', None)
        self.metric('revenue').pop('operator', None)
        self.assertEqual(metric_value(render_html(self.profile), '营业收入'), '约54.97亿港元（含其他业务）')


if __name__ == '__main__':
    unittest.main()
