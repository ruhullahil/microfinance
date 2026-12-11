from lxml import etree, html

from odoo import models
from odoo.tools import BinaryBytes, file_open

MODULE = 'theme_rt_organic_food'

# Shop categories, children of an "Organic" root: (code, name).
CATEGORIES = [
    ('honey', 'Honey'), ('ghee', 'Ghee'), ('oil', 'Oil'), ('rice', 'Rice & Grains'),
    ('herbal', 'Herbal & Powder'), ('nuts', 'Nuts & Seeds'), ('fish', 'Fish & Meat'),
    ('tea', 'Tea'), ('gift', 'Gift Items'),
]

# Demo products: (code, name, category, price, compare price, ribbon, weight, image).
DEMO_PRODUCTS = [
    ('ORG-HNY-SB', 'Sundarban Honey', 'honey', 850, 950, 'sale', '500 g', 'honey_sundarban'),
    ('ORG-HNY-MF', 'Mustard Flower Honey', 'honey', 650, 0, '', '500 g', 'honey_mustard'),
    ('ORG-GHE-CW', 'Pure Cow Ghee', 'ghee', 1200, 0, 'new', '400 g', 'ghee_cow'),
    ('ORG-GHE-BF', 'Buffalo Ghee', 'ghee', 1100, 1250, '', '400 g', 'ghee_buffalo'),
    ('ORG-OIL-MS', 'Mustard Oil', 'oil', 320, 0, '', '1 L', 'oil_mustard'),
    ('ORG-OIL-CC', 'Virgin Coconut Oil', 'oil', 450, 520, '', '500 ml', 'oil_coconut'),
    ('ORG-OIL-BS', 'Black Seed Oil', 'oil', 600, 0, 'new', '250 ml', 'oil_blackseed'),
    ('ORG-RCE-RD', 'Red Aush Rice', 'rice', 160, 0, '', '1 kg', 'rice_red'),
    ('ORG-RCE-BK', 'Black Rice', 'rice', 350, 400, '', '1 kg', 'rice_black'),
    ('ORG-HRB-MR', 'Moringa Leaf Powder', 'herbal', 250, 0, 'new', '100 g', 'powder_moringa'),
    ('ORG-HRB-TM', 'Turmeric Powder', 'herbal', 180, 0, '', '200 g', 'powder_turmeric'),
    ('ORG-NUT-AL', 'Almonds', 'nuts', 550, 620, '', '250 g', 'nuts_almond'),
    ('ORG-NUT-CH', 'Chia Seeds', 'nuts', 300, 0, '', '250 g', 'seeds_chia'),
    ('ORG-FSH-RU', 'Rui Fish', 'fish', 450, 0, '', '1 kg', 'fish_rui'),
    ('ORG-FSH-PR', 'Golda Prawn', 'fish', 900, 1000, '', '500 g', 'fish_prawn'),
    ('ORG-TEA-RS', 'Rosella Tea', 'tea', 225, 0, '', '30 g', 'tea_rosella'),
    ('ORG-TEA-GR', 'Hill Green Tea', 'tea', 300, 0, 'new', '50 g', 'tea_green'),
    ('ORG-TEA-TL', 'Tulsi Tea', 'tea', 250, 0, '', '30 g', 'tea_tulsi'),
    ('ORG-TEA-LG', 'Lemongrass Tea', 'tea', 240, 280, '', '30 g', 'tea_lemongrass'),
    ('ORG-GFT-HB', 'Honey Gift Box', 'gift', 1500, 1750, 'sale', '4 x 250 g', 'gift_honey'),
]

# Pages whose #wrap is assembled with t-snippet-call in the XML. The editor
# cannot save a #wrap holding QWeb directives, so on theme application the
# calls are rendered once into plain HTML (as the website configurator does),
# which also resolves the database ids used by the live product blocks.
PAGE_VIEW_KEYS = [f'{MODULE}.homepage', f'{MODULE}.page_about']


