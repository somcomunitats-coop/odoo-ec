from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

INVALID_CUPS = "ES0021830910216004BC"
VALID_CUPS = "ES0396269610283393CF"


@tagged("-at_install", "post_install", "energy_selfconsumption")
class TestCreateInscriptionCups(TransactionCase):
    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.company.partner_id.write(
            {
                "country_id": self.env.ref("base.es").id,
                "state_id": self.env.ref("base.state_es_b").id,
            }
        )
        self.partner = self.env["res.partner"].create(
            {
                "name": "Inscription CUPS partner",
                "vat": "ESA00000000",
                "company_id": self.company.id,
            }
        )
        self.service = self.env[
            "energy_selfconsumption.create_inscription_selfconsumption"
        ]
        self.project = self.env["energy_selfconsumption.selfconsumption"].search(
            [("company_id", "=", self.company.id)], limit=1
        )

    def _values(self, cups):
        return {
            "inscription_partner_id_vat": self.partner.vat,
            "supplypoint_owner_id_vat": self.partner.vat,
            "supplypoint_cups": cups,
            "supplypoint_street": "Test street",
            "supplypoint_city": "Barcelona",
            "supplypoint_zip": "08014",
            "supplypoint_cadastral_reference": "",
            "supplypoint_contracted_power": "3.0",
        }

    def _supply_points(self, cups):
        return (
            self.env["energy_selfconsumption.supply_point"]
            .sudo()
            .search([("code", "=", cups)])
        )

    def test_invalid_cups_is_rejected_and_creates_nothing(self):
        Inscription = self.env["energy_project.inscription"].sudo()
        before_inscriptions = Inscription.search_count([])
        service_model = type(self.service)
        with patch.object(
            service_model, "_get_partner", return_value=self.partner
        ), patch.object(service_model, "_is_cooperator", return_value=True):
            error, message = self.service.create_inscription(
                self._values(INVALID_CUPS), self.project
            )

        self.assertTrue(error)
        self.assertIn(INVALID_CUPS, str(message))
        self.assertFalse(self._supply_points(INVALID_CUPS))
        self.assertEqual(Inscription.search_count([]), before_inscriptions)

    def test_failure_after_supply_point_create_rolls_back(self):
        if not self.project:
            self.skipTest("No self-consumption project in this company")
        Inscription = self.env["energy_project.inscription"].sudo()
        before_inscriptions = Inscription.search_count([])
        service_model = type(self.service)
        with patch.object(
            service_model, "_get_partner", return_value=self.partner
        ), patch.object(
            service_model, "_is_cooperator", return_value=True
        ), patch.object(
            service_model, "_is_partner_already_registered", return_value=False
        ), patch.object(
            service_model, "_get_participation", return_value=False
        ):
            error, message = self.service.create_inscription(
                self._values(VALID_CUPS), self.project
            )

        self.assertTrue(error)
        self.assertFalse(self._supply_points(VALID_CUPS))
        self.assertEqual(Inscription.search_count([]), before_inscriptions)

    def _demo_inscription(self):
        inscription = self.env.ref(
            "energy_selfconsumption.inscription_selfconsumption_1_selfconsumption_1_demo",
            raise_if_not_found=False,
        )
        if inscription and inscription.participation_id and inscription.supply_point_id:
            return inscription
        candidates = self.env[
            "energy_selfconsumption.inscription_selfconsumption"
        ].search(
            [
                ("participation_id", "!=", False),
                ("supply_point_id", "!=", False),
                ("partner_id", "!=", False),
            ],
            limit=20,
        )
        for candidate in candidates:
            siblings = candidate.selfconsumption_project_id.inscription_ids.filtered(
                lambda item: item.partner_id == candidate.partner_id
                and item.code == candidate.code
                and item.id != candidate.id
                and item.state != "cancelled"
            )
            if not siblings:
                return candidate
        return self.env["energy_selfconsumption.inscription_selfconsumption"]

    def test_cancelled_inscription_of_the_same_cooperator_can_be_reused(self):
        inscription = self._demo_inscription()
        if not inscription or not inscription.participation_id:
            self.skipTest("Demo inscription is not available")
        inscription.write({"state": "cancelled", "participation_real_quantity": 2.0})
        project = inscription.selfconsumption_project_id
        partner = inscription.partner_id
        code = inscription.code

        self.assertFalse(
            self.service._is_partner_already_registered(project, partner, code)
        )
        self.assertEqual(
            self.service._cancelled_same_partner_inscription(project, partner, code),
            inscription,
        )

        self.service._reuse_inscription_record(
            inscription,
            project,
            partner,
            inscription.effective_date,
            inscription.mandate_id,
            inscription.participation_id,
            12.0,
            inscription.supply_point_id,
        )

        self.assertEqual(inscription.state, "inactive")
        self.assertEqual(inscription.participation_real_quantity, 0.0)
        self.assertEqual(
            inscription.participation_assigned_quantity,
            inscription.participation_id.quantity,
        )
        self.assertEqual(inscription.annual_electricity_use, 12.0)
        self.assertTrue(
            inscription.message_ids.filtered(
                lambda message: "inactive" in (message.body or "")
                or "inactiva" in (message.body or "")
            )
        )

    def test_another_cooperator_is_rejected_until_the_inscription_is_cancelled(self):
        inscription = self._demo_inscription()
        if not inscription:
            self.skipTest("No inscription is available")
        other = self.env["res.partner"].search(
            [("id", "!=", inscription.partner_id.id)], limit=1
        )
        if not other:
            self.skipTest("No second partner is available")
        project = inscription.selfconsumption_project_id
        code = inscription.code
        inscription.write({"state": "inactive"})
        message = self.service._different_cooperator_message(project, other, code)
        self.assertTrue(message)
        self.assertIn(project.company_id.email or "", message)

        inscription.write({"state": "cancelled"})
        self.assertFalse(
            self.service._different_cooperator_message(project, other, code)
        )
        self.assertEqual(
            self.service._latest_cancelled_inscription(project, code), inscription
        )

    def _submit_form(self, inscription, partner, state="cancelled"):
        """Send the public form again for an existing inscription."""
        inscription.write({"state": state})
        inscription.supply_point_id.write({"active": False})
        values = self._values(inscription.code)
        values["inscription_partner_id_vat"] = partner.vat or "ESX0000000X"
        values["supplypoint_owner_id_vat"] = partner.vat or "ESX0000000X"
        service_model = type(self.service)
        with patch.object(
            service_model, "prepare_inscription_values", return_value=False
        ), patch.object(
            service_model, "resolve_inscription_partner", return_value=partner
        ), patch.object(
            service_model, "_get_owner", return_value=partner
        ), patch.object(
            service_model,
            "_get_participation",
            return_value=inscription.participation_id,
        ), patch.object(
            service_model, "_create_bank_mandate", return_value=(False, False)
        ):
            return self.service.with_context(
                inscription_public_form=True
            ).create_inscription(values, inscription.selfconsumption_project_id)

    def test_cancelled_form_reuses_the_inscription_and_supply_point(self):
        inscription = self._demo_inscription()
        if not inscription:
            self.skipTest("No inscription is available")
        supply_point = inscription.supply_point_id
        project = inscription.selfconsumption_project_id
        code = inscription.code
        supply_point_model = self.env[
            "energy_selfconsumption.supply_point"
        ].with_context(active_test=False)
        before_ids = supply_point_model.search(
            [("code", "=", code), ("company_id", "=", project.company_id.id)]
        ).ids
        inscription_count = len(project.inscription_ids)
        partner = inscription.partner_id
        previous_note_ids = set(inscription.message_ids.ids)

        error, message = self._submit_form(inscription, partner)

        self.assertFalse(error, message)
        self.assertEqual(inscription.state, "inactive")
        self.assertEqual(inscription.partner_id, partner)
        self.assertEqual(inscription.supply_point_id, supply_point)
        self.assertEqual(inscription.participation_real_quantity, 0.0)
        self.assertTrue(supply_point.active)
        self.assertTrue(
            self._note_posted_by_administrator(inscription, previous_note_ids)
        )
        self.assertEqual(supply_point.partner_id, partner)
        after_ids = supply_point_model.search(
            [("code", "=", code), ("company_id", "=", project.company_id.id)]
        ).ids
        self.assertEqual(after_ids, before_ids)
        self.assertEqual(len(project.inscription_ids), inscription_count)

    def test_cancelled_form_reuses_records_for_another_cooperator(self):
        inscription = self._demo_inscription()
        if not inscription:
            self.skipTest("No inscription is available")
        other = self.env["res.partner"].search(
            [("id", "!=", inscription.partner_id.id), ("vat", "!=", False)],
            limit=1,
        )
        if not other:
            self.skipTest("No second partner is available")
        supply_point = inscription.supply_point_id
        project = inscription.selfconsumption_project_id
        code = inscription.code
        supply_point_model = self.env[
            "energy_selfconsumption.supply_point"
        ].with_context(active_test=False)
        before_ids = supply_point_model.search(
            [("code", "=", code), ("company_id", "=", project.company_id.id)]
        ).ids

        error, message = self._submit_form(inscription, other)

        self.assertFalse(error, message)
        self.assertEqual(inscription.state, "inactive")
        self.assertEqual(inscription.partner_id, other)
        self.assertEqual(inscription.supply_point_id, supply_point)
        self.assertEqual(supply_point.partner_id, other)
        self.assertEqual(supply_point.owner_id, other)
        self.assertTrue(self._has_cancelled_reuse_justification(supply_point))
        after_ids = supply_point_model.search(
            [("code", "=", code), ("company_id", "=", project.company_id.id)]
        ).ids
        self.assertEqual(after_ids, before_ids)

    def test_non_cancelled_form_is_rejected_and_creates_nothing(self):
        inscription = self._demo_inscription()
        if not inscription:
            self.skipTest("No inscription is available")
        project = inscription.selfconsumption_project_id
        partner = inscription.partner_id
        expected = (
            "Partner with VAT {vat} is already registered in project {code}"
        ).format(vat=partner.vat, code=project.code)

        for state in ("inactive", "active", "change"):
            inscription_count = len(project.inscription_ids)
            error, message = self._submit_form(inscription, partner, state=state)
            self.assertTrue(error)
            self.assertEqual(str(message), expected)
            self.assertEqual(inscription.state, state)
            self.assertEqual(len(project.inscription_ids), inscription_count)

    def test_cancelled_form_changes_the_owner_through_the_wizard(self):
        inscription = self._demo_inscription()
        if not inscription:
            self.skipTest("No inscription is available")
        other = self.env["res.partner"].search(
            [("id", "!=", inscription.partner_id.id), ("vat", "!=", False)],
            limit=1,
        )
        if not other:
            self.skipTest("No second partner is available")
        supply_point = inscription.supply_point_id
        partner = inscription.partner_id
        supply_point.write({"owner_id": other.id})
        project = inscription.selfconsumption_project_id
        inscription_count = len(project.inscription_ids)

        error, message = self._submit_form(inscription, partner)

        self.assertFalse(error, message)
        self.assertEqual(inscription.state, "inactive")
        self.assertEqual(inscription.partner_id, partner)
        self.assertEqual(supply_point.partner_id, partner)
        self.assertEqual(supply_point.owner_id, partner)
        self.assertEqual(len(project.inscription_ids), inscription_count)
        self.assertTrue(self._has_cancelled_reuse_justification(supply_point))

    def _note_posted_by_administrator(self, record, previous_ids):
        admin = self.env.ref("base.user_admin").partner_id
        return any(
            message.id not in previous_ids and message.author_id == admin
            for message in record.message_ids
        )

    def _has_cancelled_reuse_justification(self, supply_point):
        reason = "pre-existing one in the cancelled state"
        return any(
            reason in (message.body or "") for message in supply_point.message_ids
        )
