{
    'name': 'Organic Food Theme',
    'description': 'Website and eCommerce theme for organic food, grocery and farm product shops.',
    'summary': 'Fresh green shop theme with mega menus, promo slider, round '
               'category icons, product tabs, live product cards with add to '
               'cart, blog cards and drag and drop blocks.',
    'category': 'Theme/eCommerce',
    'version': '20.0.1.0.0',
    'sequence': 100,
    'depends': ['website_sale'],
    'data': [
        'views/layout.xml',
        'views/products.xml',
        'views/snippets.xml',
        'views/mega_menus.xml',
        'views/snippets_registry.xml',
        'views/homepage.xml',
        'views/pages.xml',
        'data/pages.xml',
    ],
    # First image: store and theme list cover. Second: the full page preview
    # that scrolls in the website theme chooser.
    'images': [
        'static/description/cover.png',
        'static/description/theme_rt_organic_food_screenshot.jpg',
    ],
    'assets': {
        'web._assets_primary_variables': [
            'theme_rt_organic_food/static/src/scss/primary_variables.scss',
        ],
        'web._assets_frontend_helpers': [
            ('prepend', 'theme_rt_organic_food/static/src/scss/bootstrap_overridden.scss'),
        ],
        'web.assets_frontend': [
            'theme_rt_organic_food/static/src/scss/theme.scss',
        ],
        'website.website_builder_assets': [
            'theme_rt_organic_food/static/src/builder/**/*',
        ],
        'web.assets_tests': [
            'theme_rt_organic_food/static/tests/**/*',
        ],
    },
    'author': 'Ruhullahil',
    'license': 'LGPL-3',
}