class ThemeUtils(models.AbstractModel):
    _inherit = 'theme.utils'

    def _theme_rt_organic_food_post_copy(self, mod):
        self.enable_view('website.template_header_default')
        self.enable_view('website.footer_custom')
        self.enable_view('website.option_footer_scrolltop')
        self.enable_view('website.header_search_box')
        self.disable_view('website.header_call_to_action')
        self.disable_view('website.header_text_element')

        website = self.env['website'].browse(self.env.context.get('website_id')) or self.env['website'].get_current_website()
        with file_open(f'{MODULE}/static/src/img/logo.svg', 'rb') as f:
            website.logo = BinaryBytes(f.read())

        self._rt_organic_create_demo_products()
        self._rt_organic_create_menus(website)
        self._rt_organic_render_pages(website)

    def _rt_organic_xmlid(self, record, name):
        self.env['ir.model.data'].create({
            'module': MODULE, 'name': name, 'model': record._name, 'res_id': record.id, 'noupdate': True,
        })

    def _rt_organic_create_demo_products(self):
        """Create the categories and demo products once, skipping what exists."""
        Category = self.env['product.public.category']
        root = self.env.ref(f'{MODULE}.public_category_root', raise_if_not_found=False)
        if not root:
            root = Category.create({'name': self.env._("Organic")})
            self._rt_organic_xmlid(root, 'public_category_root')
        categories = {}
        for sequence, (code, name) in enumerate(CATEGORIES):
            categ = self.env.ref(f'{MODULE}.categ_{code}', raise_if_not_found=False)
            if not categ:
                categ = Category.create({'name': name, 'parent_id': root.id, 'sequence': sequence})
                self._rt_organic_xmlid(categ, f'categ_{code}')
            categories[code] = categ

        ProductTemplate = self.env['product.template'].with_context(active_test=False)
        existing = set(ProductTemplate.search([('default_code', 'in', [p[0] for p in DEMO_PRODUCTS])]).mapped('default_code'))
        Attribute = self.env['product.attribute']
        weight = Attribute.search([('name', '=', 'Weight'), ('create_variant', '=', 'no_variant')], limit=1) \
            or Attribute.create({'name': 'Weight', 'create_variant': 'no_variant', 'display_type': 'radio'})
        ribbons = {
            'new': self.env.ref('website_sale.new_ribbon', raise_if_not_found=False),
            'sale': self.env.ref('website_sale.sale_ribbon', raise_if_not_found=False),
        }
        for code, name, categ_code, price, compare, ribbon, weight_name, image in DEMO_PRODUCTS:
            if code in existing:
                continue
            value = weight.value_ids.filtered(lambda v: v.name == weight_name)[:1] \
                or self.env['product.attribute.value'].create({'name': weight_name, 'attribute_id': weight.id})
            with file_open(f'{MODULE}/static/src/img/products/{image}.png', 'rb') as f:
                image_data = BinaryBytes(f.read())
            ProductTemplate.create({
                'name': name,
                'default_code': code,
                'type': 'consu',
                'list_price': price,
                'compare_list_price': compare,
                'website_ribbon_id': ribbons[ribbon].id if ribbon and ribbons[ribbon] else False,
                'public_categ_ids': [(6, 0, categories[categ_code].ids)],
                'attribute_line_ids': [(0, 0, {'attribute_id': weight.id, 'value_ids': [(6, 0, value.ids)]})],
                'image_1920': image_data,
                'is_published': True,
            })

    def _rt_organic_create_menus(self, website):
        """Mega menus whose content links to this website's categories and
        products, and the Contact menu (not theme.website.menu records: theme
        menus are copied with page_id=False, which wipes a /contactus url)."""
        if not website.menu_id:
            return
        Menu = self.env['website.menu']
        children = website.menu_id.child_id
        render = website.with_context(inherit_branding=False)._render_template
        mega_menus = [
            (self.env._("Browse Categories"), 15, f'{MODULE}.s_mega_menu_rt_categories', 'o_rt_cat_menu'),
            (self.env._("Organic Products"), 20, f'{MODULE}.s_mega_menu_rt_organic', ''),
        ]
        for name, sequence, template, classes in mega_menus:
            if children.filtered(lambda m: m.mega_menu_content and template.split('.')[1] in m.mega_menu_content):
                continue
            Menu.create({
                'name': name,
                'url': '#',
                'parent_id': website.menu_id.id,
                'website_id': website.id,
                'sequence': sequence,
                'mega_menu_content': render(template),
                'mega_menu_classes': classes,
            })
        if not children.filtered(lambda m: m.url == '/contactus'):
            Menu.create({
                'name': self.env._("Contact"),
                'url': '/contactus',
                'parent_id': website.menu_id.id,
                'website_id': website.id,
                'sequence': 60,
            })

    def _rt_organic_render_pages(self, website):
        View = self.env['ir.ui.view'].with_context(active_test=False)
        QWeb = self.env['ir.qweb'].with_context(website_id=website.id, inherit_branding=False)
        for key in PAGE_VIEW_KEYS:
            view = View.search([('key', '=', key), ('website_id', '=', website.id)], limit=1)
            if not view or view.arch_updated:
                # Already rendered, or edited by the user: keep it.
                continue
            arch = etree.fromstring(view.arch)
            for wrap in arch.xpath("//div[@id='wrap']"):
                for node in list(wrap):
                    template = node.get('t-snippet-call') or node.get('t-call')
                    if not template:
                        continue
                    for section in reversed(html.fragments_fromstring(str(QWeb._render(template)))):
                        if not isinstance(section, str):
                            node.addnext(section)
                    wrap.remove(node)
                # Sample cards are for the editor's block dialog only: they
                # stop the live products from loading on a page.
                for preview in wrap.xpath(".//*[contains(concat(' ', @class, ' '), ' s_dialog_preview ')]"):
                    preview.getparent().remove(preview)
            # Writing the arch flags it as updated, so theme upgrades keep it.
            view.write({'arch': etree.tostring(arch, encoding='unicode')})
