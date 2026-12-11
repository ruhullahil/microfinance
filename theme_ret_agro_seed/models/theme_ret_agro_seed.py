from lxml import etree, html

from odoo import models
from odoo.tools import BinaryBytes, file_open

# Pages whose #wrap is assembled with t-snippet-call / t-call in the XML. The
# editor cannot save a #wrap holding QWeb directives, so on theme application
# the calls are rendered once into plain HTML (as the website configurator
# does). This also resolves the database ids used by the live products block.
PAGE_VIEW_KEYS = [
    'theme_ret_agro_seed.homepage',
    'theme_ret_agro_seed.page_about',
    'theme_ret_agro_seed.page_seeds',
    'theme_ret_agro_seed.page_research',
]

# Demo seeds created when the theme is applied: (code, name, category, price,
# image, specifications). Specifications become product attributes that never
# create variants, which the "Agro Seed Cards" product template displays.
DEMO_SEEDS = [
    ('AGRO-RICE-07', 'Golden Dhan 7', 'Rice Seed', 450.0, 'rice', [
        ('Sowing time', 'November – December'), ('Seed rate', '10 kg / acre'),
        ('Seedling age', '30 – 35 days'), ('Grain type', 'Medium slender')]),
    ('AGRO-MAIZE-21', 'Sunrise Hybrid 21', 'Maize Seed', 780.0, 'maize', [
        ('Sowing time', 'October – December'), ('Seed rate', '8 kg / acre'),
        ('Maturity', '140 – 145 days'), ('Yield', '11 – 12 t / ha')]),
    ('AGRO-PUMPKIN-F1', 'Pumpkin F1 Shobuj', 'Vegetable Seed', 320.0, 'pumpkin', [
        ('Sowing time', 'September – February'), ('Seed rate', '250 – 300 g / acre'),
        ('Harvest', '75 – 80 days'), ('Fruit weight', '5 – 6 kg')]),
    ('AGRO-MELON-SG', 'Watermelon Sagorika', 'Vegetable Seed', 360.0, 'watermelon', [
        ('Sowing time', 'October – January'), ('Seed rate', '150 – 200 g / acre'),
        ('Harvest', '65 – 70 days'), ('Fruit weight', '7 – 8 kg')]),
    ('AGRO-TOMATO-LF1', 'Tomato Lalima F1', 'Vegetable Seed', 290.0, 'tomato', [
        ('Sowing time', 'August – November'), ('Seed rate', '60 g / acre'),
        ('Harvest', '70 – 75 days'), ('Fruit weight', '90 – 110 g')]),
    ('AGRO-AMARANTH-R', 'Red Amaranth OP', 'Leafy Vegetable', 120.0, 'amaranth', [
        ('Sowing time', 'All year'), ('Seed rate', '1 kg / acre'),
        ('Harvest', '25 – 30 days'), ('Colour', 'Deep red')]),
]


class ThemeUtils(models.AbstractModel):
    _inherit = 'theme.utils'

    def _theme_ret_agro_seed_post_copy(self, mod):
        self.enable_view('website.template_header_default')
        self.enable_view('website.footer_custom')
        self.enable_view('website.option_footer_scrolltop')
        self.disable_view('website.header_search_box')

        website = self.env['website'].browse(self.env.context.get('website_id')) or self.env['website'].get_current_website()
        with file_open('theme_ret_agro_seed/static/src/img/logo.svg', 'rb') as f:
            website.logo = BinaryBytes(f.read())

        # Not a theme.website.menu: theme menus are copied with page_id=False,
        # which wipes the url of a menu pointing to the generic /contactus page.
        if website.menu_id and not website.menu_id.child_id.filtered(lambda m: m.url == '/contactus'):
            self.env['website.menu'].create({
                'name': self.env._("Contact"),
                'url': '/contactus',
                'parent_id': website.menu_id.id,
                'website_id': website.id,
                'sequence': 60,
            })

        self._agro_seed_create_demo_products()
        self._agro_seed_render_pages(website)

    def _agro_seed_render_pages(self, website):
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
            # Writing the arch flags it as updated, so theme upgrades keep it.
            view.write({'arch': etree.tostring(arch, encoding='unicode')})

    def _agro_seed_create_demo_products(self):
        """Create the demo seed catalogue once, skipping seeds that already exist."""
        ProductTemplate = self.env['product.template'].with_context(active_test=False)
        existing = set(ProductTemplate.search([('default_code', 'in', [s[0] for s in DEMO_SEEDS])]).mapped('default_code'))
        Attribute = self.env['product.attribute']
        Category = self.env['product.public.category']
        root = self.env.ref('theme_ret_agro_seed.public_category_seeds', raise_if_not_found=False)
        if not root:
            root = Category.create({'name': self.env._("Seeds")})
            # xml id so the live products block of the theme filters on it
            self.env['ir.model.data'].create({
                'module': 'theme_ret_agro_seed',
                'name': 'public_category_seeds',
                'model': root._name,
                'res_id': root.id,
                'noupdate': True,
            })
        for code, name, categ_name, price, image, specs in DEMO_SEEDS:
            if code in existing:
                continue
            category = Category.search([('name', '=', categ_name), ('parent_id', '=', root.id)], limit=1) \
                or Category.create({'name': categ_name, 'parent_id': root.id})
            lines = []
            for attr_name, value_name in specs:
                attribute = Attribute.search([('name', '=', attr_name), ('create_variant', '=', 'no_variant')], limit=1) \
                    or Attribute.create({'name': attr_name, 'create_variant': 'no_variant', 'display_type': 'radio'})
                value = attribute.value_ids.filtered(lambda v: v.name == value_name)[:1] \
                    or self.env['product.attribute.value'].create({'name': value_name, 'attribute_id': attribute.id})
                lines.append((0, 0, {'attribute_id': attribute.id, 'value_ids': [(6, 0, value.ids)]}))
            with file_open(f'theme_ret_agro_seed/static/src/img/products/{image}.png', 'rb') as f:
                image_data = BinaryBytes(f.read())
            ProductTemplate.create({
                'name': name,
                'default_code': code,
                'type': 'consu',
                'list_price': price,
                'public_categ_ids': [(6, 0, category.ids)],
                'attribute_line_ids': lines,
                'image_1920': image_data,
                'is_published': True,
            })
