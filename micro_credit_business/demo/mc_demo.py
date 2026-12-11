"""Demo data loader: master data, members, loans and ~5 weeks of simulated collection history."""
from datetime import timedelta

from odoo import Command, api, fields, models


class McDemo(models.AbstractModel):
    _name = 'mc.demo'
    _description = "Micro Credit Demo Data Loader"

    @api.model
    def load(self):
        company = self.env.company
        # accounts / journals are normally created by the post-init hook, which runs after demo data
        company._mc_setup_accounting()
        masters = self._demo_masters(company)
        users = self._demo_users()
        territories = self._demo_territories(company, users)
        members = self._demo_members(company, territories, masters)
        today = fields.Date.context_today(self)
        start = today - timedelta(days=35)
        self._demo_contracts(company, members, masters, start)
        self._demo_history(company, start, today)
        self._demo_entries(company, territories, today)
        return True

    # ------------------------------------------------------------------
    @api.model
    def _demo_masters(self, company):
        env = self.env
        duration = env['mc.duration.type'].create({'name': "6 Months", 'duration_in_days': 180})
        weekly = env['mc.collection.type'].create({'name': "Weekly", 'duration_in_days': 7})
        daily = env['mc.collection.type'].create({'name': "Daily", 'duration_in_days': 1})
        pricing = {}
        for key, ctype, count in (('weekly', weekly, 24), ('daily', daily, 150)):
            pricing[key] = env['mc.pricing'].create({
                'company_id': company.id, 'duration_type_id': duration.id,
                'collection_type_id': ctype.id, 'interest_rate': 15.0, 'penalty_rate': 0.0,
                'installment_count': count, 'savings_interest_rate': 4.0, 'dps_interest_rate': 8.0})
        account_type = env['mc.account.type'].create({'name': "General Savings"})
        env['mc.holiday'].create([
            {'name': "Friday", 'is_weekend': True, 'week_day': '4', 'company_id': company.id},
        ])
        return {'duration': duration, 'weekly': weekly, 'daily': daily,
                'pricing': pricing, 'account_type': account_type}

    @api.model
    def _demo_users(self):
        group = self.env.ref('micro_credit_business.group_mc_collector')
        users = {}
        for login, name in (('collector1', "Collector One"), ('collector2', "Collector Two")):
            users[login] = self.env['res.users'].with_context(no_reset_password=True).create({
                'name': name, 'login': login, 'password': login,
                'email': "%s@example.com" % login,
                'group_ids': [Command.link(group.id)]})
        users['admin'] = self.env.ref('base.user_admin')
        return users

    @api.model
    def _demo_territories(self, company, users):
        Region = self.env['mc.region']
        Territory = self.env['mc.territory']
        north = Region.create({'name': "North Region", 'code': 'NR', 'company_id': company.id,
                               'manager_id': users['admin'].id})
        south = Region.create({'name': "South Region", 'code': 'SR', 'company_id': company.id,
                               'manager_id': users['admin'].id})
        since = fields.Date.context_today(self) - timedelta(days=60)
        result = []
        for name, code, region, manager in (
                ("Rampura", 'RAM', north, users['collector1']),
                ("Mirpur", 'MIR', north, users['collector2']),
                ("Savar", 'SAV', south, users['admin'])):
            territory = Territory.create({'name': name, 'code': code, 'region_id': region.id,
                                          'company_id': company.id})
            self.env['mc.territory.assignment'].create({
                'territory_id': territory.id, 'user_id': manager.id, 'date_from': since,
                'reason': "Initial assignment"})
            result.append(territory)
        return result

    @api.model
    def _demo_members(self, company, territories, masters):
        names = [
            ("Rahima Begum", "Abdul Karim", "Jahanara Begum"), ("Salma Khatun", "Md. Hanif", "Rokeya Khatun"),
            ("Fatema Akter", "Nurul Islam", "Amena Khatun"), ("Nasima Khatun", "Abul Hossain", "Morjina Begum"),
            ("Sufia Begum", "Md. Selim", "Hasina Begum"), ("Rina Akter", "Shahidul Alam", "Kulsum Begum"),
            ("Jesmin Akter", "Md. Rafiq", "Salma Begum"), ("Morium Begum", "Abdur Rahman", "Khodeja Begum"),
            ("Shapla Khatun", "Md. Jalal", "Nurjahan Begum"), ("Parveen Akter", "Md. Babul", "Rabeya Khatun"),
            ("Taslima Begum", "Md. Kamal", "Rehana Begum"), ("Shirin Akter", "Md. Anwar", "Laila Begum"),
        ]
        # members per territory: 5 / 4 / 3
        layout = [0] * 5 + [1] * 4 + [2] * 3
        members = []
        for i, ((name, father, mother), tidx) in enumerate(zip(names, layout), start=1):
            partner = self.env['res.partner'].create({
                'name': name, 'is_mc_member': True,
                'mc_code': "MC%04d" % i, 'nid_no': "19%08d" % (12345600 + i),
                'father_name': father, 'mother_name': mother, 'mobile': "017%08d" % (11000000 + i),
                'mc_territory_id': territories[tidx].id, 'street': "House %d, Village Road" % i,
                'city': "Dhaka", 'country_id': self.env.ref('base.bd').id,
                'mc_nominee_ids': [Command.create({
                    'name': "%s (nominee)" % father, 'relation': "Husband", 'percent': 100.0})],
            })
            account = self.env['mc.account'].create({
                'name': "M-%03d" % i, 'partner_id': partner.id,
                'account_type_id': masters['account_type'].id, 'book_no': "B%03d" % i})
            members.append(account)
        return members

    @api.model
    def _demo_contracts(self, company, members, masters, start):
        # (member index, type, principal, collection, actual per visit, dps per visit)
        specs = [
            (0, 'loan', 1000, 'weekly', 60, 0), (1, 'loan', 2000, 'weekly', 120, 0),
            (2, 'loan', 5000, 'weekly', 300, 0), (3, 'loan', 1000, 'weekly', 60, 0),
            (4, 'dps', 0, 'weekly', 0, 100), (5, 'dps_and_loan', 2000, 'weekly', 150, 30),
            (6, 'loan', 1000, 'daily', 10, 0), (7, 'loan', 2000, 'weekly', 120, 0),
            (8, 'loan', 5000, 'weekly', 300, 0), (9, 'loan', 1000, 'weekly', 60, 0),
            (11, 'loan', 2000, 'weekly', 120, 0),
        ]
        Contract = self.env['mc.contract']
        for n, (idx, type_, principal, ckey, actual, dps) in enumerate(specs):
            ctype = masters[ckey]
            pricing = masters['pricing'].get(ckey)
            date = start + timedelta(days=n % 3)
            interval = ctype.duration_in_days
            if interval == 7 and (date + timedelta(days=7)).weekday() == 4:
                date += timedelta(days=1)  # Friday is the weekend: do not start on a skipped day
            count = pricing.installment_count if type_ != 'dps' else 0
            contract = Contract.create({
                'account_id': members[idx].id, 'type': type_, 'date': date,
                'duration_type_id': masters['duration'].id, 'collection_type_id': ctype.id,
                'principal': principal, 'interest_rate': pricing.interest_rate if principal else 0.0,
                'penalty_rate': 0.0, 'savings_interest_rate': pricing.savings_interest_rate,
                'installment_count': count, 'actual_installment_amount': actual, 'dps_amount': dps,
                'collection_interval': interval, 'first_collection_date': date + timedelta(days=interval),
                'initial_savings_amount': 100.0 if type_ != 'dps' else 0.0,
                'initial_dps_amount': 100.0 if type_ in ('dps', 'dps_and_loan') else 0.0,
            })
            contract.action_confirm()

    @api.model
    def _demo_history(self, company, start, today):
        """Replay the nightly planning and post the sheets of every past working day."""
        planning = self.env['mc.planning']
        Sheet = self.env['mc.collection.sheet']
        day = start
        while day <= today:
            planning._run_for_company(company, day)
            if day < today:
                for sheet in Sheet.search([('date', '=', day), ('state', '=', 'draft')]):
                    sheet.action_fill_expected()
                    # some members are missed so that marge lines and balances differ
                    for i, line in enumerate(sheet.line_ids.sorted('sl')):
                        if (i + day.toordinal()) % 5 == 0:
                            line.write({'savings': 0.0, 'installment': 0.0, 'dps': 0.0})
                    sheet.action_post()
            day += timedelta(days=1)

    @api.model
    def _demo_entries(self, company, territories, today):
        EntryType = self.env['mc.entry.type']
        fuel = EntryType.search([('name', '=', "Fuel"), ('company_id', '=', company.id)], limit=1)
        other = EntryType.search([('name', '=', "Other Income"), ('company_id', '=', company.id)], limit=1)
        entries = self.env['mc.entry'].create([
            {'entry_type_id': fuel.id, 'territory_id': territories[0].id, 'amount': 500.0,
             'date': today - timedelta(days=3), 'remarks': "Motorbike fuel"},
            {'entry_type_id': other.id, 'territory_id': territories[1].id, 'amount': 200.0,
             'date': today - timedelta(days=2), 'remarks': "Passbook fee"},
        ])
        entries.action_post()
