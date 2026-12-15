from lxml import etree

from odoo.tests import HttpCase, tagged

from odoo.addons.theme_rt_poultry_feed.models.theme_rt_poultry_feed import (
    MENUS,
    PAGE_VIEW_KEYS,
)

MODULE = 'theme_rt_poultry_feed'
SNIPPETS = [
    's_pf_hero', 's_pf_counters', 's_pf_story', 's_pf_values', 's_pf_divisions', 's_pf_feed_range',
    's_pf_process', 's_pf_feeding_guide', 's_pf_farmers', 's_pf_timeline', 's_pf_team', 's_pf_badges',
    's_pf_dealer_cta', 's_pf_page_banner', 's_pf_contact',
]


@tagged('post_install', '-at_install', 'rt_poultry_e2e')
class TestPoultryFeedTheme(HttpCase):
    """End to end: apply the theme to a website the way the theme chooser
    does, then check what a site owner and a visitor get."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], order='id', limit=1)
        cls.theme = cls.env['ir.module.module'].search([('name', '=', MODULE)])
        cls.website.theme_id = cls.theme
        cls.theme._theme_load(cls.website)
        cls.env['theme.utils'].with_context(website_id=cls.website.id)._post_copy(cls.theme)

    def _view(self, key):
        return self.env['ir.ui.view'].search([('key', '=', key), ('website_id', '=', self.website.id)])

    def test_01_menus(self):
        menus = self.website.menu_id.child_id
        feeds = menus.filtered(lambda m: m.name == 'Our Feeds')
        self.assertTrue(feeds.is_mega_menu)
        self.assertIn('s_mega_menu_pf_feeds', feeds.mega_menu_content)
        for name, url, _sequence, submenus in MENUS:
            menu = menus.filtered(lambda m: m.name == name)
            self.assertEqual(len(menu), 1, name)
            self.assertEqual(menu.child_id.mapped('url'), [sub[1] for sub in submenus], name)
            if not submenus:
                self.assertEqual(menu.url, url)
        about = menus.filtered(lambda m: m.name == 'About Us')
        self.assertLess(about.sequence, feeds.sequence)

    def test_02_pages_are_editable(self):
        for key in PAGE_VIEW_KEYS:
            view = self._view(key)
            self.assertTrue(view.arch_updated, f"{key} was not rendered on theme apply")
            wrap = etree.fromstring(view.arch).xpath("//div[@id='wrap']")[0]
            directives = [a for el in wrap.iter() for a in el.attrib if a.startswith('t-') or a == 'pf_anchor']
            self.assertFalse(directives, f"{key}: the editor cannot save a #wrap with QWeb directives")
        # The ids the submenus link to
        about = self._view(f'{MODULE}.page_about').arch
        for anchor in ('journey', 'values', 'leadership', 'certifications'):
            self.assertIn(f'id="{anchor}"', about)
        feeds = self._view(f'{MODULE}.page_feeds').arch
        for anchor in ('divisions', 'range', 'guide', 'process'):
            self.assertIn(f'id="{anchor}"', feeds)

    def test_03_pages_render(self):
        pages = {
            '/': ['s_pf_hero', 's_pf_feed_range', 's_pf_divisions', 's_pf_process', 's_pf_farmers', 's_animated_number',
                  'pf_footer', 'Get in Touch', 's_mega_menu_pf_feeds'],
            '/about-us': ['s_pf_timeline', 's_pf_team', 's_pf_values'],
            '/our-feeds': ['s_pf_feeding_guide', 'Broiler Pre-Starter', 'Shrimp Grower'],
            '/sustainability': ['Nothing is wasted', 's_pf_counters'],
            '/farmers-first': ['s_pf_farmers', 'id="dealer"'],
            '/contactus': ['s_pf_contact', 'Inquiry Division', 'website_form_signature'],
        }
        for url, needles in pages.items():
            response = self.url_open(url)
            self.assertEqual(response.status_code, 200, url)
            for needle in needles:
                self.assertIn(needle, response.text, f"{url}: {needle}")

    def test_04_contact_form_sends_to_company(self):
        response = self.url_open('/contactus')
        form = etree.HTML(response.text).xpath("//section[hasclass('s_pf_contact')]//form")[0]
        email_to = form.xpath(".//input[@name='email_to']")[0]
        self.assertEqual(email_to.get('value'), self.env.company.email or '')
        options = form.xpath(".//select[@name='Inquiry Division']/option/@value")
        self.assertIn('Fish & Shrimp Feed', options)

    def test_05_editor_blocks_and_mega_menu_layout(self):
        panel = str(self.env['ir.ui.view'].with_context(website_id=self.website.id)._render_template('website.snippets'))
        for snippet in SNIPPETS:
            self.assertIn(f'data-oe-snippet-key="{snippet}"', panel)
        self.assertIn('data-o-snippet-group="poultry_feed"', panel)
        # The editor renders mega menu layouts with no website, as an internal user
        View = self.env['ir.ui.view'].with_user(self.env.ref('base.user_admin'))
        self.assertIn('s_mega_menu_pf_feeds', str(View.render_public_asset(f'{MODULE}.s_mega_menu_pf_feeds')))

    def test_06_apply_again_changes_nothing(self):
        homepage = self._view(f'{MODULE}.homepage').arch
        menus = self.env['website.menu'].search_count([('website_id', '=', self.website.id)])
        self.env['theme.utils'].with_context(website_id=self.website.id)._post_copy(self.theme)
        self.assertEqual(self.env['website.menu'].search_count([('website_id', '=', self.website.id)]), menus)
        self.assertEqual(self._view(f'{MODULE}.homepage').arch, homepage, "an applied page is never rendered twice")

    def test_07_visitor_tour(self):
        self.start_tour('/', 'theme_rt_poultry_feed_visitor')
