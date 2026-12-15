{
    'name': 'Poultry & Fish Feed Theme',
    'description': 'Corporate website theme for poultry feed, fish feed and animal nutrition manufacturers.',
    'summary': 'Feed mill theme with counting hero numbers, division cards, feed range '
               'tabs by growth stage, mill process steps, feeding guide, farmer support, '
               'timeline, a feeds mega menu and drag and drop blocks.',
    'category': 'Theme/Corporate',
    'version': '20.0.1.0.0',
    'sequence': 100,
    'depends': ['website'],
    'data': [
        'views/layout.xml',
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
        'static/description/theme_rt_poultry_feed_screenshot.jpg',
    ],
    'assets': {
        'web._assets_primary_variables': [
            'theme_rt_poultry_feed/static/src/scss/primary_variables.scss',
        ],
        'web._assets_frontend_helpers': [
            ('prepend', 'theme_rt_poultry_feed/static/src/scss/bootstrap_overridden.scss'),
        ],
        'web.assets_frontend': [
            'theme_rt_poultry_feed/static/src/scss/theme.scss',
        ],
        'website.website_builder_assets': [
            'theme_rt_poultry_feed/static/src/builder/**/*',
        ],
        'web.assets_tests': [
            'theme_rt_poultry_feed/static/tests/**/*',
        ],
    },
    'author': 'Ruhullahil',
    'license': 'LGPL-3',
}
