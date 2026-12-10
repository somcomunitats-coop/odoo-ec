from datetime import datetime

from markupsafe import escape
from stdnum.es import iban

from odoo import _, models
from odoo.exceptions import ValidationError

from ..config import (
    ACCESS_TARIFF_VALUES,
    INSCRIPTION_STATE_CANCELLED,
    INSCRIPTION_STATE_INACTIVE,
    TARIFF_2_0TD,
    TARIFF_3_0TD,
    TARIFF_POWER_LIMITS,
    VEHICLE_ACCESS_TARIFFS,
)
from ..utils.validation_utils import validate_cups_code

VOLUNTARY_SHARE_CATEGORY_XMLID = (
    "energy_communities_cooperator.product_category_company_voluntary_share"
)
MISSING_VALUES = (None, False, "")


class CreateInscription(models.AbstractModel):
    """
    Service to create inscriptions for self-consumption projects

    This abstract model provides methods to handle the creation of inscriptions
    for self-consumption energy projects, including:
    - Partner validation and verification
    - Supply point creation and management
    - Bank mandate creation
    - Participation assignment
    """

    _name = "energy_selfconsumption.create_inscription_selfconsumption"
    _description = "Service to create inscriptions for a self-consumption"

    # Constants for tariff determination
    TARIFF_2_0TD_LIMIT = 15  # kW
    TARIFF_3_0TD_LIMIT = 300  # kW
    DEFAULT_TARIFF_LOW = "2.0TD"
    DEFAULT_TARIFF_MEDIUM = "3.0TD"
    DEFAULT_TARIFF_HIGH = "6.1TD"

    def normalize_vat(self, vat):
        """Return the VAT with surrounding spaces removed and letters in uppercase."""
        if vat in MISSING_VALUES:
            return ""
        return str(vat).strip().upper()

    def normalize_tariff_code(self, tariff):
        """Return a known access-tariff code, ignoring spaces and letter case."""
        if tariff in MISSING_VALUES:
            return False
        compact = "".join(str(tariff).split()).upper()
        valid_codes = {code for code, _label in ACCESS_TARIFF_VALUES}
        if compact in valid_codes:
            return compact
        return False

    def _parse_power(self, raw_power):
        """Parse a contracted-power value. Blank input stays blank."""
        if raw_power in MISSING_VALUES:
            return False
        return float(str(raw_power).replace(",", "."))

    def tariff_matches_power(self, tariff, contracted_power):
        """Apply the supply-point power rules. Blank power skips the check.

        Vehicle tariffs and tariffs above 3.0TD have no power rule.
        """
        if not tariff or not contracted_power:
            return True
        if tariff in VEHICLE_ACCESS_TARIFFS:
            return True
        if tariff == TARIFF_2_0TD:
            return 0 <= contracted_power <= TARIFF_POWER_LIMITS[TARIFF_2_0TD]
        if tariff == TARIFF_3_0TD:
            return contracted_power > TARIFF_POWER_LIMITS[TARIFF_2_0TD]
        return True

    def partner_registration_error_message(self):
        """Message shown when the VAT is not a member or an invited person."""
        return _(
            "No person or entity with this VAT number is registered in the energy "
            "community to take part in the community projects (you must be an "
            "effective member or an invited participant to submit the inscription). "
            "If you are already a member or an invited participant, check the VAT "
            "number you entered. Otherwise, contact the community to register "
            "formally as a member or invited person or entity so you can proceed "
            "with your project inscription."
        )

    def prepare_inscription_values(self, values, project):
        """Drop hidden fields and resolve tariff and power from the form setup.

        Returns an error message, or False when the values are ready to create
        the inscription. The same rules apply to the public form and the CSV import.
        """
        self._normalize_inscription_vats(values)
        if not project.conf_show_contracted_power:
            values.pop("supplypoint_contracted_power", None)
        if not project.conf_show_access_tariff:
            values.pop("supplypoint_tariff", None)
            values.pop("tariff", None)
        if not project.conf_show_annual_consumption:
            values["inscriptionselfconsumption_annual_electricity_use"] = 0.0
        elif (
            values.get("inscriptionselfconsumption_annual_electricity_use")
            in MISSING_VALUES
        ):
            return _("Annual electricity consumption is required.")
        if not project.conf_show_participation:
            values.pop("inscriptionselfconsumption_participation", None)
        elif values.get("inscriptionselfconsumption_participation") in MISSING_VALUES:
            return _("Selected participation does not exist.")
        if not project.conf_bank_details:
            values.pop("inscription_acc_number", None)

        error, tariff, power = self._resolve_tariff_and_power(values, project)
        if error:
            return error
        values["tariff"] = tariff
        values["supplypoint_contracted_power"] = power
        return False

    def _normalize_inscription_vats(self, values):
        for key in ("inscription_partner_id_vat", "supplypoint_owner_id_vat"):
            if key in values:
                values[key] = self.normalize_vat(values.get(key))

    def _resolve_tariff_and_power(self, values, project):
        """Return (error, tariff, power) following the form configuration."""
        show_power = project.conf_show_contracted_power
        show_tariff = project.conf_show_access_tariff
        if not show_power and not show_tariff:
            return (
                _(
                    "At least one of these 2 fields must be visible on the form: "
                    "contracted power and/or access tariff"
                ),
                False,
                0.0,
            )

        power = 0.0
        if show_power:
            power = self._parse_power(values.get("supplypoint_contracted_power"))
            if power is False:
                return (
                    _("Current contracted power at the supply point is required."),
                    False,
                    0.0,
                )

        tariff = False
        if show_tariff:
            raw_tariff = values.get("supplypoint_tariff") or values.get("tariff")
            if raw_tariff in MISSING_VALUES:
                return (_("Access tariff is required."), False, power or 0.0)
            tariff = self.normalize_tariff_code(raw_tariff)
            if not tariff:
                return (_("The selected access tariff is not valid."), False, power)

        if show_power and show_tariff:
            if not self.tariff_matches_power(tariff, power):
                return (
                    _("The indicated power is incompatible with the selected tariff."),
                    tariff,
                    power,
                )
            return False, tariff, power
        if show_tariff:
            return False, tariff, 0.0
        return False, self._determine_tariff(power, {}), power

    def _determine_tariff(self, contracted_power, values):
        """
        Determine the appropriate tariff based on contracted power.

        Vehicle tariffs are never selected from power. An explicit tariff,
        including a vehicle tariff, is kept when the caller provides one.

        Args:
            contracted_power (float): Contracted power in kW
            values (dict): Form values that may contain tariff override

        Returns:
            str: Tariff code (2.0TD, 3.0TD, or 6.1TD unless explicitly overridden)
        """
        explicit_tariff = self.normalize_tariff_code(values.get("tariff"))
        if explicit_tariff:
            return explicit_tariff

        if contracted_power <= self.TARIFF_2_0TD_LIMIT:
            return self.DEFAULT_TARIFF_LOW
        elif contracted_power <= self.TARIFF_3_0TD_LIMIT:
            return self.DEFAULT_TARIFF_MEDIUM
        else:
            return self.DEFAULT_TARIFF_HIGH

    def _build_supply_point_address(self, values):
        """
        Build complete address string for supply point

        Args:
            values (dict): Form values containing address information

        Returns:
            str: Complete address string
        """
        street = values["supplypoint_street"]
        if values.get("street2"):
            street += " " + values["street2"]
        return street

    def _prepare_supply_point_values(
        self, values, project, partner, owner, tariff, country, state
    ):
        """
        Prepare values dictionary for supply point creation/update

        Args:
            values (dict): Form values
            project: Self-consumption project record
            partner: Partner record
            owner: Owner partner record
            tariff (str): Tariff code
            country: Country record
            state: State record

        Returns:
            dict: Values for supply point creation/update
        """
        street = self._build_supply_point_address(values)
        contracted_power = float(
            str(values.get("supplypoint_contracted_power", "0")).replace(",", ".")
        )

        vals = {
            "owner_id": owner.id,
            "contracted_power": contracted_power,
            "tariff": tariff,
            "partner_id": partner.id,
            "company_id": project.company_id.id,
            "street": street,
            "city": values["supplypoint_city"],
            "country_id": country.id,
            "state_id": state.id,
            "zip": values["supplypoint_zip"],
            "cadastral_reference": values["supplypoint_cadastral_reference"],
        }

        # Add self-consumption usage if configured
        if project.conf_used_in_selfconsumption:
            usage_value = values.get("supplypoint_used_in_selfconsumption")
            if usage_value and usage_value != "":
                vals["used_in_selfconsumption"] = usage_value

        return vals

    def _create_new_supply_point(self, values, project, partner, owner, tariff):
        """
        Create a new supply point record

        Args:
            values (dict): Form values
            project: Self-consumption project record
            partner: Partner record
            owner: Owner partner record
            tariff (str): Tariff code

        Returns:
            tuple: (error_flag, supply_point_or_error_message)
        """
        try:
            country = self._get_country(values, project)
            state = self._get_state(values, project, country)

            vals = self._prepare_supply_point_values(
                values, project, partner, owner, tariff, country, state
            )
            vals["code"] = values["supplypoint_cups"]

            supply_point = (
                self.env["energy_selfconsumption.supply_point"].sudo().create(vals)
            )
            return False, supply_point

        except Exception as e:
            return True, _(str(e))

    def _update_existing_supply_point(
        self,
        supply_point,
        values,
        project,
        partner,
        owner,
        tariff,
        defer_partner_changes=False,
    ):
        """
        Update an existing supply point record

        Args:
            supply_point: Existing supply point record
            values (dict): Form values
            project: Self-consumption project record
            partner: Partner record
            owner: Owner partner record
            tariff (str): Tariff code

        Returns:
            tuple: (error_flag, supply_point_or_error_message)
        """
        try:
            country = self._get_country(values, project)
            state = self._get_state(values, project, country)

            vals = self._prepare_supply_point_values(
                values, project, partner, owner, tariff, country, state
            )
            # Keep the stored address when the form has no country or state.
            # Writing False would violate the required columns and roll back
            # the whole registration.
            if not vals.get("country_id"):
                vals.pop("country_id", None)
            if not vals.get("state_id"):
                vals.pop("state_id", None)
            # A cancelled inscription applies a cooperator or owner change
            # through the modify wizard, so this write does not post it twice.
            if defer_partner_changes:
                if supply_point.partner_id != partner:
                    vals.pop("partner_id", None)
                if supply_point.owner_id != owner:
                    vals.pop("owner_id", None)
            vals["active"] = True

            supply_point.sudo().write(vals)
            return False, supply_point

        except Exception as e:
            return True, _(str(e))

    def _create_supply_point(
        self, values, project, partner, owner, tariff, reuse_inscription
    ):
        """
        Create or update supply point based on CUPS code

        Args:
            values (dict): Form values
            project: Self-consumption project record
            partner: Partner record
            owner: Owner partner record
            tariff (str): Tariff code

        Returns:
            tuple: (error_flag, success_message_or_error)
        """
        # Get partner with proper type context
        partner = partner.sudo().get_partner_with_type()

        cups_error = self._cups_validation_error(values.get("supplypoint_cups"))
        if cups_error:
            return True, cups_error

        # Reuse the supply point of this CUPS, including an archived one.
        supply_point = self._find_supply_point(
            values["supplypoint_cups"], project, reuse_inscription
        )

        # Create or update supply point. Keep the previous cooperator and
        # owner so the chatter can describe a real change.
        previous_partner = self.env["res.partner"]
        previous_owner = self.env["res.partner"]
        supply_point_existed = bool(supply_point)
        if not supply_point:
            error, supply_point = self._create_new_supply_point(
                values, project, partner, owner, tariff
            )
        else:
            previous_partner = supply_point.partner_id
            previous_owner = supply_point.owner_id
            error, supply_point = self._update_existing_supply_point(
                supply_point,
                values,
                project,
                partner,
                owner,
                tariff,
                defer_partner_changes=bool(reuse_inscription),
            )

        if error:
            return True, supply_point  # supply_point contains error message

        # Validate participation
        participation = self._get_participation(values, project)
        if not participation:
            return True, _("No participation found for this project.")

        # Create bank mandate
        error, mandate = self._create_bank_mandate(values, partner, project)
        if error:
            return True, mandate  # mandate contains error message

        # Get additional data
        effective_date = self._get_effective_date(values)
        annual_electricity_use = values.get(
            "inscriptionselfconsumption_annual_electricity_use", False
        )

        # Reuse the cancelled inscription instead of inserting a second row.
        if reuse_inscription:
            inscription = self._reuse_inscription_record(
                reuse_inscription,
                project,
                partner,
                effective_date,
                mandate,
                participation,
                annual_electricity_use,
                supply_point,
            )
            if supply_point_existed:
                self._with_registration_note_user(
                    supply_point
                ).post_inscription_arrival(
                    inscription, previous_partner, previous_owner
                )
            self._apply_cancelled_partner_changes(supply_point, partner, owner)
        else:
            self._create_inscription_record(
                project,
                partner,
                effective_date,
                mandate,
                participation,
                annual_electricity_use,
                supply_point,
            )

        return False, _("You have successfully registered.")

    def create_inscription(self, values, project):
        """
        Main method to create an inscription for self-consumption project

        Args:
            values (dict): Form values containing all inscription data
            project: Self-consumption project record

        Returns:
            tuple: (error_flag, message)
        """
        config_error = self.prepare_inscription_values(values, project)
        if config_error:
            return True, config_error

        vat = values.get("inscription_partner_id_vat")
        partner = self.resolve_inscription_partner(vat, project)
        draft_subscription = self.env["subscription.request"]
        if not partner:
            draft_subscription = self._draft_subscription_without_partner(vat, project)
        if not partner and not draft_subscription:
            return True, self.partner_registration_error_message()

        # Set default date format if not provided
        values.setdefault("date_format", "%Y-%m-%d")

        # Reject an invalid CUPS before any write. A later retry must not
        # accept it just because the supply point already exists.
        cups_error = self._cups_validation_error(values.get("supplypoint_cups"))
        if cups_error:
            return True, cups_error

        # Any non-cancelled inscription for this CUPS and project blocks a
        # second row, including an inactive one. Only a cancelled row is reused.
        cups = self._normalize_cups(values.get("supplypoint_cups"))
        values["supplypoint_cups"] = cups
        if partner and self._is_partner_already_registered(project, partner, cups):
            return True, _(
                "Partner with VAT {vat} is already registered in project {code}"
            ).format(vat=partner.vat, code=project.code)
        different_cooperator = self._different_cooperator_message(
            project, partner, cups
        )
        if different_cooperator:
            return True, different_cooperator
        reuse_inscription = self._latest_cancelled_inscription(project, cups)

        # Writes stay inside a savepoint. Returning an error from a nested
        # try/except would otherwise commit the supply point and the parent
        # energy_project.inscription without the self-consumption inscription.
        try:
            with self.env.cr.savepoint():
                if not partner:
                    partner = self._create_partner_from_draft_subscription(
                        draft_subscription, project
                    )
                owner = self._get_owner(values, project, partner)
                if not owner:
                    raise ValidationError(_("Owner could not be created or found."))

                contracted_power = float(
                    str(values.get("supplypoint_contracted_power", "0")).replace(
                        ",", "."
                    )
                )
                tariff = self._determine_tariff(contracted_power, values)
                error, message = self._create_supply_point(
                    values, project, partner, owner, tariff, reuse_inscription
                )
                if error:
                    raise ValidationError(message)
                return False, message
        except ValidationError as error:
            return True, error.args[0]

    def _find_supply_point(self, cups, project, reuse_inscription):
        """Return the supply point of this CUPS in the project company.

        A cancelled inscription keeps its supply point. The form updates that
        record instead of creating another one with the same CUPS. Archived
        supply points are included.
        """
        supply_point = reuse_inscription.supply_point_id if reuse_inscription else False
        if supply_point and self._normalize_cups(
            supply_point.code
        ) == self._normalize_cups(cups):
            return supply_point
        normalized = self._normalize_cups(cups)
        supply_points = (
            self.env["energy_selfconsumption.supply_point"]
            .sudo()
            .with_context(active_test=False)
            .search(
                [
                    ("company_id", "=", project.company_id.id),
                    ("code", "ilike", normalized),
                ],
                order="active desc, id asc",
            )
            .filtered(lambda point: self._normalize_cups(point.code) == normalized)
        )
        return supply_points[:1]

    def _cups_validation_error(self, code):
        """Return an error message when the CUPS checksum or format is invalid."""
        if not code:
            return _("Invalid CUPS code for supply point: {code}").format(code="")
        try:
            validate_cups_code(code, "CUPS", len(code))
        except ValidationError:
            return _("Invalid CUPS code for supply point: {code}").format(code=code)
        return False

    def _get_partner(self, vat, company_id):
        """
        Search for a partner based on VAT number

        Args:
            vat (str): VAT number to search for
            company_id (int): Company ID for multi-company context

        Returns:
            res.partner: Partner record or False if not found
        """
        normalized = self.normalize_vat(vat)
        if not normalized:
            return self.env["res.partner"]
        return (
            self.env["res.partner"]
            .sudo()
            .search(
                [
                    ("vat", "=ilike", normalized),
                    ("parent_id", "=", False),
                    ("company_ids", "in", (company_id)),
                ],
                limit=1,
            )
        )

    def resolve_inscription_partner(self, vat, project):
        """Return the partner allowed to register on this project.

        Effective members and invited participants are always accepted.
        When the project allows registrations in progress, an open
        subscription request that is not a voluntary contribution is enough.
        """
        partner = self._get_partner(vat, project.company_id.id)
        if partner and self._is_cooperator(partner, project):
            return partner
        if not project.conf_accept_pending_subscription:
            return self.env["res.partner"]
        open_requests = self._open_subscription_requests(vat, project)
        if partner and open_requests:
            return partner
        return open_requests.mapped("partner_id")[:1]

    def _draft_subscription_without_partner(self, vat, project):
        """Draft subscription request that can register before it is validated.

        The partner does not exist until the subscription request is validated.
        Creating it here lets the inscription proceed. The request stays in
        draft and no invoice is created.
        """
        if not project.conf_accept_pending_subscription:
            return self.env["subscription.request"]
        return self._open_subscription_requests(vat, project).filtered(
            lambda subscription: subscription.state == "draft"
            and not subscription.partner_id
        )[:1]

    def _create_partner_from_draft_subscription(self, subscription, project):
        """Create and link the partner stored on a draft subscription request.

        Uses the cooperator partner setup that runs during validation, and
        stops before the invoice. The request remains in draft.
        """
        subscription = subscription.sudo()
        partner = subscription.setup_partner()
        if subscription.vat and not partner.vat:
            partner.vat = subscription.vat
        if project.company_id not in partner.company_ids:
            partner.company_ids = [(4, project.company_id.id)]
        subscription.message_post(
            body=_(
                "WARNING: The person or entity linked to this request has "
                "registered an early inscription in the photovoltaic project "
                "{project}."
            ).format(project=escape(project.name or ""))
        )
        return partner

    def _open_subscription_requests(self, vat, project):
        """Open subscription requests in this community for the given VAT.

        Archived requests, cancelled requests and voluntary contributions
        are excluded.
        """
        normalized = self.normalize_vat(vat)
        if not normalized:
            return self.env["subscription.request"]
        voluntary_category = self.env.ref(VOLUNTARY_SHARE_CATEGORY_XMLID)
        requests = (
            self.env["subscription.request"]
            .sudo()
            .search(
                [
                    ("company_id", "=", project.company_id.id),
                    ("active", "=", True),
                    ("state", "!=", "cancelled"),
                    "|",
                    ("vat", "=ilike", normalized),
                    ("partner_id.vat", "=ilike", normalized),
                ]
            )
        )
        return requests.filtered(
            lambda subscription: subscription.share_product_id.categ_id
            and subscription.share_product_id.categ_id != voluntary_category
        )

    def _is_cooperator(self, partner, project):
        """
        Verify if partner is a cooperative member or authorized for energy actions

        Args:
            partner: Partner record to verify
            project: Project record for company context

        Returns:
            bool: True if partner is authorized, False otherwise
        """
        # Check cooperative membership
        return bool(
            self.env["cooperative.membership"]
            .sudo()
            .search(
                [
                    ("company_id", "=", project.company_id.id),
                    ("partner_id", "=", partner.id),
                    "|",
                    ("member", "=", True),
                    ("effective_invited", "=", True),
                ]
            )
        )

    def _latest_valid_mandate(self, partner, project):
        """Return the newest valid mandate of the partner in this community."""
        return (
            self.env["account.banking.mandate"]
            .sudo()
            .search(
                [
                    ("partner_id", "=", partner.id),
                    ("company_id", "=", project.company_id.id),
                    ("state", "=", "valid"),
                    ("partner_bank_id", "!=", False),
                ],
                order="create_date desc, id desc",
                limit=1,
            )
        )

    def _create_bank_mandate(self, values, partner, project):
        """Create a mandate from the form IBAN, or reuse the latest valid one.

        When the form does not ask for bank details, the inscription keeps the
        most recently created valid mandate. It stays empty when there is none.
        """
        if not project.conf_bank_details:
            mandate = self._latest_valid_mandate(partner, project)
            return False, mandate or None
        iban_number = values.get("inscription_acc_number", False)
        if not iban_number:
            return True, _("The IBAN field cannot be empty.")

        try:
            iban.validate(iban_number)
        except Exception as e:
            return True, _("Invalid IBAN: {error}").format(error=e)

        bank_account = (
            self.env["res.partner.bank"]
            .sudo()
            .search(
                [
                    ("acc_number", "=", iban_number),
                    ("partner_id", "=", partner.id),
                    ("company_id", "=", project.company_id.id),
                ]
            )
        )

        if not bank_account:
            bank_account = (
                self.env["res.partner.bank"]
                .sudo()
                .create(
                    {
                        "acc_number": iban_number,
                        "partner_id": partner.id,
                        "company_id": project.company_id.id,
                    }
                )
            )

        mandate_auth_date = self._get_mandate_auth_date(values)
        mandate_obj = (
            self.env["account.banking.mandate"]
            .with_company(project.company_id)
            .sudo()
            .search(
                [
                    ("partner_bank_id", "=", bank_account.id),
                    ("partner_id", "=", partner.id),
                    ("company_id", "=", project.company_id.id),
                ],
                limit=1,
            )
        )
        if mandate_obj:
            return False, mandate_obj
        return False, (
            self.env["account.banking.mandate"]
            .with_company(project.company_id)
            .sudo()
            .create(
                {
                    "recurrent_sequence_type": "first",
                    "scheme": "CORE",
                    "format": "sepa",
                    "type": "recurrent",
                    "state": "valid",
                    "signature_date": mandate_auth_date,
                    "partner_bank_id": bank_account.id,
                    "partner_id": partner.id,
                    "company_id": project.company_id.id,
                }
            )
        )

    def _get_mandate_auth_date(self, values):
        """Obtains the date of authorization of the mandate."""
        date_format = values.get("date_format", "%Y-%m-%d")
        mandate_auth_date = values.get(
            "mandate_auth_date", datetime.now().strftime(date_format)
        )
        return datetime.strptime(mandate_auth_date, date_format).date()

    def _normalize_cups(self, code):
        """Compare CUPS without spaces or letter-case differences."""
        return "".join((code or "").split()).upper()

    def _is_partner_already_registered(self, project, partner, code):
        """True when this cooperator already has a non-cancelled inscription."""
        return bool(
            self._partner_cups_inscriptions(project, partner, code).filtered(
                lambda inscription: inscription.state != INSCRIPTION_STATE_CANCELLED
            )
        )

    def _cancelled_same_partner_inscription(self, project, partner, code):
        """Most recent cancelled inscription for this cooperator, CUPS and project."""
        cancelled = self._partner_cups_inscriptions(project, partner, code).filtered(
            lambda inscription: inscription.state == INSCRIPTION_STATE_CANCELLED
        )
        return cancelled.sorted(
            key=lambda inscription: (inscription.create_date, inscription.id),
            reverse=True,
        )[:1]

    def _partner_cups_inscriptions(self, project, partner, code):
        return self._project_cups_inscriptions(project, code).filtered(
            lambda inscription: inscription.partner_id == partner
        )

    def _project_cups_inscriptions(self, project, code):
        """Inscriptions of this project whose supply point has this CUPS.

        The search is sudo and includes archived supply points, so the public
        form cannot miss an inactive inscription and create a second one.
        """
        normalized = self._normalize_cups(code)
        if not project or not normalized:
            return self.env["energy_selfconsumption.inscription_selfconsumption"]
        inscriptions = (
            self.env["energy_selfconsumption.inscription_selfconsumption"]
            .sudo()
            .with_context(active_test=False)
            .search(
                [
                    ("selfconsumption_project_id", "=", project.id),
                    ("supply_point_id.code", "ilike", normalized),
                ]
            )
        )
        return inscriptions.filtered(
            lambda inscription: self._normalize_cups(inscription.code) == normalized
        )

    def _latest_cancelled_inscription(self, project, code):
        """Most recent cancelled inscription for this project and CUPS."""
        cancelled = self._project_cups_inscriptions(project, code).filtered(
            lambda inscription: inscription.state == INSCRIPTION_STATE_CANCELLED
        )
        return cancelled.sorted(
            key=lambda inscription: (inscription.create_date, inscription.id),
            reverse=True,
        )[:1]

    def _different_cooperator_message(self, project, partner, code):
        """Reject a CUPS that still belongs to another cooperator."""
        blocking = self._project_cups_inscriptions(project, code).filtered(
            lambda inscription: inscription.state != INSCRIPTION_STATE_CANCELLED
            and inscription.partner_id != partner
        )
        if not blocking:
            return False
        return _(
            "This CUPS is already linked to another member person or entity of "
            "the Community for this project. Please contact the Community "
            "administrators to manage it (%(email)s)."
        ) % {"email": project.company_id.email or ""}

    def _get_participation(self, values, project):
        """Seeks participation in the project."""
        domain = [("project_id", "=", project.id)]
        if "inscriptionselfconsumption_participation" in values:
            domain.append(
                (
                    "quantity",
                    "=",
                    float(values["inscriptionselfconsumption_participation"]),
                )
            )
        return (
            self.env["energy_selfconsumptions.participation"]
            .sudo()
            .search(domain, limit=1)
        )

    def _get_effective_date(self, values):
        """Gets the effective date."""
        date_format = values.get("date_format", "%Y-%m-%d")
        effective_date = values.get(
            "effective_date", datetime.now().strftime(date_format)
        )
        return datetime.strptime(effective_date, date_format).date()

    def _create_inscription_record(
        self,
        project,
        partner,
        effective_date,
        mandate,
        participation,
        annual_electricity_use,
        supply_point,
    ):
        # partner = partner.sudo().get_partner_with_type()
        """Creates the registration record and logs the received values."""
        inscription = (
            self.env["energy_selfconsumption.inscription_selfconsumption"]
            .sudo()
            .create(
                {
                    "project_id": project.project_id.id,
                    "selfconsumption_project_id": project.id,
                    "partner_id": partner.id,
                    "effective_date": effective_date,
                    "mandate_id": mandate.id if mandate else False,
                    "participation_id": participation.id,
                    "participation_assigned_quantity": participation.quantity,
                    "participation_real_quantity": participation.quantity,
                    "annual_electricity_use": annual_electricity_use,
                    "accept": True,
                    "member": True,
                    "supply_point_id": supply_point.id,
                }
            )
        )
        self._with_registration_note_user(inscription).post_received_values()
        return inscription

    def _registration_note_env(self):
        """Environment that posts notes for a public form submission.

        The visitor may be anonymous or unable to read the cooperator. The
        note is posted by the administrator, with access checks bypassed.
        """
        if not self.env.context.get("inscription_public_form"):
            return self.env
        admin = self.env.ref("base.user_admin")
        return self.env(user=admin.id, su=True)

    def _with_registration_note_user(self, record):
        if self.env.context.get("inscription_public_form"):
            return record.with_env(self._registration_note_env())
        return record.with_user(self.env.user)

    def _cancelled_reuse_justification(self):
        """Reason stored when a cancelled inscription is submitted again."""
        return _(
            "Cooperator and or owner change caused by receiving a new "
            "inscription over a pre-existing one in the cancelled state"
        )

    def _apply_cancelled_partner_changes(self, supply_point, partner, owner):
        """Apply a cooperator or owner change with the supply point wizard.

        The same cooperator only goes through the wizard when the owner
        changes. Another cooperator always does, and the owner is included
        when that changes too.
        """
        if supply_point.partner_id == partner and supply_point.owner_id == owner:
            return
        wizard = (
            self.env["energy_selfconsumption.supply_point.modify.wizard"]
            .with_env(self._registration_note_env())
            .sudo()
            .create(
                {
                    "supply_point_id": supply_point.id,
                    "partner_id": partner.id,
                    "owner_id": owner.id,
                    "original_partner_id": supply_point.partner_id.id,
                    "original_owner_id": supply_point.owner_id.id,
                    "justification": self._cancelled_reuse_justification(),
                }
            )
        )
        wizard.action_confirm()

    def _reuse_inscription_record(
        self,
        inscription,
        project,
        partner,
        effective_date,
        mandate,
        participation,
        annual_electricity_use,
        supply_point,
    ):
        """Set a cancelled inscription back to inactive with the new values.

        Requested and agreed participation take the quantity of this
        registration. Actual participation goes back to zero.
        """
        # Delegated fields are written one by one. Clear a mandate that
        # belongs to the previous cooperator before the partner changes,
        # otherwise the parent constraint rejects the write.
        if inscription.mandate_id and (
            not mandate or inscription.mandate_id.partner_id != partner
        ):
            inscription.sudo().write({"mandate_id": False})
        inscription.sudo().write(
            {
                "project_id": project.project_id.id,
                "selfconsumption_project_id": project.id,
                "partner_id": partner.id,
                "effective_date": effective_date,
                "mandate_id": mandate.id if mandate else False,
                "participation_id": participation.id,
                "participation_assigned_quantity": participation.quantity,
                "participation_real_quantity": 0.0,
                "annual_electricity_use": annual_electricity_use,
                "accept": True,
                "member": True,
                "state": INSCRIPTION_STATE_INACTIVE,
                "supply_point_id": supply_point.id,
            }
        )
        self._with_registration_note_user(inscription).post_reused_values()
        return inscription

    def _get_owner(
        self,
        values,
        project,
        partner,
    ):
        # Check if the owner is the same as the partner
        partner_vat = self.normalize_vat(values.get("inscription_partner_id_vat"))
        owner_vat = self.normalize_vat(values.get("supplypoint_owner_id_vat"))
        if partner_vat and partner_vat == owner_vat:
            values["supplypoint_owner_id_same"] = "yes"

        """Obtains or creates the owner of the supply."""
        if values.get("supplypoint_owner_id_same", "no") == "yes":
            if project.conf_vulnerability_situation:
                if (
                    values.get("supplypoint_owner_id_vulnerability_situation", False)
                    and values.get(
                        "supplypoint_owner_id_vulnerability_situation", False
                    )
                    != ""
                ):
                    partner.sudo().write(
                        {
                            "vulnerability_situation": values.get(
                                "supplypoint_owner_id_vulnerability_situation", None
                            )
                        }
                    )
            return partner

        country = self._get_country(values, project)
        state = self._get_state(values, project, country)
        lang = self._get_language(values)
        formatted_birthdate = self._get_formatted_birthdate(values)
        owner = self._get_existing_contact_owner(values, project)

        if not owner:
            return self._create_new_owner(
                values,
                project,
                country,
                state,
                lang,
                formatted_birthdate,
            )

        return self._update_owner_address(project, owner, values, country, state)

    def _get_country(self, values, project):
        """Obtains the country based on the project or values."""
        if not values.get("country", False):
            return project.company_id.partner_id.country_id
        return (
            self.env["res.country"]
            .sudo()
            .search([("code", "=", values.get("country"))])
        )

    def _get_state(self, values, project, country):
        """Gets the state based on values and country."""
        if not values.get("state", False):
            return project.company_id.partner_id.state_id
        return (
            self.env["res.country.state"]
            .sudo()
            .search(
                [("code", "=", values.get("state")), ("country_id", "=", country.id)]
            )
        )

    def _get_language(self, values):
        """Gets the language based on values."""
        lang_code = values.get("supplypoint_owner_id_lang")
        return (
            self.env["res.lang"].sudo().search([("iso_code", "=", lang_code)])
            if lang_code
            else None
        )

    def _get_formatted_birthdate(self, values):
        """Gets the formatted date of birth."""
        if (
            "supplypoint_owner_id_birthdate_date" in values
            and values["supplypoint_owner_id_birthdate_date"] != ""
        ):
            birthdate_obj = datetime.strptime(
                values["supplypoint_owner_id_birthdate_date"], "%d/%m/%Y"
            )
            return birthdate_obj.strftime("%Y-%m-%d")
        return None

    def _search_partner_by_vat(self, vat, company_id, partner_type):
        """Find a partner by VAT without depending on the letter case."""
        normalized = self.normalize_vat(vat)
        if not normalized:
            return self.env["res.partner"]
        return (
            self.env["res.partner"]
            .sudo()
            .search(
                [
                    ("company_ids", "in", (company_id,)),
                    ("vat", "=ilike", normalized),
                    ("type", "=", partner_type),
                ],
                limit=1,
            )
        )

    def _get_existing_contact_owner(self, values, project):
        """Search for an existing VAT-based owner."""
        return self._search_partner_by_vat(
            values.get("supplypoint_owner_id_vat"),
            project.company_id.id,
            "contact",
        )

    def _get_existing_owner_self_consumption_owner(self, values, project):
        """Search for an existing VAT-based owner."""
        return self._search_partner_by_vat(
            values.get("supplypoint_owner_id_vat"),
            project.company_id.id,
            "owner_self-consumption",
        )

    def _create_new_owner(
        self,
        values,
        project,
        country,
        state,
        lang,
        formatted_birthdate,
    ):
        """Creates a new owner."""
        vals = {
            "firstname": values["supplypoint_owner_id_name"],
            "lastname": values["supplypoint_owner_id_lastname"],
            "gender": values.get("supplypoint_owner_id_gender"),
            "birthdate_date": formatted_birthdate,
            "phone": values.get("supplypoint_owner_id_phone"),
            "lang": lang.code if lang else lang,
            "email": values.get("supplypoint_owner_id_email"),
            "vat": values["supplypoint_owner_id_vat"],
            "type": "contact",
            "company_id": project.company_id.id,
            "company_type": "person",
            "country_id": country.id,
            "state_id": state.id,
            "street": values["supplypoint_street"],
            "city": values["supplypoint_city"],
            "zip": values["supplypoint_zip"],
        }
        if project.conf_vulnerability_situation:
            if (
                values.get("supplypoint_owner_id_vulnerability_situation", False)
                and values.get("supplypoint_owner_id_vulnerability_situation", False)
                != ""
            ):
                vals["vulnerability_situation"] = values.get(
                    "supplypoint_owner_id_vulnerability_situation", None
                )
        return self.env["res.partner"].sudo().create(vals)

    def _update_owner_address(self, project, owner, values, country, state):
        """Update the address of an existing owner."""
        exists = self._get_existing_owner_self_consumption_owner(values, project)
        if exists:
            vals = {
                "type": "owner_self-consumption",
                "company_id": project.company_id.id,
                "company_type": "person",
                "parent_id": owner.id,
                "country_id": country.id,
                "state_id": state.id,
            }
            if (
                values.get("supplypoint_owner_id_name", False)
                and values.get("supplypoint_owner_id_name", False) != ""
            ):
                vals["firstname"] = values["supplypoint_owner_id_name"]
            if (
                values.get("supplypoint_owner_id_lastname", False)
                and values.get("supplypoint_owner_id_lastname", False) != ""
            ):
                vals["lastname"] = values["supplypoint_owner_id_lastname"]
            if (
                values.get("supplypoint_owner_id_gender", False)
                and values.get("supplypoint_owner_id_gender", False) != ""
            ):
                vals["gender"] = values.get("supplypoint_owner_id_gender")
            if (
                values.get("supplypoint_owner_id_birthdate_date", False)
                and values.get("supplypoint_owner_id_birthdate_date", False) != ""
            ):
                vals["birthdate_date"] = self._get_formatted_birthdate(values)
            if (
                values.get("supplypoint_owner_id_phone", False)
                and values.get("supplypoint_owner_id_phone", False) != ""
            ):
                vals["phone"] = values.get("supplypoint_owner_id_phone")
            if (
                values.get("supplypoint_owner_id_lang", False)
                and values.get("supplypoint_owner_id_lang", False) != ""
            ):
                vals["lang"] = self._get_language(values).code
            if (
                values.get("supplypoint_owner_id_email", False)
                and values.get("supplypoint_owner_id_email", False) != ""
            ):
                vals["email"] = values.get("supplypoint_owner_id_email")
            if (
                values.get("supplypoint_owner_id_vat", False)
                and values.get("supplypoint_owner_id_vat", False) != ""
            ):
                vals["vat"] = values.get("supplypoint_owner_id_vat")
            if (
                values.get("supplypoint_street", False)
                and values.get("supplypoint_street", False) != ""
            ):
                vals["street"] = values.get("supplypoint_street")
            if (
                values.get("supplypoint_city", False)
                and values.get("supplypoint_city", False) != ""
            ):
                vals["city"] = values.get("supplypoint_city")
            if (
                values.get("supplypoint_zip", False)
                and values.get("supplypoint_zip", False) != ""
            ):
                vals["zip"] = values.get("supplypoint_zip")

            if project.conf_vulnerability_situation:
                if (
                    values.get("supplypoint_owner_id_vulnerability_situation", False)
                    and values.get(
                        "supplypoint_owner_id_vulnerability_situation", False
                    )
                    != ""
                ):
                    vals["vulnerability_situation"] = values.get(
                        "supplypoint_owner_id_vulnerability_situation", None
                    )
            exists.sudo().write(vals)
            return exists

        vals = {
            "firstname": values["supplypoint_owner_id_name"],
            "lastname": values["supplypoint_owner_id_lastname"],
            "gender": values.get("supplypoint_owner_id_gender"),
            "birthdate_date": self._get_formatted_birthdate(values),
            "phone": values.get("supplypoint_owner_id_phone"),
            "lang": self._get_language(values).code
            if self._get_language(values)
            else None,
            "email": values.get("supplypoint_owner_id_email"),
            "vat": values["supplypoint_owner_id_vat"],
            "type": "owner_self-consumption",
            "company_id": project.company_id.id,
            "company_type": "person",
            "parent_id": owner.id,
            "country_id": country.id,
            "state_id": state.id,
            "street": values["supplypoint_street"],
            "city": values["supplypoint_city"],
            "zip": values["supplypoint_zip"],
        }
        if project.conf_vulnerability_situation:
            if (
                values.get("supplypoint_owner_id_vulnerability_situation", False)
                and values.get("supplypoint_owner_id_vulnerability_situation", False)
                != ""
            ):
                vals["vulnerability_situation"] = values.get(
                    "supplypoint_owner_id_vulnerability_situation", None
                )
        return self.env["res.partner"].sudo().create(vals)
