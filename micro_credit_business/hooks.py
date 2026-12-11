def post_init_hook(env):
    '''Create accounts, journals and analytic plans for every company having a chart.

    Companies without a chart are set up later (ir.module _register_hook), because loading
    a chart of accounts deletes the accounts created before it.'''
    env['res.company'].sudo().search([('chart_template', '!=', False)])._mc_setup_accounting()
