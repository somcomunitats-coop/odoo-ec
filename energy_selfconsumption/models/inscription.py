from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..config import (
    INSCRIPTION_STATE_ACTIVE,
    INSCRIPTION_STATE_CANCELLED,
    INSCRIPTION_STATE_CHANGE,
    INSCRIPTION_STATE_DEFAULT_VALUE,
    INSCRIPTION_STATE_INACTIVE,
    INSCRIPTION_STATE_VALUES,
)


class Inscription(models.Model):
    """
    Self-consumption Project Inscription Model

    This model manages inscriptions for self-consumption energy projects,
    including:
    - Partner registration and participation management
    - Supply point association and validation
    - Participation quantity tracking (requested, assigned, actual)
    - State management for inscription lifecycle
    - Integration with energy project base functionality
    - Mandate and acceptance tracking
    """

    _name = "energy_selfconsumption.inscription_selfconsumption"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _inherits = {
        "energy_project.inscription": "inscription_id",
    }
    _description = "Inscriptions for a self-consumption"

    # Core relationship fields
    inscription_id = fields.Many2one(
        "energy_project.inscription",
        required=True,
        ondelete="cascade",
        help="Base inscription record from energy project module",
    )
    selfconsumption_project_id = fields.Many2one(
        "energy_selfconsumption.selfconsumption",
        required=True,
        ondelete="restrict",
        string="Self-consumption Energy Project",
        check_company=True,
        tracking=True,
        help="Self-consumption project this inscription belongs to",
    )
    supply_point_id = fields.Many2one(
        "energy_selfconsumption.supply_point",
        required=True,
        tracking=True,
        help="Supply point associated with this inscription",
    )

    # Participation management
    participation_id = fields.Many2one(
        comodel_name="energy_selfconsumptions.participation",
        string="Participation",
        tracking=True,
        help="Participation option selected for this inscription",
    )
    participation_quantity = fields.Float(
        string="Requested participation",
        related="participation_id.quantity",
        help="Originally requested participation quantity",
    )
    participation_assigned_quantity = fields.Float(
        string="Agreed participation",
        default=lambda self: self.participation_id.quantity
        if self.participation_id
        else 0.0,
        tracking=True,
        help="Participation quantity agreed upon during registration",
    )
    participation_real_quantity = fields.Float(
        string="Actual participation",
        default=lambda self: self.participation_id.quantity
        if self.participation_id
        else 0.0,
        tracking=True,
        help="Current actual participation quantity in the project",
    )

    # Energy consumption tracking
    annual_electricity_use = fields.Float(
        string="Annual electricity use",
        help="Estimated annual electricity consumption in kWh",
    )

    # State and status management
    state = fields.Selection(
        string="Status",
        selection=INSCRIPTION_STATE_VALUES,
        default=INSCRIPTION_STATE_DEFAULT_VALUE,
        tracking=True,
        help="Current status of the inscription",
    )
    accept = fields.Boolean(string="I accept bank wire transfer", tracking=True)
    member = fields.Boolean(string="Member/Non-Member", tracking=True)

    # Related information fields (for easy access and display)
    owner_id = fields.Many2one(
        related="supply_point_id.owner_id",
        string="Owner",
        help="Owner of the supply point",
    )
    code = fields.Char(
        string="CUPS",
        related="supply_point_id.code",
        help="CUPS code of the associated supply point",
    )
    used_in_selfconsumption = fields.Selection(
        string="Used in selfconsumption",
        related="supply_point_id.used_in_selfconsumption",
        readonly=False,
        help="Indicates if the supply point is used in self-consumption",
    )
    vulnerability_situation = fields.Selection(
        string="Vulnerability situation",
        related="supply_point_id.owner_id.vulnerability_situation",
        readonly=False,
        help="Vulnerability situation of the supply point owner",
    )
    distribution_table_ids = fields.Many2many(
        "energy_selfconsumption.distribution_table",
        compute="_compute_distribution_table_ids",
        string="Distribution Tables",
        help="Distribution tables of this project that include the supply point",
    )

    @api.depends("supply_point_id", "selfconsumption_project_id")
    def _compute_distribution_table_ids(self):
        """Distribution tables of this project that assign this supply point."""
        assignation_model = self.env["energy_selfconsumption.supply_point_assignation"]
        empty_tables = self.env["energy_selfconsumption.distribution_table"]
        for record in self:
            if not record.supply_point_id or not record.selfconsumption_project_id:
                record.distribution_table_ids = empty_tables
                continue
            assignations = assignation_model.search(
                [
                    ("supply_point_id", "=", record.supply_point_id.id),
                    (
                        "selfconsumption_project_id",
                        "=",
                        record.selfconsumption_project_id.id,
                    ),
                ]
            )
            record.distribution_table_ids = assignations.distribution_table_id

    # Onchange methods
    @api.onchange("participation_assigned_quantity")
    def _onchange_participation_assigned_quantity(self):
        """
        Handle changes in assigned participation quantity

        When the assigned quantity differs from the original quantity
        and the inscription is active, mark it as requiring change.
        """
        if (
            self.participation_assigned_quantity != self.participation_quantity
            and self.state == INSCRIPTION_STATE_ACTIVE
        ):
            self.state = INSCRIPTION_STATE_CHANGE

    # Validation constraints
    @api.constrains("selfconsumption_project_id", "supply_point_id")
    def _check_unique_inscription_per_cups(self):
        """Allow one inscription per project and CUPS, whichever the cooperator.

        One cooperator may register several CUPS. The same CUPS cannot have a
        second inscription in the project, including an inactive or cancelled
        row. A cancelled row is updated instead of inserting another one.
        """
        for record in self:
            if not record.selfconsumption_project_id or not record.supply_point_id:
                continue
            cups = "".join((record.supply_point_id.code or "").split()).upper()
            if not cups:
                continue
            candidates = self.sudo().search(
                [
                    ("id", "!=", record.id),
                    (
                        "selfconsumption_project_id",
                        "=",
                        record.selfconsumption_project_id.id,
                    ),
                    ("supply_point_id.code", "ilike", cups),
                ]
            )
            existing_inscription = candidates.filtered(
                lambda inscription: "".join(
                    (inscription.supply_point_id.code or "").split()
                ).upper()
                == cups
            )[:1]
            if existing_inscription:
                raise ValidationError(
                    _(
                        "CUPS '{cups}' already has an inscription in project '{project}'"
                    ).format(
                        cups=record.supply_point_id.code or record.supply_point_id.name,
                        project=record.selfconsumption_project_id.display_name,
                    )
                )

    @api.constrains("selfconsumption_project_id", "supply_point_id", "state")
    def _check_unique_active_inscription_per_cups(self):
        """Allow only one active inscription per project and CUPS."""
        for record in self:
            if record.state != INSCRIPTION_STATE_ACTIVE:
                continue
            if not record.selfconsumption_project_id or not record.supply_point_id:
                continue
            duplicate = self.search(
                [
                    ("id", "!=", record.id),
                    (
                        "selfconsumption_project_id",
                        "=",
                        record.selfconsumption_project_id.id,
                    ),
                    ("supply_point_id", "=", record.supply_point_id.id),
                    ("state", "=", INSCRIPTION_STATE_ACTIVE),
                ],
                limit=1,
            )
            if duplicate:
                raise ValidationError(
                    _(
                        "There is already an active inscription for CUPS '{cups}' in this project"
                    ).format(
                        cups=record.supply_point_id.code or record.supply_point_id.name,
                    )
                )

    @api.constrains("participation_assigned_quantity", "participation_real_quantity")
    def _check_participation_quantities(self):
        """
        Validate participation quantities are positive

        Raises:
            ValidationError: If quantities are negative
        """
        for record in self:
            if record.participation_assigned_quantity < 0:
                raise ValidationError(
                    _(
                        "Assigned participation quantity cannot be negative: {quantity}"
                    ).format(quantity=record.participation_assigned_quantity)
                )
            if record.participation_real_quantity < 0:
                raise ValidationError(
                    _(
                        "Real participation quantity cannot be negative: {quantity}"
                    ).format(quantity=record.participation_real_quantity)
                )

    @api.constrains("annual_electricity_use")
    def _check_annual_electricity_use(self):
        """
        Validate annual electricity use is reasonable

        Raises:
            ValidationError: If value is negative
        """
        for record in self:
            if record.annual_electricity_use and record.annual_electricity_use < 0:
                raise ValidationError(
                    _("Annual electricity use cannot be negative: {value} kWh").format(
                        value=record.annual_electricity_use
                    )
                )

    # Action methods
    def create_participant_table(self):
        """
        Open wizard to create distribution table for participants

        Returns:
            dict: Action dictionary for opening the wizard
        """
        ctx = self.env.context.copy()
        action = self.env.ref(
            "energy_selfconsumption.create_distribution_table_wizard_action"
        ).read()[0]
        action["context"] = ctx
        return action

    def change_state_inscription(self):
        """Open the agreed-contribution wizard for these inscriptions.

        The form button calls this on the open inscription. The list action
        calls it on the selected inscriptions. The returned context keeps
        only those records, so a form opened from a list does not carry the
        rest of the page into the wizard.
        """
        action = self.env.ref(
            "energy_selfconsumption.change_state_inscription_wizard_action"
        ).read()[0]
        context = dict(self.env.context)
        context.update(
            {
                "active_id": self.ids[0] if self.ids else False,
                "active_ids": self.ids,
                "active_model": self._name,
            }
        )
        action["context"] = context
        return action

    def action_open_form(self):
        """Open this inscription in its form view."""
        self.ensure_one()
        return self._open_record_action(self)

    def action_open_supply_point(self):
        """Open the supply point linked to this inscription."""
        self.ensure_one()
        return self._open_record_action(self.supply_point_id)

    def action_open_cooperator(self):
        """Open the cooperator linked to this inscription."""
        self.ensure_one()
        return self._open_record_action(self.partner_id)

    def action_open_owner(self):
        """Open the supply point owner linked to this inscription."""
        self.ensure_one()
        return self._open_record_action(self.owner_id)

    def _open_record_action(self, record):
        return {
            "type": "ir.actions.act_window",
            "res_model": record._name,
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }

    def post_received_values(self):
        """Log on the chatter the values received from the form or the CSV."""
        author = self.env.user.partner_id
        for inscription in self:
            inscription.sudo().message_post(
                body=inscription._received_values_message(),
                author_id=author.id,
                subtype_xmlid="mail.mt_note",
            )

    def _partner_chatter_link(self, partner):
        if not partner:
            return "-"
        title = "[{}] {}".format(partner.id, partner.display_name)
        return partner._get_html_link(title=title)

    def _received_values_message(self):
        """HTML note with the values stored when the inscription was created."""
        self.ensure_one()
        return Markup("<p>%s</p><ul>%s</ul>") % (
            _("Values received when the inscription was created:"),
            Markup("").join(self._received_value_lines()),
        )

    def post_reused_values(self):
        """Log the values applied when a cancelled inscription is reused."""
        author = self.env.user.partner_id
        for inscription in self:
            inscription.sudo().message_post(
                body=inscription._reused_values_message(),
                author_id=author.id,
                subtype_xmlid="mail.mt_note",
            )

    def _reused_values_message(self):
        """HTML note with the values stored while reusing a cancelled inscription."""
        self.ensure_one()
        return Markup("<p>%s</p><ul>%s</ul>") % (
            _(
                "This inscription was set back to inactive from a new "
                "registration, with the following values:"
            ),
            Markup("").join(self._received_value_lines()),
        )

    def _received_value_lines(self):
        supply_point = self.supply_point_id
        lines = [
            self._message_line(
                _("Project: %s"), self.selfconsumption_project_id._get_html_link()
            ),
            self._message_line(
                _("Cooperator: %s"), self._partner_chatter_link(self.partner_id)
            ),
            self._message_line(
                _("Owner: %s"), self._partner_chatter_link(self.owner_id)
            ),
            self._message_line(
                _("Supply point: %s"),
                supply_point._get_html_link(
                    title=supply_point.code or supply_point.display_name
                ),
            ),
            self._message_line(_("Effective date: %s"), self.effective_date or ""),
            self._message_line(
                _("Requested participation: %s"), self.participation_quantity or 0.0
            ),
            self._message_line(
                _("Agreed participation: %s"),
                self.participation_assigned_quantity or 0.0,
            ),
            self._message_line(
                _("Actual participation: %s"), self.participation_real_quantity or 0.0
            ),
            self._message_line(
                _("Annual electricity use: %s kWh"), self.annual_electricity_use or 0.0
            ),
            self._message_line(
                _("Used in selfconsumption: %s"),
                self.used_in_selfconsumption or "-",
            ),
            self._message_line(
                _("Vulnerability situation: %s"),
                self.vulnerability_situation or "-",
            ),
            self._message_line(_("Status: %s"), self.state or "-"),
        ]
        if self.acc_number:
            lines.append(self._message_line(_("IBAN: %s"), self.acc_number))
        return lines

    def _message_line(self, label, value):
        return Markup("<li>%s</li>") % (Markup(label) % value)

    # Delegated fields live on the parent inscription. The complementary
    # values live on this record, the supply point, or its owner, so the
    # standard tracker does not leave them on this chatter.
    _CHATTER_TRACKED_FIELDS = (
        "partner_id",
        "project_id",
        "effective_date",
        "mandate_id",
        "annual_electricity_use",
        "used_in_selfconsumption",
        "vulnerability_situation",
    )

    def write(self, vals):
        """Post a note on this inscription for the tracked field changes."""
        tracked = [name for name in self._CHATTER_TRACKED_FIELDS if name in vals]
        before = {
            record.id: {name: record[name] for name in tracked} for record in self
        }
        result = super().write(vals)
        for record in self:
            record._post_delegated_changes(before.get(record.id, {}))
        return result

    def _post_delegated_changes(self, previous_values):
        lines = []
        for field_name, previous in previous_values.items():
            current = self[field_name]
            if previous == current:
                continue
            lines.append(
                self._message_line(
                    _("%(field)s: %(old)s → %(new)s"),
                    {
                        "field": self._fields[field_name].string,
                        "old": self._tracked_display(field_name, previous),
                        "new": self._tracked_display(field_name, current),
                    },
                )
            )
        if not lines:
            return
        self.message_post(
            body=Markup("<p>%s</p><ul>%s</ul>")
            % (_("Changed values:"), Markup("").join(lines)),
            subtype_xmlid="mail.mt_note",
        )

    def _tracked_display(self, field_name, value):
        field = self._fields[field_name]
        if field.type == "many2one":
            return value.display_name if value else "-"
        if field.type == "selection":
            if not value:
                return "-"
            labels = dict(field._description_selection(self.env))
            return labels.get(value, value)
        if field.type == "float":
            return 0.0 if value in (False, None) else value
        if value is False or value is None or value == "":
            return "-"
        return value

    def action_change_iban(self):
        """Open the IBAN wizard with only this inscription."""
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "energy_selfconsumption.button_action_set_iban_inscriptions"
        )
        project = self.selfconsumption_project_id
        action["context"] = {
            "active_id": project.id,
            "active_ids": [project.id],
            "active_model": "energy_selfconsumption.selfconsumption",
            "iban_inscription_ids": self.ids,
        }
        return action

    def action_change_supply_point_partners(self):
        """Open the wizard that changes the supply point cooperator or owner."""
        self.ensure_one()
        return self.supply_point_id.action_open_modify_wizard()

    # CRUD methods
    def unlink(self):
        """
        Delete inscription records and their base inscription

        Returns:
            bool: True if successful
        """
        for inscription in self:
            inscription.inscription_id.unlink()
        return super().unlink()

    # Business logic methods
    def activate_inscription(self):
        """
        Activate the inscription and update participation quantities

        Sets the inscription to active state and ensures participation
        quantities are properly synchronized.
        """
        self.ensure_one()
        self.write(
            {
                "state": INSCRIPTION_STATE_ACTIVE,
                "participation_real_quantity": self.participation_assigned_quantity,
            }
        )

    def deactivate_inscription(self):
        """
        Deactivate the inscription

        Sets the inscription to inactive state.
        """
        self.ensure_one()
        self.write({"state": INSCRIPTION_STATE_INACTIVE})

    def cancel_inscription(self):
        """
        Cancel the inscription

        Sets the inscription to cancelled state.
        """
        self.ensure_one()
        self.write({"state": INSCRIPTION_STATE_CANCELLED})

    def mark_for_change(self):
        """
        Mark inscription as requiring changes

        Used when participation quantities or other details need to be updated.
        """
        self.ensure_one()
        self.write({"state": INSCRIPTION_STATE_CHANGE})

    def is_active(self):
        """
        Check if inscription is in active state

        Returns:
            bool: True if active, False otherwise
        """
        self.ensure_one()
        return self.state == INSCRIPTION_STATE_ACTIVE

    def is_editable(self):
        """
        Check if inscription can be edited

        Returns:
            bool: True if editable, False otherwise
        """
        self.ensure_one()
        return self.state in (INSCRIPTION_STATE_INACTIVE, INSCRIPTION_STATE_CHANGE)

    def get_participation_percentage(self):
        """
        Calculate participation as percentage of total project power

        Returns:
            float: Participation percentage
        """
        self.ensure_one()
        if (
            not self.selfconsumption_project_id.power
            or not self.participation_real_quantity
        ):
            return 0.0
        return (
            self.participation_real_quantity / self.selfconsumption_project_id.power
        ) * 100

    def get_display_name(self):
        """
        Get formatted display name for the inscription

        Returns:
            str: Formatted name with partner and CUPS
        """
        self.ensure_one()
        partner_name = self.partner_id.name if self.partner_id else _("No Partner")
        cups_code = self.code if self.code else _("No CUPS")
        return f"{partner_name} - {cups_code}"

    def validate_for_distribution_table(self):
        """
        Validate inscription is ready for distribution table assignment

        Returns:
            bool: True if valid, False otherwise

        Raises:
            ValidationError: If validation fails with specific error
        """
        self.ensure_one()

        if not self.is_active():
            raise ValidationError(
                _("Inscription must be active to be included in distribution table")
            )

        if not self.supply_point_id:
            raise ValidationError(_("Inscription must have a valid supply point"))

        if (
            not self.participation_real_quantity
            or self.participation_real_quantity <= 0
        ):
            raise ValidationError(
                _("Inscription must have a positive participation quantity")
            )

        return True

    def get_energy_share_info(self):
        """
        Get energy share information for this inscription

        Returns:
            dict: Dictionary with energy share details
        """
        self.ensure_one()
        total_power = self.selfconsumption_project_id.power or 0.0
        participation = self.participation_real_quantity or 0.0

        return {
            "participation_kw": participation,
            "total_power_kw": total_power,
            "percentage": self.get_participation_percentage(),
            "annual_consumption_kwh": self.annual_electricity_use or 0.0,
        }
