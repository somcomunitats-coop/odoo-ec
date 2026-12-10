import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

logger = logging.getLogger(__name__)


class SetIbanInscriptionsWizard(models.TransientModel):
    """
    Set IBAN Inscriptions Wizard

    This wizard handles the configuration of IBAN and mandate information
    for inscriptions in a self-consumption project, including:
    - IBAN validation and formatting
    - Bank account creation and management
    - Mandate creation and assignment
    - Bulk processing of multiple inscriptions

    Features:
    - Spanish IBAN validation
    - Automatic bank account creation
    - Mandate management
    - Error handling and logging
    - Bulk operations support
    """

    _name = "energy_selfconsumption.set_iban_inscriptions_wizard"
    _description = "Set IBAN for inscriptions"

    # Line items for IBAN configuration
    set_iban_inscriptions_line_wizard_ids = fields.One2many(
        "energy_selfconsumption.set_iban_inscriptions_line_wizard",
        "set_iban_inscriptions_wizard_id",
        string="IBAN Configuration Lines",
        help="Lines for configuring IBAN and mandate information",
    )

    # Default value methods
    def get_default_inscriptions(self, default_fields):
        """
        Get default inscriptions from project context

        Args:
            default_fields: Dictionary of default field values

        Returns:
            dict: Updated default fields with inscription lines

        Raises:
            ValidationError: If no self-consumption project found
        """
        project_id = self.env.context.get("active_id")
        if not project_id:
            raise ValidationError(_("No self-consumption project selected"))

        selfconsumption = self.env["energy_selfconsumption.selfconsumption"].browse(
            project_id
        )
        if not selfconsumption.exists():
            raise ValidationError(_("Self-consumption project not found"))

        # From an inscription form, load only that inscription.
        # From the project, load every inscription of the project.
        inscriptions = selfconsumption.inscription_ids
        selected_ids = self.env.context.get("iban_inscription_ids")
        if selected_ids:
            inscriptions = inscriptions.filtered(
                lambda inscription: inscription.id in selected_ids
            )
            if not inscriptions:
                raise ValidationError(_("No inscriptions found to configure"))

        line_values = []
        for inscription in inscriptions:
            line_data = self._prepare_inscription_line_data(inscription)
            line_values.append((0, 0, line_data))

        default_fields["set_iban_inscriptions_line_wizard_ids"] = line_values
        return default_fields

    def _prepare_inscription_line_data(self, inscription):
        """
        Prepare line data for an inscription

        Args:
            inscription: Inscription record

        Returns:
            dict: Line data for wizard
        """
        mandate = inscription.mandate_id
        bank = mandate.partner_bank_id if mandate else False
        return {
            "inscription_id": inscription.id,
            "partner_id": inscription.partner_id.id,
            "partner_bank_id": bank.id if bank else False,
            "date_mandate": mandate.signature_date if mandate else False,
        }

    @api.model
    def default_get(self, default_fields):
        """
        Set default values for wizard fields

        Args:
            default_fields: List of field names to get defaults for

        Returns:
            dict: Default values
        """
        defaults = super().default_get(default_fields)
        defaults = self.get_default_inscriptions(defaults)
        return defaults

    # Validation methods
    def _validate_wizard_data(self):
        """
        Validate wizard data before processing

        Raises:
            ValidationError: If validation fails
        """
        if not self.set_iban_inscriptions_line_wizard_ids:
            raise ValidationError(_("No inscriptions found to configure"))

    def _process_inscription_line(self, line):
        """Assign the selected bank mandate, or create one when the account is new."""
        try:
            if not line.partner_bank_id:
                logger.warning(
                    "Empty bank account for inscription %s", line.inscription_id.id
                )
                return True, None

            mandate = line._valid_mandate()
            if not mandate:
                if not line.date_mandate:
                    return False, _(
                        "A mandate date is required for bank account {iban}."
                    ).format(iban=line.partner_bank_id.acc_number)
                mandate = line._create_mandate()
            line.inscription_id.write({"mandate_id": mandate.id})
            return True, None
        except Exception as error:
            logger.error(
                "Error processing inscription %s: %s",
                line.inscription_id.id,
                error,
            )
            return False, str(error)

    # Main action method
    def set_iban_inscriptions(self):
        """
        Set IBAN and mandate information for inscriptions

        Main method that processes all inscription lines and configures
        IBAN, bank accounts, and mandates.

        Returns:
            dict: Action to view inscriptions
        """
        self.ensure_one()

        # Validate wizard data
        self._validate_wizard_data()

        # Process each line
        success_count = 0
        error_messages = []

        for line in self.set_iban_inscriptions_line_wizard_ids:
            success, error_msg = self._process_inscription_line(line)

            if success:
                success_count += 1
            else:
                partner_name = line.inscription_id.partner_id.name
                error_messages.append(f"{partner_name}: {error_msg}")

        # Log results
        total_lines = len(self.set_iban_inscriptions_line_wizard_ids)
        logger.info(
            f"IBAN configuration completed: {success_count}/{total_lines} successful"
        )

        if error_messages:
            error_list = "\n".join(f"- {msg}" for msg in error_messages)
            raise ValidationError(
                _("Some IBAN configurations failed:\n{errors}").format(
                    errors=error_list
                )
            )

        # Return to inscriptions view
        project_id = self.env.context.get("active_id")
        if project_id:
            selfconsumption = self.env["energy_selfconsumption.selfconsumption"].browse(
                project_id
            )
            return selfconsumption.get_inscriptions_view()

        return {"type": "ir.actions.act_window_close"}

    # Utility methods
    def get_wizard_summary(self):
        """
        Get summary information about the wizard state

        Returns:
            dict: Summary information
        """
        self.ensure_one()

        total_lines = len(self.set_iban_inscriptions_line_wizard_ids)
        lines_with_iban = len(
            self.set_iban_inscriptions_line_wizard_ids.filtered("partner_bank_id")
        )

        return {
            "total_inscriptions": total_lines,
            "inscriptions_with_iban": lines_with_iban,
            "inscriptions_without_iban": total_lines - lines_with_iban,
        }


