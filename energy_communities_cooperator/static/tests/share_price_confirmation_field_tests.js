/** @odoo-module **/

import {makeView, setupViewRegistries} from "@web/../tests/views/helpers";
import {click, editInput, getFixture, nextTick} from "@web/../tests/helpers/utils";

let serverData;
let target;

QUnit.module("SharePriceMonetaryField", (hooks) => {
    hooks.beforeEach(() => {
        serverData = {
            models: {
                partner: {
                    fields: {
                        list_price: {string: "Sales Price", type: "monetary"},
                        currency_id: {
                            string: "Currency",
                            type: "many2one",
                            relation: "currency",
                        },
                    },
                    records: [
                        {id: 1, list_price: 50, currency_id: 1},
                        {id: 2, list_price: 120, currency_id: 1},
                    ],
                },
                currency: {
                    fields: {
                        symbol: {string: "Symbol", type: "char"},
                        position: {string: "Position", type: "char"},
                    },
                    records: [
                        {
                            id: 1,
                            display_name: "$",
                            symbol: "$",
                            position: "before",
                        },
                    ],
                },
            },
        };
        target = getFixture();
        setupViewRegistries();
    });

    function priceInput() {
        return target.querySelector(".o_field_widget[name=list_price] input");
    }

    async function makePriceForm(mockRPC) {
        await makeView({
            type: "form",
            resModel: "partner",
            serverData,
            resId: 1,
            resIds: [1, 2],
            arch: `
                <form>
                    <field name="list_price" widget="share_price_monetary"/>
                    <field name="currency_id" invisible="1"/>
                </form>`,
            mockRPC,
        });
        await nextTick();
    }

    function confirmationPayload() {
        return {
            title: "Confirmation",
            message: "Change the price?",
            confirm_label: "Yes",
            cancel_label: "Cancel",
        };
    }

    QUnit.test(
        "pager does not ask to confirm another record's price",
        async (assert) => {
            await makePriceForm((route, args) => {
                if (!args || !args.method) {
                    return;
                }
                if (args.method === "get_share_price_change_confirmation") {
                    assert.step("confirm");
                    return confirmationPayload();
                }
                if (args.method === "write") {
                    assert.step("write");
                }
            });

            assert.strictEqual(priceInput().value, "50.00");
            await click(target.querySelector(".o_pager_next"));
            await nextTick();

            assert.containsNone(target, ".modal");
            assert.strictEqual(target.querySelector(".o_pager_value").textContent, "2");
            assert.strictEqual(priceInput().value, "120.00");
            const secondRecord = serverData.models.partner.records.find((record) => {
                return record.id === 2;
            });
            assert.strictEqual(secondRecord.list_price, 120);

            await click(target.querySelector(".o_pager_previous"));
            await nextTick();
            assert.containsNone(target, ".modal");
            assert.strictEqual(priceInput().value, "50.00");
            assert.verifySteps([]);
        }
    );

    QUnit.test(
        "cancelling a real price edit restores that record only",
        async (assert) => {
            await makePriceForm((route, args) => {
                if (args && args.method === "get_share_price_change_confirmation") {
                    assert.step(`confirm ${args.args[0][0]} ${args.args[1]}`);
                    return confirmationPayload();
                }
            });

            await editInput(target, ".o_field_widget[name=list_price] input", "80");
            await nextTick();

            assert.containsOnce(target, ".modal");
            assert.verifySteps(["confirm 1 80"]);
            await click(target, ".modal-footer .btn-secondary");
            await nextTick();

            assert.containsNone(target, ".modal");
            assert.strictEqual(priceInput().value, "50.00");

            await click(target.querySelector(".o_pager_next"));
            await nextTick();
            assert.containsNone(target, ".modal");
            assert.strictEqual(priceInput().value, "120.00");
            const records = serverData.models.partner.records;
            assert.strictEqual(
                records.find((record) => record.id === 1).list_price,
                50
            );
            assert.strictEqual(
                records.find((record) => record.id === 2).list_price,
                120
            );
            assert.verifySteps([]);
        }
    );

    QUnit.test("confirming a real price edit keeps the typed price", async (assert) => {
        await makePriceForm((route, args) => {
            if (args && args.method === "get_share_price_change_confirmation") {
                return confirmationPayload();
            }
        });

        await editInput(target, ".o_field_widget[name=list_price] input", "80");
        await nextTick();
        assert.containsOnce(target, ".modal");
        await click(target, ".modal-footer .btn-primary");
        await nextTick();

        assert.containsNone(target, ".modal");
        assert.strictEqual(priceInput().value, "80.00");
        assert.strictEqual(target.querySelector(".o_pager_value").textContent, "1");
    });
});
