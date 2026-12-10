import json
from types import SimpleNamespace

from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


def _project(**overrides):
    values = {
        "conf_show_contracted_power": True,
        "conf_show_access_tariff": True,
        "conf_show_annual_consumption": True,
        "conf_show_participation": True,
        "conf_bank_details": True,
        "conf_accept_pending_subscription": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestInscriptionFormConfiguration(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env = self.env(context=dict(self.env.context, lang="en_US"))
        self.service = self.env[
            "energy_selfconsumption.create_inscription_selfconsumption"
        ]
        self.company = self.env.company
        self.partner = self.env["res.partner"].create(
            {
                "name": "Form configuration partner",
                "vat": "ES00000000T",
                "company_id": self.company.id,
                "company_ids": [(4, self.company.id)],
            }
        )
        self.project = self.env["energy_selfconsumption.selfconsumption"].search(
            [("company_id", "=", self.company.id)], limit=1
        )

    def test_complementary_fields_can_be_edited_from_the_inscription(self):
        inscription = self.env[
            "energy_selfconsumption.inscription_selfconsumption"
        ].search(
            [
                ("supply_point_id", "!=", False),
                ("supply_point_id.owner_id", "!=", False),
            ],
            limit=1,
        )
        if not inscription:
            self.skipTest("No inscription with a supply point and an owner")
        supply_point = inscription.supply_point_id
        owner = supply_point.owner_id
        new_use = "no" if supply_point.used_in_selfconsumption != "no" else "yes"
        new_vulnerability = "no" if owner.vulnerability_situation != "no" else "yes"
        new_consumption = (
            2345.0 if inscription.annual_electricity_use == 1234.0 else 1234.0
        )
        previous_message_ids = set(inscription.message_ids.ids)

        inscription.write(
            {
                "annual_electricity_use": new_consumption,
                "used_in_selfconsumption": new_use,
                "vulnerability_situation": new_vulnerability,
            }
        )

        self.assertEqual(inscription.annual_electricity_use, new_consumption)
        self.assertEqual(supply_point.used_in_selfconsumption, new_use)
        self.assertEqual(owner.vulnerability_situation, new_vulnerability)
        note = inscription.message_ids.filtered(
            lambda message: message.id not in previous_message_ids
            and "Changed values:" in (message.body or "")
        )[:1]
        self.assertTrue(note)
        body = str(note.body)
        self.assertIn("Annual electricity use", body)
        self.assertIn("Used in selfconsumption", body)
        self.assertIn("Vulnerability situation", body)
        self.assertIn(str(new_consumption), body)
        selection_labels = dict(
            owner._fields["vulnerability_situation"]._description_selection(self.env)
        )
        self.assertIn(selection_labels[new_vulnerability], body)
        self.assertIn(selection_labels[new_use], body)

    def test_partner_form_shows_vulnerability_as_readonly(self):
        field = self.env["res.partner"]._fields["vulnerability_situation"]
        self.assertIn("demonstrable vulnerability situation", field.help)
        arch = self.env["res.partner"].get_view(view_type="form")["arch"]
        node = etree.fromstring(arch).xpath(
            "//page[@name='personal_information_page']"
            "//group[@name='personal_information_group']"
            "/field[@name='vulnerability_situation']"
        )
        self.assertTrue(node)
        readonly = node[0].get("readonly")
        modifiers = json.loads(node[0].get("modifiers") or "{}")
        self.assertTrue(readonly in ("1", "True") or modifiers.get("readonly"))

    def test_vat_search_ignores_letter_case(self):
        found = self.service._get_partner("es00000000t", self.company.id)
        self.assertEqual(found, self.partner)

    def test_tariff_code_ignores_spaces_and_case(self):
        self.assertEqual(self.service.normalize_tariff_code("6.1 TD"), "6.1TD")
        self.assertEqual(self.service.normalize_tariff_code("3.0tdve"), "3.0TDVE")
        self.assertFalse(self.service.normalize_tariff_code("9.9TD"))

    def test_power_and_tariff_must_match_existing_rules(self):
        self.assertTrue(self.service.tariff_matches_power("2.0TD", 10))
        self.assertFalse(self.service.tariff_matches_power("3.0TD", 10))
        self.assertTrue(self.service.tariff_matches_power("3.0TDVE", 10))
        self.assertTrue(self.service.tariff_matches_power("6.1TD", 10))

    def test_hidden_fields_are_ignored_and_tariff_comes_from_power(self):
        values = {
            "inscription_partner_id_vat": "es00000000t",
            "supplypoint_contracted_power": "20",
            "tariff": "6.2TDVE",
            "inscriptionselfconsumption_annual_electricity_use": "4000",
            "inscriptionselfconsumption_participation": "2",
            "inscription_acc_number": "ES00",
        }
        error = self.service.prepare_inscription_values(
            values,
            _project(
                conf_show_access_tariff=False,
                conf_show_annual_consumption=False,
                conf_show_participation=False,
                conf_bank_details=False,
            ),
        )
        self.assertFalse(error)
        self.assertEqual(values["inscription_partner_id_vat"], "ES00000000T")
        self.assertEqual(values["tariff"], "3.0TD")
        self.assertEqual(values["supplypoint_contracted_power"], 20.0)
        self.assertEqual(
            values["inscriptionselfconsumption_annual_electricity_use"], 0.0
        )
        self.assertNotIn("inscriptionselfconsumption_participation", values)
        self.assertNotIn("inscription_acc_number", values)

    def test_tariff_only_stores_zero_power(self):
        values = {
            "supplypoint_contracted_power": "20",
            "supplypoint_tariff": "6.1 TD",
            "inscriptionselfconsumption_annual_electricity_use": "1000",
            "inscriptionselfconsumption_participation": "1",
        }
        error = self.service.prepare_inscription_values(
            values,
            _project(conf_show_contracted_power=False),
        )
        self.assertFalse(error)
        self.assertEqual(values["tariff"], "6.1TD")
        self.assertEqual(values["supplypoint_contracted_power"], 0.0)

    def test_incompatible_power_is_rejected(self):
        values = {
            "supplypoint_contracted_power": "10",
            "supplypoint_tariff": "3.0TD",
            "inscriptionselfconsumption_annual_electricity_use": "1000",
            "inscriptionselfconsumption_participation": "1",
        }
        error = self.service.prepare_inscription_values(values, _project())
        self.assertIn("incompatible", error)

    def test_blank_visible_tariff_is_required(self):
        values = {
            "supplypoint_contracted_power": "10",
            "tariff": False,
            "inscriptionselfconsumption_annual_electricity_use": "1000",
            "inscriptionselfconsumption_participation": "1",
        }
        error = self.service.prepare_inscription_values(values, _project())
        self.assertIn("Access tariff is required", error)

    def test_both_supply_fields_hidden_is_rejected(self):
        if not self.project:
            self.skipTest("No self-consumption project in this company")
        with self.assertRaises(ValidationError):
            self.project.write(
                {
                    "conf_show_contracted_power": False,
                    "conf_show_access_tariff": False,
                }
            )

    def test_hidden_participation_uses_the_first_option(self):
        if not self.project or not self.project.conf_participation_ids:
            self.skipTest("Project has no participation options")
        first = self.project.conf_participation_ids[:1]
        found = self.service._get_participation({}, self.project)
        self.assertEqual(found, first)

    def test_draft_subscription_creates_partner_without_invoice(self):
        share = self.env["product.product"].search(
            [
                ("is_share", "=", True),
                ("company_id", "in", [self.company.id, False]),
            ],
            limit=1,
        )
        if not share:
            self.skipTest("No share product in this company")
        project = SimpleNamespace(
            name="Early inscription project",
            company_id=self.company,
            conf_accept_pending_subscription=True,
        )
        subscription = (
            self.env["subscription.request"]
            .with_context(from_form=True)
            .create(
                {
                    "firstname": "Early",
                    "lastname": "Inscription",
                    "email": "early.inscription@example.com",
                    "gender": "other",
                    "address": "Inscription street 1",
                    "city": "Girona",
                    "zip_code": "17001",
                    "country_id": self.env.ref("base.es").id,
                    "lang": "en_US",
                    "ordered_parts": 1,
                    "share_product_id": share.id,
                    "company_id": self.company.id,
                    "vat": "ES21530014J",
                    "source": "manual",
                    "skip_iban_control": True,
                }
            )
        )
        self.assertEqual(subscription.state, "draft")
        self.assertFalse(subscription.partner_id)
        self.assertEqual(
            self.service._draft_subscription_without_partner("es21530014j", project),
            subscription,
        )
        self.assertFalse(
            self.service.resolve_inscription_partner("ES21530014J", project)
        )

        invoices_before = self.env["account.move"].search_count([])
        partner = self.service._create_partner_from_draft_subscription(
            subscription, project
        )

        self.assertEqual(subscription.state, "draft")
        self.assertEqual(subscription.partner_id, partner)
        self.assertEqual(partner.vat, "ES21530014J")
        self.assertIn(self.company, partner.company_ids)
        self.assertEqual(self.env["account.move"].search_count([]), invoices_before)
        self.assertIn("early inscription", subscription.message_ids[:1].body)
        self.assertFalse(
            self.service._draft_subscription_without_partner("ES21530014J", project)
        )
        self.assertEqual(
            self.service.resolve_inscription_partner("ES21530014J", project),
            partner,
        )
