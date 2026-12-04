# Outline — human runbook

The human guide now lives in Outline: [Add a family member](https://docs.proxy.sharmamohit.com/doc/add-a-family-member-BGnXbrrdYe) · [Verify collection access](https://docs.proxy.sharmamohit.com/doc/verify-collection-access-nogMz7WlQe).

## 5. Agent and test accounts

The owner manages all four collections. Grant `claude-agent` **Can edit** on each and set **All members** to **No access** on each. Give the `family` group **Can view** on Infrastructure and Hobbies and **Can edit** on Household. Only the owner and `claude-agent` have access to Personal. Keep `outline-test-family` an ordinary Editor in `family` with no individual shares.

## 6. Adding a family member

Add the PocketID/LLDAP account to `outline-users`. After the first Outline sign-in, add the Editor to the Outline `family` group. Verify their access from their own session. To remove access, remove the identity group membership and suspend the Outline user.

## 7. Family isolation test

Sign in as `outline-test-family` in a private window. Open Infrastructure and Hobbies and check that editing is unavailable on both. Edit the Household test page, reload to verify the change, then restore its original text. Check that Personal is absent from the sidebar and search, and that a known Personal page URL is denied.

Run `~/backups/c2/outline/privacy-test.sh` on the LAN or VPN with a temporary, unscoped family API key, then revoke the key. The script checks effective edit permissions without saving content and requires HTTP 403 from its single `documents.update` probe on the Infrastructure test page. Keep the Infrastructure and Household marker pages for this check.
