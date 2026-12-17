from datetime import date, datetime

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.energy_selfconsumption.config import (
    DISTRIBUTION_STATE_ACTIVE,
    DISTRIBUTION_STATE_CANCELLED,
    DISTRIBUTION_STATE_DRAFT,
)

OWNER_CHANGE_WARNING = (
    "WARNING: After this table was created, an owner change was "
    "recorded on one of the supply points involved."
)


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestOwnerChangeOnDistributionTable(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.partner = cls.env["res.partner"].create(
            {"name": "Owner Change Member", "company_id": cls.company.id}
        )
        cls.other_partner = cls.env["res.partner"].create(
            {"name": "Owner Change Other", "company_id": cls.company.id}
        )
        cls.project = cls.env["energy_selfconsumption.selfconsumption"].create(
            {
                "name": "Owner change project",
                "type": cls.env.ref(
                    "energy_selfconsumption.selfconsumption_project_type"
                ).id,
                "code": "ES0021119448300637FDA219",
                "cil": "ES0021119448300637FD219",
                "state": "activation",
                "power": 100,
                "company_id": cls.company.id,
                "street": "Carrer de Sants, 79",
                "zip": "08014",
                "city": "Barcelona",
                "state_id": cls.env.ref("base.state_es_b").id,
                "country_id": cls.env.ref("base.es").id,
            }
        )
        cls.supply_point = cls.env["energy_selfconsumption.supply_point"].create(
            {
                "code": "ES0031400000000002HX",
                "street": "Carrer de Sants, 79",
                "zip": "08014",
                "city": "Barcelona",
                "state_id": cls.env.ref("base.state_es_b").id,
                "country_id": cls.env.ref("base.es").id,
                "owner_id": cls.partner.id,
                "partner_id": cls.partner.id,
                "company_id": cls.company.id,
            }
        )
        cls.env["energy_selfconsumption.inscription_selfconsumption"].create(
            {
                "project_id": cls.project.project_id.id,
                "selfconsumption_project_id": cls.project.id,
                "partner_id": cls.partner.id,
                "company_id": cls.company.id,
                "effective_date": date(2026, 3, 2),
                "supply_point_id": cls.supply_point.id,
                "accept": True,
                "member": True,
            }
        )

    def _table(self):
        return self.env["energy_selfconsumption.distribution_table"].create(
            {
                "selfconsumption_project_id": self.project.id,
                "type": "fixed",
                "state": DISTRIBUTION_STATE_DRAFT,
            }
        )

    def _assign(self, table):
        return self.env["energy_selfconsumption.supply_point_assignation"].create(
            {
                "distribution_table_id": table.id,
                "supply_point_id": self.supply_point.id,
                "coefficient": 1.0,
            }
        )

    def _wizard(self, partner, owner):
        return self.env["energy_selfconsumption.supply_point.modify.wizard"].create(
            {
                "supply_point_id": self.supply_point.id,
                "partner_id": partner.id,
                "owner_id": owner.id,
                "original_partner_id": self.supply_point.partner_id.id,
                "original_owner_id": self.supply_point.owner_id.id,
            }
        )

    def test_creation_does_not_stamp_the_owner_change(self):
        self.assertFalse(self.supply_point.last_owner_id_change)

    def test_cooperator_change_does_not_stamp_the_owner_change(self):
        self._wizard(self.other_partner, self.partner).action_confirm()
        self.assertEqual(self.supply_point.partner_id, self.other_partner)
        self.assertEqual(self.supply_point.owner_id, self.partner)
        self.assertFalse(self.supply_point.last_owner_id_change)

    def test_owner_change_wizard_stamps_the_datetime(self):
        self._wizard(self.partner, self.other_partner).action_confirm()
        self.assertEqual(self.supply_point.owner_id, self.other_partner)
        self.assertTrue(self.supply_point.last_owner_id_change)

    def test_cancelled_inscription_owner_change_stamps_the_datetime(self):
        service = self.env["energy_selfconsumption.create_inscription_selfconsumption"]
        service._apply_cancelled_partner_changes(
            self.supply_point, self.partner, self.other_partner
        )
        self.assertEqual(self.supply_point.owner_id, self.other_partner)
        self.assertTrue(self.supply_point.last_owner_id_change)

    def test_line_shows_the_change_inside_the_table_window(self):
        table = self._table()
        line = self._assign(table)
        self.supply_point.last_owner_id_change = datetime(2020, 1, 1, 12, 0, 0)
        self.assertFalse(line.owner_change_date)
        self.assertFalse(table.owner_change_warning)

        self.supply_point.last_owner_id_change = fields.Datetime.now()
        utc_line = line.with_context(tz="UTC")
        self.assertEqual(
            utc_line.owner_change_date,
            fields.Date.context_today(utc_line),
        )
        self.assertEqual(table.owner_change_warning, OWNER_CHANGE_WARNING)

        table.write(
            {"state": DISTRIBUTION_STATE_ACTIVE, "date_start": date(2026, 6, 16)}
        )
        self.supply_point.last_owner_id_change = datetime(2026, 6, 15, 23, 0, 0)
        self.assertEqual(
            line.with_context(tz="Europe/Madrid").owner_change_date,
            date(2026, 6, 16),
        )
        line.invalidate_recordset(["owner_change_date"])
        self.assertFalse(line.with_context(tz="UTC").owner_change_date)

        self.supply_point.last_owner_id_change = datetime(2026, 6, 16, 8, 0, 0)
        self.assertEqual(
            line.with_context(tz="UTC").owner_change_date, date(2026, 6, 16)
        )
        self.supply_point.last_owner_id_change = datetime(2026, 5, 1, 8, 0, 0)
        self.assertFalse(line.with_context(tz="UTC").owner_change_date)
        self.assertFalse(table.owner_change_warning)

        table.write(
            {
                "state": DISTRIBUTION_STATE_CANCELLED,
                "date_end": date(2026, 6, 30),
            }
        )
        self.supply_point.last_owner_id_change = datetime(2026, 6, 29, 8, 0, 0)
        self.assertEqual(
            line.with_context(tz="UTC").owner_change_date, date(2026, 6, 29)
        )
        self.assertEqual(table.owner_change_warning, OWNER_CHANGE_WARNING)
        self.supply_point.last_owner_id_change = datetime(2026, 6, 30, 8, 0, 0)
        self.assertFalse(line.with_context(tz="UTC").owner_change_date)
        self.assertFalse(table.owner_change_warning)


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestCooperatorMembershipAction(TransactionCase):
    def test_cooperator_list_includes_every_member(self):
        action = self.env.ref(
            "energy_communities_cooperator.action_cooperative_membership_cooperator"
        )
        self.assertEqual(action.domain, "[('member', '=', True)]")