class SetIbanInscriptionsLineWizard(models.TransientModel):
    """
    Set IBAN Inscriptions Line Wizard

    Individual line for configuring IBAN and mandate information
    for a specific inscription.
    """

    _name = "energy_selfconsumption.set_iban_inscriptions_line_wizard"
    _description = "IBAN configuration line for inscription"

    # Parent wizard relationship
    set_iban_inscriptions_wizard_id = fields.Many2one(
        "energy_selfconsumption.set_iban_inscriptions_wizard",
        string="IBAN Wizard",
        required=True,
        ondelete="cascade",
        help="Parent wizard for IBAN configuration",
    )

    # Inscription and partner information
    inscription_id = fields.Many2one(
        "energy_selfconsumption.inscription_selfconsumption",
        string="Inscription",
        required=True,
        help="Inscription to configure IBAN for",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Partner",
        required=True,
        help="Partner associated with the inscription",
    )
    company_id = fields.Many2one(
        related="inscription_id.selfconsumption_project_id.company_id",
    )
    valid_partner_bank_ids = fields.Many2many(
        comodel_name="res.partner.bank",
        compute="_compute_valid_partner_bank_ids",
        string="Bank accounts with a valid mandate",
    )

    partner_bank_id = fields.Many2one(
        "res.partner.bank",
        string="IBAN",
        domain="['|', ('id', '=', partner_bank_id), ('id', 'in', valid_partner_bank_ids)]",
        help="International Bank Account Number for the partner",
    )
    has_valid_mandate = fields.Boolean(
        string="Has a valid mandate",
        compute="_compute_has_valid_mandate",
    )
    date_mandate = fields.Date(
        string="Mandate Date", help="Date when the mandate was signed"
    )

    @api.depends("partner_id", "company_id")
    def _compute_valid_partner_bank_ids(self):
        """Banks of this partner that already have a valid mandate in this community."""
        Mandate = self.env["account.banking.mandate"].sudo()
        for line in self:
            if not line.partner_id or not line.company_id:
                line.valid_partner_bank_ids = False
                continue
            mandates = Mandate.search(
                [
                    ("partner_id", "=", line.partner_id.id),
                    ("company_id", "=", line.company_id.id),
                    ("state", "=", "valid"),
                    ("partner_bank_id", "!=", False),
                ]
            )
            line.valid_partner_bank_ids = mandates.partner_bank_id

    @api.depends("partner_bank_id", "partner_id", "inscription_id")
    def _compute_has_valid_mandate(self):
        for line in self:
            line.has_valid_mandate = bool(line._valid_mandate())

    @api.onchange("partner_bank_id")
    def _onchange_partner_bank_id(self):
        """Show the valid mandate start date, or clear it so a new account needs one."""
        for line in self:
            mandate = line._valid_mandate()
            line.date_mandate = mandate.signature_date if mandate else False

    def _project_company(self):
        self.ensure_one()
        project = self.inscription_id.selfconsumption_project_id
        return project.company_id or self.partner_id.company_id

    def _valid_mandate(self):
        """Return the valid mandate of the selected account in this community."""
        self.ensure_one()
        if not self.partner_bank_id or not self.partner_id:
            return self.env["account.banking.mandate"]
        company = self._project_company()
        domain = [
            ("partner_bank_id", "=", self.partner_bank_id.id),
            ("partner_id", "=", self.partner_id.id),
            ("state", "=", "valid"),
        ]
        if company:
            domain.append(("company_id", "=", company.id))
        return (
            self.env["account.banking.mandate"]
            .sudo()
            .search(domain, order="signature_date desc, id desc", limit=1)
        )

    def _create_mandate(self):
        """Create a valid mandate for a bank account that does not have one yet."""
        self.ensure_one()
        company = self._project_company()
        return (
            self.env["account.banking.mandate"]
            .with_company(company)
            .sudo()
            .create(
                {
                    "recurrent_sequence_type": "first",
                    "scheme": "CORE",
                    "format": "sepa",
                    "type": "recurrent",
                    "state": "valid",
                    "signature_date": self.date_mandate,
                    "partner_bank_id": self.partner_bank_id.id,
                    "partner_id": self.partner_id.id,
                    "company_id": company.id,
                }
            )
        )

    def get_line_summary(self):
        """
        Get summary information for this line

        Returns:
            dict: Line summary information
        """
        self.ensure_one()

        return {
            "partner_name": self.partner_id.name,
            "has_iban": bool(self.partner_bank_id),
            "has_mandate_date": bool(self.date_mandate),
            "inscription_state": self.inscription_id.state
            if hasattr(self.inscription_id, "state")
            else None,
        }
