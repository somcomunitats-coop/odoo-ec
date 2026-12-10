import json
from unittest import SkipTest

import pandas as pd
from lxml import etree

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestDistributionTableImport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env["energy_selfconsumption.selfconsumption"].search(
            [], limit=1
        )
        if not cls.project:
            raise SkipTest("No self-consumption project available")
        cls.inscription = cls.env[
            "energy_selfconsumption.inscription_selfconsumption"
        ].search(
            [
                ("selfconsumption_project_id", "=", cls.project.id),
                ("supply_point_id.code", "!=", False),
            ],
            limit=1,
        )

    def test_import_delimiter_defaults_to_semicolon(self):
        wizard = self.env[
            "energy_selfconsumption.distribution_table_import.wizard"
        ].create({})
        self.assertEqual(wizard.delimiter, ";")
        options = self.env[
            "report.energy_selfconsumption.distribution_table.csv"
        ].csv_report_options(["ES0021000000000000AA"], "fixed")
        self.assertEqual(options["delimiter"], ";")

    def test_fixed_import_skips_unknown_cups_and_updates_existing(self):
        if not self.inscription:
            self.skipTest("No inscription with a CUPS available")
        supply_point = self.inscription.supply_point_id
        table = self.env["energy_selfconsumption.distribution_table"].create(
            {
                "selfconsumption_project_id": self.project.id,
                "type": "fixed",
                "company_id": supply_point.company_id.id,
            }
        )
        wizard = self.env[
            "energy_selfconsumption.distribution_table_import.wizard"
        ].create({})
        cups = supply_point.code

        created = wizard.prepare_fixed_csv_values(
            self._frame([(cups, "0,40"), ("ES0000000000000000ZZ0F", "0,10")]),
            table,
        )
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["supply_point_id"], supply_point.id)
        self.assertAlmostEqual(created[0]["coefficient"], 0.40)
        self.assertTrue(
            self._note_contains(table, "there is no supply point linked to this CUPS")
        )

        self.env["energy_selfconsumption.supply_point_assignation"].create(
            {
                "distribution_table_id": table.id,
                "supply_point_id": supply_point.id,
                "coefficient": created[0]["coefficient"],
            }
        )
        table.invalidate_recordset()
        repeated = wizard.prepare_fixed_csv_values(self._frame([(cups, "0.40")]), table)
        self.assertFalse(repeated)
        self.assertTrue(self._note_contains(table, "already exists in the table"))

        updated = wizard.prepare_fixed_csv_values(self._frame([(cups, "0,55")]), table)
        self.assertFalse(updated)
        self.assertAlmostEqual(table.supply_point_assignation_ids.coefficient, 0.55)
        self.assertTrue(self._note_contains(table, "has been updated"))

    def test_fixed_import_requires_an_inscription(self):
        if not self.inscription:
            self.skipTest("No inscription with a CUPS available")
        company = self.inscription.supply_point_id.company_id
        linked_ids = (
            self.env["energy_selfconsumption.inscription_selfconsumption"]
            .search([("supply_point_id.company_id", "=", company.id)])
            .supply_point_id.ids
        )
        bare_point = self.env["energy_selfconsumption.supply_point"].search(
            [
                ("company_id", "=", company.id),
                ("id", "not in", linked_ids),
                ("code", "!=", False),
            ],
            limit=1,
        )
        if not bare_point:
            self.skipTest("No supply point without an inscription")
        table = self.env["energy_selfconsumption.distribution_table"].create(
            {
                "selfconsumption_project_id": self.project.id,
                "type": "fixed",
                "company_id": company.id,
            }
        )
        wizard = self.env[
            "energy_selfconsumption.distribution_table_import.wizard"
        ].create({})
        values = wizard.prepare_fixed_csv_values(
            self._frame([(bare_point.code, "0.20")]), table
        )
        self.assertFalse(values)
        self.assertTrue(self._note_contains(table, "has no inscription"))

    def test_partner_buttons_count_each_person_once(self):
        if not self.inscription:
            self.skipTest("No inscription with a CUPS available")
        supply_point = self.inscription.supply_point_id
        table = self.env["energy_selfconsumption.distribution_table"].create(
            {
                "selfconsumption_project_id": self.project.id,
                "type": "fixed",
                "company_id": supply_point.company_id.id,
            }
        )
        self.env["energy_selfconsumption.supply_point_assignation"].create(
            {
                "distribution_table_id": table.id,
                "supply_point_id": supply_point.id,
                "coefficient": 0.25,
            }
        )
        same_partner = self.env[
            "energy_selfconsumption.inscription_selfconsumption"
        ].search(
            [
                ("selfconsumption_project_id", "=", self.project.id),
                ("partner_id", "=", supply_point.partner_id.id),
                ("supply_point_id", "!=", supply_point.id),
            ],
            limit=1,
        )
        if same_partner:
            self.env["energy_selfconsumption.supply_point_assignation"].create(
                {
                    "distribution_table_id": table.id,
                    "supply_point_id": same_partner.supply_point_id.id,
                    "coefficient": 0.25,
                }
            )
        self.assertEqual(table.member_count, 1)
        self.assertGreaterEqual(table.owner_count, 1)
        action = table.action_open_members()
        self.assertIn(supply_point.partner_id.id, action["domain"][0][2])

    def test_generate_wizard_orders_lines_by_registration_date(self):
        if not self.inscription:
            self.skipTest("No inscription with a CUPS available")
        wizard = (
            self.env["change.distribution.table.import.wizard"]
            .with_context(default_selfconsumption_project_id=self.project.id)
            .create({})
        )
        lines = wizard.change_distribution_table_import_line_wizard_ids
        self.assertTrue(lines)
        dates = [line.registration_date for line in lines]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(lines[0].cups, lines[0].inscription_id.code)

    def test_distribution_lines_lock_the_supply_point_and_show_the_member(self):
        arch = etree.fromstring(
            self.env["energy_selfconsumption.distribution_table"].get_view(
                view_type="form"
            )["arch"]
        )
        columns = arch.xpath(
            "//field[@name='supply_point_assignation_ids']//tree/field"
        )
        names = [column.get("name") for column in columns]
        self.assertTrue(
            self._column_is_readonly(columns[names.index("supply_point_id")])
        )
        self.assertEqual(names[names.index("owner_id") + 1], "partner_id")
        member = columns[names.index("partner_id")]
        self.assertTrue(self._column_is_readonly(member))
        self.assertEqual(member.get("string"), "Member")
        assignation = self.env["energy_selfconsumption.supply_point_assignation"]
        self.assertEqual(
            assignation._fields["partner_id"].related, "supply_point_id.partner_id"
        )

    def _column_is_readonly(self, column):
        if column.get("readonly") in ("1", "True"):
            return True
        modifiers = json.loads(column.get("modifiers") or "{}")
        return bool(modifiers.get("readonly"))

    def _frame(self, rows):
        return pd.DataFrame(
            [{"CUPS": cups, "Coefficient": coefficient} for cups, coefficient in rows]
        )

    def _note_contains(self, table, text):
        return any(text in (message.body or "") for message in table.message_ids)
