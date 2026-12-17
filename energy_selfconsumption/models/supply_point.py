from markupsafe import Markup
from stdnum.es import cups, referenciacatastral
from stdnum.eu import vat
from stdnum.exceptions import *

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.energy_communities.config import (
    STATE_ACTIVE,
    STATE_CANCELLED,
    STATE_INACTIVE,
)

from ..config import ACCESS_TARIFF_VALUES, TARIFF_2_0TD, TARIFF_3_0TD
from ..utils.validation_utils import (
    validate_cadastral_reference,
    validate_cups_code,
)

# Constants for tariff validation
TARIFF_2_0TD_MAX_POWER = 15  # kW
TARIFF_3_0TD_MIN_POWER = 15  # kW

# Used in self-consumption values
USED_IN_SELFCONSUMPTION_VALUES = [
    ("yes", _("Yes")),
    ("no", _("No")),
]


class SupplyPoint(models.Model):
    """
    Energy Supply Point Model

    This model represents energy supply points (CUPS) associated with
    self-consumption projects, including:
    - Supply point identification and validation
    - Owner and cooperator management
    - Address and location information
    - Tariff and power configuration
    - Self-consumption usage tracking
    """

    _name = "energy_selfconsumption.supply_point"
    _description = "Energy Supply Point"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    _sql_constraints = [
        (
            "unique_code_company_id",
            "unique(code, company_id)",
            _("A supply point with this code already exists."),
        )
    ]

    # Basic identification fields
    name = fields.Char(
        compute="_compute_supply_point_name",
        store=True,
        help="Computed name based on partner and address",
    )
    code = fields.Char(
        string="CUPS",
        tracking=True,
        help="Universal Supply Point Code (CUPS) - unique identifier for the supply point",
    )

    # Partner relationships
    owner_id = fields.Many2one(
        "res.partner",
        string="Owner",
        required=True,
        tracking=True,
        help="Partner with the legal obligation of the supply point",
    )
    last_owner_id_change = fields.Datetime(
        string="Last owner change",
        copy=False,
        help="Date and time of the latest owner change on this supply point.",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Cooperator",
        required=True,
        tracking=True,
        help="Cooperator subscribed to the self-consumption project",
    )
    partner_differs_from_owner = fields.Boolean(
        string="Cooperator different from owner",
        compute="_compute_partner_differs_from_owner",
        search="_search_partner_differs_from_owner",
        help="True when the cooperator and the owner are different partners",
    )

    # Company and external relationships
    company_id = fields.Many2one(
        "res.company",
        default=lambda self: self.env.company,
        readonly=True,
        tracking=True,
        help="Company that owns this supply point record",
    )
    reseller_id = fields.Many2one(
        "energy_project.reseller",
        string="Reseller",
        domain=[("state", "!=", "Baja")],
        tracking=True,
        help="Energy reseller associated with this supply point",
    )
    supplier_id = fields.Many2one(
        "energy_project.supplier",
        string="Supplier",
        tracking=True,
        help="Energy supplier for this supply point",
    )

    # Address fields
    street = fields.Char(required=True, tracking=True, help="Primary address line")
    street2 = fields.Char(tracking=True, help="Secondary address line")
    zip = fields.Char(
        change_default=True, required=True, tracking=True, help="Postal code"
    )
    city = fields.Char(required=True, tracking=True, help="City name")
    state_id = fields.Many2one(
        "res.country.state",
        string="State",
        ondelete="restrict",
        domain="[('country_id', '=?', country_id)]",
        required=True,
        tracking=True,
        help="State or province",
    )
    country_id = fields.Many2one(
        "res.country",
        string="Country",
        ondelete="restrict",
        required=True,
        tracking=True,
        help="Country where the supply point is located",
    )

    # Technical and administrative fields
    cadastral_reference = fields.Char(
        string="Cadastral reference",
        tracking=True,
        help="Official cadastral reference for the property",
    )
    contracted_power = fields.Float(
        string="Maximum contracted power",
        digits=(10, 6),
        tracking=True,
        help="Maximum contracted power in kW",
    )
    tariff = fields.Selection(
        ACCESS_TARIFF_VALUES,
        string="Access tariff",
        tracking=True,
        help="Electricity access tariff applied to this supply point",
    )
    used_in_selfconsumption = fields.Selection(
        USED_IN_SELFCONSUMPTION_VALUES,
        string="Used in selfconsumption",
        tracking=True,
        help="Indicates if this supply point is used in self-consumption",
    )

    # Relationships and status
    supply_point_assignation_ids = fields.One2many(
        "energy_selfconsumption.supply_point_assignation",
        "supply_point_id",
        readonly=True,
        help="Distribution table assignments for this supply point",
    )
    inscription_ids = fields.One2many(
        "energy_selfconsumption.inscription_selfconsumption",
        "supply_point_id",
        string="Inscriptions",
        readonly=True,
        help="Inscriptions linked to this CUPS",
    )
    active = fields.Boolean(
        default=True,
        tracking=True,
        help="If unchecked, this supply point will be hidden from most views",
    )

    # Computed fields and onchange methods
    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        """Set owner to partner by default when partner changes"""
        self.owner_id = self.partner_id

    @api.depends("partner_id", "owner_id")
    def _compute_partner_differs_from_owner(self):
        """True when the cooperator is not the supply point owner."""
        for record in self:
            record.partner_differs_from_owner = bool(
                record.partner_id and record.partner_id != record.owner_id
            )

    def _search_partner_differs_from_owner(self, operator, value):
        """Search supply points whose cooperator and owner differ."""
        if operator not in ("=", "!="):
            return []
        wants_difference = (operator == "=" and bool(value)) or (
            operator == "!=" and not bool(value)
        )
        self.env.cr.execute(
            """
            SELECT id
              FROM energy_selfconsumption_supply_point
             WHERE partner_id IS DISTINCT FROM owner_id
            """
        )
        differing_ids = [row[0] for row in self.env.cr.fetchall()]
        if wants_difference:
            return [("id", "in", differing_ids)]
        return [("id", "not in", differing_ids)]

    @api.depends("partner_id", "street")
    def _compute_supply_point_name(self):
        """Compute supply point name based on address"""
        for record in self:
            if record.partner_id and record.street:
                record.name = f"{record.street}"
            else:
                record.name = _("New Supply Point")

    # Validation methods
    @api.constrains("code")
    def _check_valid_code(self):
        """
        Validate CUPS code format using centralized validation

        Raises:
            ValidationError: If CUPS format is invalid
        """
        for record in self:
            if record.code:
                try:
                    # Use centralized validation utility
                    validate_cups_code(record.code, "CUPS", len(record.code))
                except ValidationError:
                    # Re-raise with supply point specific context
                    raise ValidationError(
                        _("Invalid CUPS code for supply point: {code}").format(
                            code=record.code
                        )
                    )

    @api.constrains("cadastral_reference")
    def _check_valid_cadastral_reference(self):
        """
        Validate Spanish cadastral reference format

        Raises:
            ValidationError: If cadastral reference is invalid
        """
        for record in self:
            if record.cadastral_reference:
                try:
                    validate_cadastral_reference(record.cadastral_reference)
                except ValidationError as e:
                    # Re-raise with supply point specific context
                    raise ValidationError(
                        _(
                            "Invalid cadastral reference for supply point: {error}"
                        ).format(error=str(e))
                    )

    @api.constrains("owner_id")
    def _check_valid_vat(self):
        """
        Validate owner VAT number format

        Raises:
            ValidationError: If VAT format is invalid
        """
        for record in self:
            if not record.owner_id.vat:
                continue

            original_vat = record.owner_id.vat

            # Ensure VAT starts with country code
            if not original_vat.startswith("ES"):
                original_vat = "ES" + original_vat

            try:
                vat.validate(original_vat)
            except Exception as e:
                raise ValidationError(
                    _("Invalid VAT for supply point owner: {error}").format(
                        error=str(e)
                    )
                )

    @api.constrains("tariff", "contracted_power")
    def _check_contracted_power(self):
        """
        Validate contracted power based on tariff type

        Raises:
            ValidationError: If power doesn't match tariff requirements
        """
        for record in self:
            if not record.tariff or not record.contracted_power:
                continue

            if record.tariff == TARIFF_2_0TD:
                if not (0 <= record.contracted_power <= TARIFF_2_0TD_MAX_POWER):
                    raise ValidationError(
                        _(
                            "For the {tariff} rate, the maximum contracted power must be between 0 and {max_power} kW."
                        ).format(tariff=TARIFF_2_0TD, max_power=TARIFF_2_0TD_MAX_POWER)
                    )
            elif record.tariff == TARIFF_3_0TD:
                if record.contracted_power <= TARIFF_3_0TD_MIN_POWER:
                    raise ValidationError(
                        _(
                            "For the {tariff} rate, the maximum contracted power must be greater than {min_power} kW."
                        ).format(tariff=TARIFF_3_0TD, min_power=TARIFF_3_0TD_MIN_POWER)
                    )

    # Business logic methods
    def get_display_address(self):
        """
        Get formatted display address for the supply point

        Returns:
            str: Formatted address string
        """
        self.ensure_one()
        address_parts = [self.street]

        if self.street2:
            address_parts.append(self.street2)

        address_parts.extend(
            [
                self.zip,
                self.city,
                self.state_id.name if self.state_id else "",
                self.country_id.name if self.country_id else "",
            ]
        )

        return ", ".join(filter(None, address_parts))

    def is_available_for_assignment(self):
        """
        Check if supply point is available for distribution table assignment

        Returns:
            bool: True if available, False otherwise
        """
        self.ensure_one()

        # Check if already assigned to an active distribution table
        active_assignments = self.supply_point_assignation_ids.filtered(
            lambda a: a.distribution_table_id.state == STATE_ACTIVE
        )

        return not active_assignments

    def get_current_assignment(self):
        """
        Get current active distribution table assignment

        Returns:
            supply_point_assignation: Current assignment or False
        """
        self.ensure_one()

        return self.supply_point_assignation_ids.filtered(
            lambda a: a.distribution_table_id.state == STATE_ACTIVE
        )

    def toggle_active(self):
        """Toggle active state of the supply point"""
        for record in self:
            record.active = not record.active

    _CREATION_FIELDS = (
        "code",
        "partner_id",
        "owner_id",
        "street",
        "street2",
        "zip",
        "city",
        "state_id",
        "country_id",
        "cadastral_reference",
        "contracted_power",
        "tariff",
        "used_in_selfconsumption",
        "reseller_id",
        "supplier_id",
        "company_id",
        "active",
    )

    @api.model_create_multi
    def create(self, vals_list):
        """Create the supply point and log every received value.

        Field tracking stays off for this write. Later changes are tracked
        on their own, without a second list at creation time.
        """
        records = super(
            SupplyPoint,
            self.with_context(mail_notrack=True, mail_create_nolog=True),
        ).create(vals_list)
        records._post_creation_values()
        return records

    def _post_creation_values(self):
        author = self.env.user.partner_id
        for supply_point in self:
            supply_point.sudo().message_post(
                body=supply_point._creation_values_message(),
                author_id=author.id,
                subtype_xmlid="mail.mt_note",
            )

    def _creation_values_message(self):
        self.ensure_one()
        lines = [
            Markup("<li>%s: %s</li>")
            % (self._fields[field_name].string, self._display_field_value(field_name))
            for field_name in self._CREATION_FIELDS
        ]
        return Markup("<p>%s</p><ul>%s</ul>") % (
            _("Values received when the supply point was created:"),
            Markup("").join(lines),
        )

    _INSCRIPTION_ARRIVAL_FIELDS = (
        "partner_id",
        "owner_id",
        "street",
        "city",
        "zip",
        "state_id",
        "country_id",
        "cadastral_reference",
        "contracted_power",
        "tariff",
        "used_in_selfconsumption",
    )

    def post_inscription_arrival(self, inscription, previous_partner, previous_owner):
        """Log that a new registration updated this supply point."""
        author = self.env.user.partner_id
        for supply_point in self:
            supply_point.sudo().message_post(
                body=supply_point._inscription_arrival_message(
                    inscription, previous_partner, previous_owner
                ),
                author_id=author.id,
                subtype_xmlid="mail.mt_note",
            )
            supply_point.post_partner_changes_on_inscriptions(
                previous_partner, previous_owner
            )

    def post_partner_changes_on_inscriptions(self, previous_partner, previous_owner):
        """Copy a cooperator or owner change onto the supply point inscriptions."""
        author = self.env.user.partner_id
        for supply_point in self:
            inscriptions = supply_point.inscription_ids.filtered(
                lambda inscription: inscription.state != STATE_CANCELLED
            )
            if previous_partner and previous_partner != supply_point.partner_id:
                supply_point._post_on_inscriptions(
                    inscriptions,
                    supply_point._partner_change_sentence(
                        "COOPERATOR CHANGE: User %(user)s has changed the existing "
                        "cooperator %(old)s for this new one %(new)s",
                        previous_partner,
                        supply_point.partner_id,
                    ),
                    author,
                )
            if previous_owner and previous_owner != supply_point.owner_id:
                supply_point._post_on_inscriptions(
                    inscriptions,
                    supply_point._partner_change_sentence(
                        "OWNER CHANGE: User %(user)s has changed the existing owner "
                        "%(old)s for this new one %(new)s",
                        previous_owner,
                        supply_point.owner_id,
                    ),
                    author,
                )

    def _post_on_inscriptions(self, inscriptions, sentence, author):
        body = Markup("<p>%s</p>") % sentence
        for inscription in inscriptions:
            inscription.sudo().message_post(
                body=body,
                author_id=author.id,
                subtype_xmlid="mail.mt_note",
            )

    def _inscription_arrival_message(
        self, inscription, previous_partner, previous_owner
    ):
        """HTML note with the values received and any cooperator or owner change."""
        self.ensure_one()
        title = "[{}] {}".format(inscription.id, inscription.display_name)
        parts = [
            Markup("<p>%s</p>")
            % (
                Markup(
                    _(
                        "On %(date)s, this new inscription %(inscription)s arrived "
                        "and generated these changes on this supply point:"
                    )
                )
                % {
                    "date": fields.Date.to_string(fields.Date.context_today(self)),
                    "inscription": inscription._get_html_link(title=title),
                }
            ),
            Markup("<ul>%s</ul>") % self._inscription_arrival_lines(),
        ]
        if previous_partner and previous_partner != self.partner_id:
            parts.append(
                Markup("<p>%s</p>")
                % self._partner_change_sentence(
                    "COOPERATOR CHANGE: User %(user)s has changed the existing "
                    "cooperator %(old)s for this new one %(new)s",
                    previous_partner,
                    self.partner_id,
                )
            )
        if previous_owner and previous_owner != self.owner_id:
            parts.append(
                Markup("<p>%s</p>")
                % self._partner_change_sentence(
                    "OWNER CHANGE: User %(user)s has changed the existing owner "
                    "%(old)s for this new one %(new)s",
                    previous_owner,
                    self.owner_id,
                )
            )
        return Markup("").join(parts)

    def _inscription_arrival_lines(self):
        lines = [
            Markup("<li>%s: %s</li>")
            % (self._fields[field_name].string, self._display_field_value(field_name))
            for field_name in self._INSCRIPTION_ARRIVAL_FIELDS
        ]
        return Markup("").join(lines)

    def _display_field_value(self, field_name):
        field = self._fields[field_name]
        value = self[field_name]
        if field.type == "many2one":
            return value.display_name or "-"
        if field.type == "selection":
            selection = dict(field._description_selection(self.env))
            return selection.get(value) or "-"
        if value is False or value is None or value == "":
            return "-"
        return value

    def _partner_change_sentence(self, message, previous_partner, new_partner):
        return Markup(_(message)) % {
            "user": self.env.user.name,
            "old": self._partner_chatter_link(previous_partner),
            "new": self._partner_chatter_link(new_partner),
        }

    def _partner_chatter_link(self, partner):
        title = "[{}] {}".format(partner.id, partner.display_name)
        return partner._get_html_link(title=title)

    def action_open_modify_wizard(self):
        """Open the wizard that changes the cooperator or the owner."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Modify Supply Point"),
            "res_model": "energy_selfconsumption.supply_point.modify.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_supply_point_id": self.id,
                "default_partner_id": self.partner_id.id,
                "default_owner_id": self.owner_id.id,
                "default_original_partner_id": self.partner_id.id,
                "default_original_owner_id": self.owner_id.id,
            },
        }
