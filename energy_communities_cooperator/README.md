# Energy Communities Cooperator

## Changelog

## Changelog

### 2026-12-10 (v16.0.0.8.11)

- Update the Basque greeting in the voluntary contribution confirmation email

### 2026-12-10 (v16.0.0.8.10)

- Keep the sale price when paging contribution forms

### 2026-11-26 (v16.0.0.8.9)

- Keep voluntary share requests valid when the representative is incomplete

### 2026-11-25 (v16.0.0.8.8)

- Make massive_import_id optional when creating a subscription request
- Delete energy_communities_cooperator/wizards/account_payment_register.py
- Add new field massive_import_id

### 2026-11-25 (v16.0.0.8.7)

- Now on product copy default_code and ref_name set (copy) on final
- Confirm share price changes instead of a non-blocking note
- Store the share type of the membership company during payment
- Accept a share code stored outside the active company dropdown

### 2026-11-25 (v16.0.0.8.6)

- New filters add product_template_share_search_view and
  cooperator.product_template_action

### 2026-10-21 (v16.0.0.8.5)

- Fix tests

### 2026-10-14 (v16.0.0.8.4)

- add case SubscriptionMode.company_member_associations in subscription requests

### 2026-09-23 (v16.0.0.8.3)

- create_cooperative_membership has to be called with a company object not with an
  integer

### 2026-09-21 (v16.0.0.8.2)

- Fix transalations for account number owner advise

### 2026-08-05 (v16.0.0.8.1)

- Add vat validation for subscription requests

### 2026-08-03 (v16.0.0.8.0)

- Delete voluntary_share_id on res_company and res_config_settings
- New method for get_voluntary_share_id and change code to apply.

### 2026-08-03 (v16.0.0.7.5)

- fix email_to and body translations in email_template_confirmation_voluntary_share

### 2026-07-22 (v16.0.0.7.4)

- New point of menu
- New view resConfidsettings
- Change view landing page
- Fix HTML code

### 2026-07-22 (v16.0.0.7.3)

- set environment company when is not present when creating a SR
- set correct values in a voluntary share SR

### 2026-06-10 (v16.0.0.7.2)

- Add and improve translations

### 2026-06-10 (v16.0.0.7.1)

- Fix duplicate vat on reports

### 2026-04-27 (v16.0.0.7.0)

- New form for new cooperative members
- New form for voluntary shares
- New views to manage forms and products

### 2026-03-02 (v16.0.0.6.3)

- fix bad partner_bank_id assignation on voluntary interest return invoices

### 2026-01-19 (v16.0.0.6.2)

- fix formula voluntary share interest return

### 2026-01-18 (v16.0.0.6.1)

- fix the count of the days between the start and end period of a share
- fix the calculation of the share day one year before
- more verbose and descriptions in interest calculations

### 2026-01-10 (v16.0.0.6.0)

- Add wizard to send emails to a cooperator
- fix correct taxes in product
- Improvement translations

### 2026-01-30 (v16.0.0.5.4)

- Fix translations for:

  - msgid "Sell Back"
  - msgid "Transfer"
  - sentence in basc language for msg:
    model:mail.template,body_html:cooperator.email_template_confirmation
  - variable to choose the correct iban account
  - msgid for model:mail.template,body_html:cooperator.email_template_release_capital

### 2026-01-30 (v16.0.0.5.3)

- Fix email.template cooperator.email_template_confirmation for field email_cc

### 2026-01-29 (v16.0.0.5.2)

- Update email.template cooperator.email_template_confirmation for field email_cc

### 2026-01-15 (v16.0.0.5.1)

- numberof_effective_inviteds,numberof_effective_members and
  numberof_effective_cooperators are fixed

### 2025-11-12 (v16.0.0.5.0)

- Moves all new fields of res company model to res_config_setting

### 2025-11-03 (v16.0.0.4.1)

- Adjustments for new public form for new community creation

### 2025-10-22 (v16.0.0.4.0)

- Improved MulltiCompanyEasyCreationWizard

### 2025-09-23 (v16.0.0.3.7)

- fix added new translations

### 2025-09-23 (v16.0.0.3.6)

- Fix translations

### 2025-05-21

- Added Readme
