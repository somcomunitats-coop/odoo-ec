from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestCupsMandate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Agustin Two CUPS",
                "company_id": cls.company.id,
            }
        )
        cls.first_bank = cls._bank("ES9121000418450200051332")
        cls.second_bank = cls._bank("ES7921000813610123456789")
        cls.first_mandate = cls._mandate(cls.first_bank, date(2024, 3, 2))
        cls.second_mandate = cls._mandate(cls.second_bank, date(2025, 6, 1))
        cls.project = cls.env["energy_selfconsumption.selfconsumption"].create(
            {
                "name": "CUPS mandate project",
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
        cls.first_point = cls._supply_point("ES0031400000000001HD")
        cls.second_point = cls._supply_point("ES0031400000000002HX")
        cls.first_inscription = cls._inscription(cls.first_point, cls.first_mandate)
        cls.second_inscription = cls._inscription(cls.second_point, cls.second_mandate)
        cls.table = cls.env["energy_selfconsumption.distribution_table"].create(
            {
                "selfconsumption_project_id": cls.project.id,
                "type": "fixed",
                "state": "process",
            }
        )
        cls.first_assignation = cls._assignation(cls.first_point)
        cls.second_assignation = cls._assignation(cls.second_point)
        cls.wizard = cls.env[
            "energy_selfconsumption.define_invoicing_mode.wizard"
        ].create(
            {
                "selfconsumption_id": cls.project.id,
                "invoicing_mode": "power_acquired",
                "price": 1.0,
                "recurring_rule_type": "monthly",
                "recurring_interval": 1,
                "recurring_invoicing_type": "pre-paid",
            }
        )

    @classmethod
    def _bank(cls, acc_number):
        return cls.env["res.partner.bank"].create(
            {
                "acc_number": acc_number,
                "partner_id": cls.partner.id,
            }
        )

    @classmethod
    def _mandate(cls, bank, signature_date):
        return cls.env["account.banking.mandate"].create(
            {
                "format": "sepa",
                "type": "recurrent",
                "state": "valid",
                "signature_date": signature_date,
                "partner_bank_id": bank.id,
                "partner_id": cls.partner.id,
                "company_id": cls.company.id,
            }
        )

    @classmethod
    def _supply_point(cls, cups_code):
        return cls.env["energy_selfconsumption.supply_point"].create(
            {
                "code": cups_code,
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

    @classmethod
    def _inscription(cls, supply_point, mandate):
        return cls.env["energy_selfconsumption.inscription_selfconsumption"].create(
            {
                "project_id": cls.project.project_id.id,
                "selfconsumption_project_id": cls.project.id,
                "partner_id": cls.partner.id,
                "company_id": cls.company.id,
                "effective_date": date(2026, 3, 2),
                "mandate_id": mandate.id,
                "supply_point_id": supply_point.id,
                "accept": True,
                "member": True,
            }
        )

    @classmethod
    def _assignation(cls, supply_point):
        return cls.env["energy_selfconsumption.supply_point_assignation"].create(
            {
                "distribution_table_id": cls.table.id,
                "supply_point_id": supply_point.id,
                "coefficient": 0.5,
            }
        )

    def test_sale_order_metadata_uses_each_cups_mandate(self):
        self.wizard._validate_mandates(self.table)
        mandates = set()
        for assignation, inscription in (
            (self.first_assignation, self.first_inscription),
            (self.second_assignation, self.second_inscription),
        ):
            found, mandate_id = self.wizard._mandate_for_assignation(assignation)
            metadata = self.wizard._prepare_sale_order_metadata(assignation, mandate_id)
            self.assertEqual(found, inscription)
            self.assertEqual(metadata["mandate_id"], inscription.mandate_id.id)
            self.assertEqual(
                metadata["supply_point_id"], inscription.supply_point_id.id
            )
            mandates.add(mandate_id)
        self.assertEqual(mandates, {self.first_mandate.id, self.second_mandate.id})

    def test_missing_mandate_names_the_cups(self):
        self.second_inscription.mandate_id = False
        with self.assertRaises(ValidationError) as error:
            self.wizard._validate_mandates(self.table)
        self.assertIn(self.second_point.code, str(error.exception))

    def test_bank_list_offers_only_accounts_with_a_valid_mandate(self):
        bare_bank = self._bank("ES8200000000000000000000")
        draft_bank = self.env["res.partner.bank"].create(
            {
                "acc_number": "ES6011111111111111111111",
                "partner_id": self.partner.id,
            }
        )
        self.env["account.banking.mandate"].create(
            {
                "format": "sepa",
                "type": "recurrent",
                "state": "draft",
                "signature_date": date(2024, 1, 1),
                "partner_bank_id": draft_bank.id,
                "partner_id": self.partner.id,
                "company_id": self.company.id,
            }
        )
        other = self.env["res.partner"].create(
            {"name": "Other partner", "company_id": self.company.id}
        )
        other_bank = self.env["res.partner.bank"].create(
            {
                "acc_number": "ES9121000418450200051332",
                "partner_id": other.id,
            }
        )
        self.env["account.banking.mandate"].create(
            {
                "format": "sepa",
                "type": "recurrent",
                "state": "valid",
                "signature_date": date(2024, 1, 1),
                "partner_bank_id": other_bank.id,
                "partner_id": other.id,
                "company_id": self.company.id,
            }
        )
        bank_wizard = (
            self.env["energy_selfconsumption.set_iban_inscriptions_wizard"]
            .with_context(active_id=self.project.id)
            .create({})
        )
        line = bank_wizard.set_iban_inscriptions_line_wizard_ids.filtered(
            lambda wizard_line: wizard_line.inscription_id == self.first_inscription
        )
        offered = line.valid_partner_bank_ids
        self.assertIn(self.first_bank, offered)
        self.assertIn(self.second_bank, offered)
        self.assertNotIn(bare_bank, offered)
        self.assertNotIn(draft_bank, offered)
        self.assertNotIn(other_bank, offered)

    def test_bank_wizard_keeps_valid_mandate_and_requires_date_for_a_new_one(self):
        bank_wizard = (
            self.env["energy_selfconsumption.set_iban_inscriptions_wizard"]
            .with_context(active_id=self.project.id)
            .create({})
        )
        line = bank_wizard.set_iban_inscriptions_line_wizard_ids.filtered(
            lambda wizard_line: wizard_line.inscription_id == self.first_inscription
        )
        self.assertEqual(line.partner_bank_id, self.first_bank)
        self.assertEqual(line.date_mandate, self.first_mandate.signature_date)
        self.assertTrue(line.has_valid_mandate)

        line.partner_bank_id = self.second_bank
        line._onchange_partner_bank_id()
        self.assertEqual(line.date_mandate, self.second_mandate.signature_date)

        new_bank = self._bank("ES8200000000000000000000")
        line.partner_bank_id = new_bank
        line._onchange_partner_bank_id()
        self.assertFalse(line.date_mandate)
        success, error_message = bank_wizard._process_inscription_line(line)
        self.assertFalse(success)
        self.assertIn(new_bank.acc_number, error_message)

        line.date_mandate = date(2026, 1, 15)
        success, error_message = bank_wizard._process_inscription_line(line)
        self.assertTrue(success, error_message)
        created = line.inscription_id.mandate_id
        self.assertEqual(created.partner_bank_id, new_bank)
        self.assertEqual(created.signature_date, date(2026, 1, 15))
        self.assertEqual(created.state, "valid")

        line.partner_bank_id = self.first_bank
        line.date_mandate = date(2020, 1, 1)
        success, error_message = bank_wizard._process_inscription_line(line)
        self.assertTrue(success, error_message)
        self.assertEqual(line.inscription_id.mandate_id, self.first_mandate)
        self.assertEqual(self.first_mandate.signature_date, date(2024, 3, 2))
