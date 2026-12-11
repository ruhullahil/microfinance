{
    'name': 'Agro Seed Theme',
    'description': 'Website theme for seed, agro and farming businesses.',
    'summary': 'Green agriculture theme with drag and drop snippets: hero slider, '
               'purpose cards, key figures, impact stories, seed cards, live '
               'product cards and partner logos.',
    'category': 'Theme/Corporate',
    'version': '20.0.1.0.0',
    'sequence': 100,
    'depends': ['website_sale'],
    'data': [
        'views/layout.xml',
        'views/snippets.xml',
        'views/products.xml',
        'views/snippets_registry.xml',
        'views/homepage.xml',
        'views/pages.xml',
        'data/pages.xml',
    ],
    # First image: store and theme list cover. Second: the full page preview
    # that scrolls in the website theme chooser.
    'images': [
        'static/description/cover.png',
        'static/description/theme_ret_agro_seed_screenshot.jpg',
    ],
    'assets': {
        'web._assets_primary_variables': [
            'theme_ret_agro_seed/static/src/scss/primary_variables.scss',
        ],
        'web._assets_frontend_helpers': [
            ('prepend', 'theme_ret_agro_seed/static/src/scss/bootstrap_overridden.scss'),
        ],
        'web.assets_frontend': [
            'theme_ret_agro_seed/static/src/scss/theme.scss',
        ],
        'website.website_builder_assets': [
            'theme_ret_agro_seed/static/src/builder/**/*',
        ],
    },
    'author': 'Ruhullahil',
    'license': 'LGPL-3',
}
