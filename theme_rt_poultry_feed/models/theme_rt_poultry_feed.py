import ast

from lxml import etree, html

from odoo import models
from odoo.tools import BinaryBytes, file_open

MODULE = 'theme_rt_poultry_feed'

# Pages whose #wrap is assembled with t-snippet-call in the XML. The editor
# cannot save a #wrap holding QWeb directives, so on theme application the
# calls are rendered once into plain HTML (as the website configurator does).
PAGE_VIEW_KEYS = [
    f'{MODULE}.homepage', f'{MODULE}.page_about', f'{MODULE}.page_feeds',
    f'{MODULE}.page_sustainability', f'{MODULE}.page_farmers', f'{MODULE}.contactus',
]

# Main menu: (name, url, sequence, submenus as (name, url)). A menu with
# submenus is a dropdown, so the first submenu opens the page itself.
MENUS = [
    ("About Us", '/about-us', 20, [
        ("Who We Are", '/about-us'),
        ("Our Journey", '/about-us#journey'),
        ("Mission & Values", '/about-us#values'),
        ("Leadership", '/about-us#leadership'),
        ("Certifications", '/about-us#certifications'),
    ]),
    ("Sustainability", '/sustainability', 40, [
        ("Our Approach", '/sustainability'),
        ("Circular Feed Mill", '/sustainability#circular'),
        ("Impact in Numbers", '/sustainability#impact'),
    ]),
    ("Farmers First", '/farmers-first', 50, [
        ("Farmer Support", '/farmers-first'),
        ("Feeding Guide", '/farmers-first#guide'),
        ("Become a Dealer", '/farmers-first#dealer'),
    ]),
    ("Contact", '/contactus', 60, []),
]


class ThemeUtils(models.AbstractModel):
    _inherit = 'theme.utils'

    def _theme_rt_poultry_feed_post_copy(self, mod):
        self.enable_view('website.template_header_default')
        self.enable_view('website.footer_custom')
        self.enable_view('website.option_footer_scrolltop')
        self.enable_view('website.header_call_to_action')
        self.disable_view('website.header_search_box')
        self.disable_view('website.header_text_element')

        website = self.env['website'].browse(self.env.context.get('website_id')) or self.env['website'].get_current_website()
        with file_open(f'{MODULE}/static/src/img/logo.svg', 'rb') as f:
            website.logo = BinaryBytes(f.read())

        self._rt_poultry_create_menus(website)
        self._rt_poultry_render_pages(website)

    def _rt_poultry_create_menus(self, website):
        """The main menu and its dropdowns, and the "Our Feeds" mega menu (not
        theme.website.menu records: theme menus are copied with page_id=False,
        which wipes a /contactus url). Menus that already exist are kept."""
        if not website.menu_id:
            return
        Menu = self.env['website.menu']
        children = website.menu_id.child_id
        if not children.filtered(lambda m: m.mega_menu_content and 's_mega_menu_pf_feeds' in m.mega_menu_content):
            Menu.create({
                'name': self.env._("Our Feeds"),
                'url': '#',
                'parent_id': website.menu_id.id,
                'website_id': website.id,
                'sequence': 30,
                'mega_menu_content': website.with_context(inherit_branding=False)._render_template(
                    f'{MODULE}.s_mega_menu_pf_feeds'),
            })
        for name, url, sequence, submenus in MENUS:
            if children.filtered(lambda m: m.name == name or (not submenus and m.url == url)):
                continue
            menu = Menu.create({
                'name': name,
                'url': url,
                'parent_id': website.menu_id.id,
                'website_id': website.id,
                'sequence': sequence,
            })
            for sub_sequence, (sub_name, sub_url) in enumerate(submenus):
                Menu.create({
                    'name': sub_name,
                    'url': sub_url,
                    'parent_id': menu.id,
                    'website_id': website.id,
                    'sequence': sub_sequence,
                })

    def _rt_poultry_render_pages(self, website):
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
                    sections = [s for s in html.fragments_fromstring(str(QWeb._render(template))) if not isinstance(s, str)]
                    # pf_anchor="'journey'": the id a submenu links to
                    if node.get('pf_anchor') and sections:
                        sections[0].set('id', ast.literal_eval(node.get('pf_anchor')))
                        sections[0].set('data-anchor', 'true')
                    for section in reversed(sections):
                        node.addnext(section)
                    wrap.remove(node)
            # Writing the arch flags it as updated, so theme upgrades keep it.
            view.write({'arch': etree.tostring(arch, encoding='unicode')})
