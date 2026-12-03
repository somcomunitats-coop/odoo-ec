from odoo import api, fields, models


class CooperativeMembership(models.Model):
    """Limit the cooperator list to people linked as a supply point cooperator."""

    _inherit = "cooperative.membership"

    has_cooperator_supply_point = fields.Boolean(
        string="Cooperator of a supply point",
        compute="_compute_has_cooperator_supply_point",
        search="_search_has_cooperator_supply_point",
        help="True when this member is the cooperator of at least one supply point",
    )

    @api.depends("partner_id")
    def _compute_has_cooperator_supply_point(self):
        supply_point_model = self.env["energy_selfconsumption.supply_point"]
        for membership in self:
            membership.has_cooperator_supply_point = bool(
                membership.partner_id
                and supply_point_model.search_count(
                    [("partner_id", "=", membership.partner_id.id)]
                )
            )

    def _search_has_cooperator_supply_point(self, operator, value):
        """Memberships whose partner is the cooperator of a visible supply point."""
        partner_ids = (
            self.env["energy_selfconsumption.supply_point"].search([]).partner_id.ids
        )
        wants_link = (operator == "=" and bool(value)) or (
            operator == "!=" and not bool(value)
        )
        if wants_link:
            return [("partner_id", "in", partner_ids)]
        return [("partner_id", "not in", partner_ids)]
