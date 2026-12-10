/** @odoo-module **/

import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {ConfirmationDialog} from "@web/core/confirmation_dialog/confirmation_dialog";
import {MonetaryField} from "@web/views/fields/monetary/monetary_field";

import {onWillUnmount, onWillUpdateProps} from "@odoo/owl";

const PRICE_EPSILON = 0.0000001;

export class SharePriceMonetaryField extends MonetaryField {
    setup() {
        super.setup();
        this.dialog = useService("dialog");
        this.orm = useService("orm");
        this.lastCommittedPrice = this.props.value;
        this.ignoreNextPriceChange = false;
        this.confirmationTarget = undefined;
        this.priceChangeToken = 0;
        this.closePriceDialog = undefined;
        onWillUpdateProps((nextProps) => this.onPricePropsUpdate(nextProps));
        onWillUnmount(() => this.invalidatePendingConfirmation());
    }

    pricesDiffer(left, right) {
        return Math.abs((left || 0) - (right || 0)) > PRICE_EPSILON;
    }

    /**
     * Drop a confirmation that belongs to a previous value or record.
     * Closing the dialog does not restore the price.
     */
    invalidatePendingConfirmation() {
        this.priceChangeToken++;
        this.confirmationTarget = undefined;
        const close = this.closePriceDialog;
        this.closePriceDialog = undefined;
        if (close) {
            close();
        }
    }

    acceptRecordPrice(price) {
        this.invalidatePendingConfirmation();
        this.lastCommittedPrice = price;
        this.ignoreNextPriceChange = false;
    }

    async onPricePropsUpdate(nextProps) {
        // The form pager reuses this field for the next record. That value
        // change is not an edit of the contribution that was on screen.
        if (this.props.record.resId !== nextProps.record.resId) {
            this.acceptRecordPrice(nextProps.value);
            return;
        }
        if (this.ignoreNextPriceChange) {
            this.ignoreNextPriceChange = false;
            this.lastCommittedPrice = nextProps.value;
            this.confirmationTarget = undefined;
            return;
        }
        if (!this.pricesDiffer(this.lastCommittedPrice, nextProps.value)) {
            this.invalidatePendingConfirmation();
            return;
        }
        if (
            this.confirmationTarget !== undefined &&
            !this.pricesDiffer(this.confirmationTarget, nextProps.value)
        ) {
            return;
        }
        if (nextProps.readonly || !nextProps.record.resId) {
            this.acceptRecordPrice(nextProps.value);
            return;
        }
        const recordId = this.props.record.resId;
        const requestedPrice = nextProps.value;
        const previousPrice = this.lastCommittedPrice;
        // Captured before the await: once the pager moves, this.props.update
        // writes on the record that is then on screen.
        const restorePrice = this.props.update;
        const token = ++this.priceChangeToken;
        this.confirmationTarget = requestedPrice;
        const payload = await this.orm.call(
            "product.template",
            "get_share_price_change_confirmation",
            [[recordId], requestedPrice]
        );
        if (token !== this.priceChangeToken || this.props.record.resId !== recordId) {
            return;
        }
        if (!payload) {
            this.lastCommittedPrice = requestedPrice;
            this.confirmationTarget = undefined;
            return;
        }
        if (this.closePriceDialog) {
            const closePrevious = this.closePriceDialog;
            this.closePriceDialog = undefined;
            closePrevious();
        }
        this.closePriceDialog = this.dialog.add(ConfirmationDialog, {
            title: payload.title,
            body: payload.message,
            confirmLabel: payload.confirm_label,
            cancelLabel: payload.cancel_label,
            confirm: () => {
                this.closePriceDialog = undefined;
                if (this.props.record.resId !== recordId) {
                    return;
                }
                this.lastCommittedPrice = requestedPrice;
                this.confirmationTarget = undefined;
            },
            cancel: async () => {
                this.closePriceDialog = undefined;
                this.confirmationTarget = undefined;
                if (this.props.record.resId !== recordId) {
                    return;
                }
                this.ignoreNextPriceChange = true;
                await restorePrice(previousPrice);
            },
        });
    }
}

SharePriceMonetaryField.template = "web.MonetaryField";
SharePriceMonetaryField.supportedTypes = ["monetary", "float"];

registry.category("fields").add("share_price_monetary", SharePriceMonetaryField);
