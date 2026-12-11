import re

from lxml import etree

from odoo.tests import HttpCase, tagged

from odoo.addons.theme_rt_organic_food.models.theme_rt_organic_food import (
    CATEGORIES,
    DEMO_PRODUCTS,
)

MODULE = 'theme_rt_organic_food'
SNIPPETS = [
    's_rt_hero', 's_rt_categories', 's_rt_product_tabs', 's_rt_products_carousel', 's_rt_products_grid',
    's_rt_features', 's_rt_promo_banners', 's_rt_tea_showcase', 's_rt_blog_cards', 's_rt_cta',
    's_rt_page_banner', 's_rt_about',
]


@tagged('post_install', '-at_install', 'rt_organic_e2e')
class TestOrganicFoodTheme(HttpCase):
    """End to end: apply the theme to a website the way the theme chooser
    does, then check what a shop owner and a shopper get."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], order='id', limit=1)
        cls.theme = cls.env['ir.module.module'].search([('name', '=', MODULE)])
        cls.website.theme_id = cls.theme
        cls.theme._theme_load(cls.website)
        cls.env['theme.utils'].with_context(website_id=cls.website.id)._post_copy(cls.theme)

    def _page_view(self, name):
        return self.env['ir.ui.view'].search([('key', '=', f'{MODULE}.{name}'), ('website_id', '=', self.website.id)])

    def _categ(self, code):
        return self.env.ref(f'{MODULE}.categ_{code}')

    def test_01_demo_catalogue(self):
        root = self.env.ref(f'{MODULE}.public_category_root')
        self.assertEqual(root.child_id.mapped('name'), [name for _code, name in CATEGORIES])
        products = self.env['product.template'].search([('default_code', 'like', 'ORG-%')])
        self.assertEqual(len(products), len(DEMO_PRODUCTS))
        self.assertTrue(all(products.mapped('is_published')))
        self.assertTrue(all(products.mapped('image_1920')))
        honey = products.filtered(lambda p: p.default_code == 'ORG-HNY-SB')
        self.assertEqual((honey.list_price, honey.compare_list_price), (850, 950))
        self.assertEqual(honey.website_ribbon_id, self.env.ref('website_sale.sale_ribbon'))
        self.assertEqual(honey.attribute_line_ids.value_ids.mapped('name'), ['500 g'])
        self.assertIn(self._categ('honey'), honey.public_categ_ids)

    def test_02_menus(self):
        menus = self.website.menu_id.child_id
        browse = menus.filtered(lambda m: m.name == 'Browse Categories')
        self.assertTrue(browse.is_mega_menu)
        self.assertEqual(browse.mega_menu_classes, 'o_rt_cat_menu')
        self.assertIn('s_mega_menu_rt_categories', browse.mega_menu_content)
        self.assertIn('/shop/category/', browse.mega_menu_content)
        organic = menus.filtered(lambda m: m.name == 'Organic Products')
        self.assertIn('s_mega_menu_rt_organic', organic.mega_menu_content)
        self.assertIn(self.env['product.template'].search([('default_code', '=', 'ORG-HRB-MR')]).website_url,
                      organic.mega_menu_content)
        self.assertEqual(menus.filtered(lambda m: m.name == 'About Us').url, '/about-us')
        self.assertEqual(menus.filtered(lambda m: m.name == 'Contact').url, '/contactus')
        self.assertLess(browse.sequence, organic.sequence)

    def test_03_pages_are_editable(self):
        for name in ('homepage', 'page_about'):
            view = self._page_view(name)
            self.assertTrue(view.arch_updated, f"{name} was not rendered on theme apply")
            wrap = etree.fromstring(view.arch).xpath("//div[@id='wrap']")[0]
            directives = [a for el in wrap.iter() for a in el.attrib if a.startswith('t-')]
            self.assertFalse(directives, f"{name}: the editor cannot save a #wrap with QWeb directives")
            self.assertNotIn('s_dialog_preview', view.arch)
        homepage = self._page_view('homepage').arch
        category_ids = re.findall(r'data-product-category-id="([^"]*)"', homepage)
        expected = [self.env.ref(f'{MODULE}.public_category_root'), self._categ('herbal'), self._categ('oil'),
                    self._categ('fish')]
        self.assertEqual(category_ids[:4], [str(c.id) for c in expected], "product tabs: one category per tab")
        self.assertIn(str(self._categ('tea').id), category_ids, "collection showcase shows the Tea category")

    def test_04_pages_render(self):
        response = self.url_open('/')
        self.assertEqual(response.status_code, 200)
        for snippet in ('s_rt_hero', 's_rt_categories', 's_rt_product_tabs', 's_rt_features', 's_rt_promo_banners',
                        's_rt_blog_cards', 's_rt_tea_showcase', 'o_rt_cat_menu', 'rt_footer'):
            self.assertIn(snippet, response.text)
        self.assertEqual(self.url_open('/about-us').status_code, 200)
        self.assertEqual(self.url_open('/shop').status_code, 200)

    def test_05_product_cards(self):
        # The route the live product blocks call from the page
        cards = self.make_jsonrpc_request('/website/snippet/filters', {
            'filter_id': self.env.ref('website_sale.dynamic_filter_all_products').id,
            'template_key': f'{MODULE}.dynamic_filter_template_product_product_rt_organic',
            'limit': 20,
            'search_domain': [['public_categ_ids', 'child_of', self._categ('honey').id]],
        })
        html = ''.join(cards)
        self.assertEqual(html.count('rt_card oe_product_cart'), 2)
        self.assertIn('Sundarban Honey', html)
        self.assertIn('-11%', html, "discount badge from the compare price")
        self.assertIn('500 g', html, "weight from the Weight attribute")
        self.assertIn('name="add_to_cart"', html)

    def test_06_editor_blocks_and_mega_menu_layouts(self):
        panel = str(self.env['ir.ui.view'].with_context(website_id=self.website.id)._render_template('website.snippets'))
        for snippet in SNIPPETS:
            self.assertIn(f'data-oe-snippet-key="{snippet}"', panel)
        self.assertIn('data-o-snippet-group="organic_food"', panel)
        # The editor renders mega menu layouts with no website, as an internal user
        View = self.env['ir.ui.view'].with_user(self.env.ref('base.user_admin'))
        for layout in ('s_mega_menu_rt_organic', 's_mega_menu_rt_categories'):
            self.assertIn(layout, str(View.render_public_asset(f'{MODULE}.{layout}')))

    def test_07_apply_again_changes_nothing(self):
        homepage = self._page_view('homepage').arch
        menus = len(self.website.menu_id.child_id)
        self.env['theme.utils'].with_context(website_id=self.website.id)._post_copy(self.theme)
        self.assertEqual(self.env['product.template'].search_count([('default_code', 'like', 'ORG-%')]), len(DEMO_PRODUCTS))
        self.assertEqual(len(self.website.menu_id.child_id), menus)
        self.assertEqual(self._page_view('homepage').arch, homepage, "an applied page is never rendered twice")

    def test_08_shopper_adds_to_cart(self):
        self.start_tour('/', 'theme_rt_organic_food_add_to_cart')
