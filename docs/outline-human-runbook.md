# Outline — human runbook

The human guide now lives in Outline: [Add a family member](https://docs.proxy.sharmamohit.com/doc/add-a-family-member-BGnXbrrdYe) · [Verify collection access](https://docs.proxy.sharmamohit.com/doc/verify-collection-access-nogMz7WlQe).

Sections 5-7 describe the original two-collection policy. The current policy (four collections, family can view Infrastructure and Hobbies) and its test are in the Outline pages "Add a family member" and "Verify collection access", and in `~/backups/c2/outline/privacy-test.sh`.

These are the steps only the owner can perform, with exact values. See
`docs/outline.md` for the architecture and the traps.

## 1. PocketID client

Do this before the first deploy. PocketID is `https://pocketid.proxy.sharmamohit.com`.

1. **Group `outline-users`.** Create it in the place the Immich groups were created. Add the
   owner. Family members and the agent accounts join later.
2. **OIDC client `outline`:**

   | Field | Value |
   |---|---|
   | Name | `outline` |
   | Callback URL | `https://docs.proxy.sharmamohit.com/auth/oidc.callback` (exactly this one, no wildcard) |
   | Logout callback URL | `https://docs.proxy.sharmamohit.com` (no trailing slash: Outline sends its `URL` as `post_logout_redirect_uri`) |
   | Public client | **off** (Outline sends a client secret) |
   | PKCE | on if offered: Outline uses it whenever PocketID's discovery document advertises `S256` |
   | Allowed user groups | `outline-users` only. An empty list would let every PocketID account in. |

3. Keep the client id and the client secret at hand for step 2. PocketID shows the secret once.
   Do not paste either into a chat or a ticket.

Every account needs an **email address** in PocketID. Outline refuses a sign-in without one.

## 2. Create the app secret

Run it on the Mac, from anywhere, with the path of the homeops checkout as the argument:

```bash
~/backups/c2/outline/make-outline-secret.sh <path to the homeops checkout>
```

- It asks for the client id and the client secret. Neither is echoed.
- It generates `secret-key`, `utils-secret`, `postgres-password` and `redis-password`, and derives
  `database-url` and `redis-url`. The Secret has eight keys.
- It writes `kubernetes/infrastructure/configs/outline-secret.yaml`, already encrypted.
- It refuses to overwrite an existing file. **Never regenerate this file once Outline has
  data.** initdb reads the Postgres password once, and `secret-key` decrypts database columns.

Check it, then tell the operator. This prints only the encryption status:

```bash
sops filestatus kubernetes/infrastructure/configs/outline-secret.yaml   # {"encrypted":true}
```

To change a value later (a rotated client secret, for example), use `sops <file>`, push, and
then restart the Outline Deployment: the pod reads the Secret only at start.

The operator lists the file in `configs/kustomization.yaml` only after this step, because a
listed but missing file breaks the whole `infra-configs` build.

## 3. First sign-in

The first account to sign in becomes the workspace **Admin**. Do this on the LAN, before the
Pangolin resource exists, and while **you are the only member of `outline-users`** in PocketID.

- [ ] In PocketID, confirm that `outline-users` has exactly one member: you.
- [ ] From a machine on the LAN, open `https://docs.proxy.sharmamohit.com`. With one sign-in method,
      Outline sends you straight to PocketID. Sign in.
- [ ] Open **Settings → Users** (`/settings/users`). The list must hold **one** row: you,
      with the badge **Admin**. Anything else: stop, and tell the operator.

Outline v1.13.0 calls the Member role **Editor** in the UI. Same role, other label.

**Where the settings are:** click the workspace name (**Outline**) at the **top left**, then
**Settings**. The account menu at the bottom left has only Profile and Preferences. The paths given
in brackets below also work when typed after `https://docs.proxy.sharmamohit.com`.

## 4. Workspace checklist

Do it right after the first sign-in, before anyone else gets an account.

**Settings → Security** (`/settings/security`):

- [ ] **Public document sharing**: off.
- [ ] **Default role**: Editor.
- [ ] **Allow users to send invites**: off (the default).
- [ ] Reload the page and read all three again: a click on the neighbouring switch is easy to miss.

**Settings → Authentication** (`/settings/authentication`):

- [ ] **Passkeys**: off. New workspaces have it on, and a passkey signs in without PocketID, so
      removing someone from `outline-users` would not lock them out.
- [ ] **Email** stays off by itself: there is no SMTP server.

**Settings → Groups** (`/settings/groups`):

- [ ] **New group…**, Name `family`, **Continue**. Skip the step that adds people.

**Collections** (the sidebar, **+** next to *Collections*, "New collection"):

- [ ] **Infrastructure**: Permission **No access**, Create. You become its manager. Nobody else is
      added except `claude-agent` (section 5).
- [ ] **Household**: Permission **No access**, Create. Open it, **Share** (top right),
      "Add or invite…", pick the group `family`, choose **Can edit**, **Invite**.
- [ ] In both, open **Share** and check that **All members** says **No access**.
- [ ] Create **one page with some text in each** collection (the **+** on the collection row,
      "New doc", then **Publish** if it is a draft). The nightly export fails while either
      collection has no page with text in it.
- [ ] Delete the collection **Welcome**, which Outline created with "Can edit" for everyone. Do it
      **after** the two above exist: while no collection is left, the next new account gets a new
      Welcome collection.

Keep the names **Infrastructure** and **Household** exactly. The export job requires both, and a
renamed collection fails it.

## 5. Agent and test accounts

Two accounts, in PocketID/LLDAP, each with its own **email address** (Outline refuses accounts
without one) and each in `outline-users`:

| Account | Outline role | Access |
|---|---|---|
| `claude-agent` | Editor | Can edit on Infrastructure and Household |
| `outline-test-family` | Editor | member of the group `family`, for section 7 |

- [ ] Create them, and add them to `outline-users`.
- [ ] Each signs in once in a **private window** (one at a time: close the window in between, or the
      PocketID session of the previous one is reused).
- [ ] **Share** on Infrastructure: add `claude-agent`, **Can edit**. The same on Household.
- [ ] **Settings → Groups → family → Add people…**: `outline-test-family`.

**Why `claude-agent` exists:** Outline's MCP server always acts as the user who signed in to it. As
the owner it would have admin rights, including deleting whole collections, and its edits would carry
the owner's name. It signs in to MCP through the browser and needs no API key.

**The nightly export has no account of its own.** A full export needs an admin, and Outline has no
service accounts, so a second account would be a second admin login to protect. The key belongs to
the owner's account and is limited by its scopes. Exports therefore show under the owner's name, and
suspending or demoting the owner's account stops them.

## 6. Adding a family member

1. In PocketID/LLDAP: create the account with an email address, and add it to `outline-users`.
2. They sign in once at `https://docs.proxy.sharmamohit.com`. Outline creates the account as
   **Editor**. Until step 3 they see no collection.
3. **Settings → Groups → family → Add people…** and pick them.
4. Check with them that the sidebar shows **Household** and not **Infrastructure**.

Give nobody a role or a collection share beyond that. Editors may create their own collections;
those start without workspace access, and they are not a path to Infrastructure.

**Removing someone:** remove them from `outline-users` **and**, in **Settings → Users**,
**⋯ → Suspend user**. Leaving the group alone only stops new sign-ins for certain. Outline re-checks older sessions with
PocketID, but whether that notices a group change is untested, and it never checks API keys against
PocketID. Suspending blocks both.

## 7. Family isolation test

Run it before the public Pangolin resource exists, and again after any change to sharing or roles.
It proves that a family account cannot reach Infrastructure. The pages "Privacy test: Infrastructure" and
"Privacy test: Household" hold the marker words `narwhalinfrastructure` and `quokkahousehold`.

**In the UI, signed in as `outline-test-family`** (private window):

- [ ] The sidebar lists **Household** and not **Infrastructure**.
- [ ] **Search** for the Infrastructure word: no results. Search for the Household word: the page is
      found. (Without the second search, an empty result proves nothing.)
- [ ] Paste the URL of an Infrastructure page: "not found", not the page.
- [ ] Edit the Household page, reload: the edit is there.

**Through the API**, with a temporary key: as `outline-test-family`, create a key named
`isolation-test` with Expiration **7 days** and no Scopes (full access for that account). Then, in an
ordinary terminal on the Mac:

```bash
~/backups/c2/outline/privacy-test.sh
```

It asks for the key and checks nine things: who the key belongs to, that Household is reachable, and
that Infrastructure is not (search, page, collection, list, workspace export). It uses the two pages
"Privacy test: …", so keep them.

- [ ] The last line starts with `PASS`. Anything else: do not publish the Pangolin resource, and tell
      the operator.
- [ ] As `outline-test-family`, **Settings → API & Access**: the **⋯** menu on `isolation-test`,
      **Revoke…**.

## 8. Backup bucket and secret

Garage has no web UI. It runs on the storage host in the container `garage` (v2.5.0), and is managed
with its CLI there, through `sudo`: `ssh mohitsharma44@192.168.11.244`.

1. Check that neither name is taken (a second key with the same name would be ambiguous), then
   create the bucket and the keys. `key create` prints the secret, so its output is discarded:

   ```bash
   sudo docker exec garage /garage bucket list
   sudo docker exec garage /garage key list
   sudo docker exec garage /garage bucket create docs-export
   sudo docker exec garage /garage key create outline-backup > /dev/null
   sudo docker exec garage /garage key create docs-export-ro > /dev/null
   sudo docker exec garage /garage bucket allow --read --write docs-export --key outline-backup
   sudo docker exec garage /garage bucket allow --read docs-export --key docs-export-ro
   sudo docker exec garage /garage bucket info docs-export
   ```

   `bucket info` must list exactly two keys: `outline-backup` with read and write, `docs-export-ro`
   with read only, and **owner** for neither.

2. The export API key. **Signed in to Outline as yourself** (the owner): **Settings → API & Access**
   (`/settings/api-and-access`), **New API key…**:

   | Field | Value |
   |---|---|
   | Name | `outline-export` |
   | Expiration | **No expiration**. The form starts at 30 days, and an expired key stops the export without warning until the 36 h alert. |
   | Scopes | the line below, exactly. **Never leave it empty:** a key without scopes can do everything the owner can. |

   ```
   /api/collections.export_all /api/fileOperations.info /api/fileOperations.redirect /api/fileOperations.delete
   ```

   The key is shown once, in the list, with a **Copy** button. It goes into the script of the next
   step and nowhere else.

3. On the Mac, in an ordinary terminal:

   ```bash
   ~/backups/c2/outline/finish-backup-keys.sh <path to the homeops checkout>
   pbcopy < /dev/null
   ```

   It asks only for the Outline API key. It fetches both Garage keys over SSH without showing them,
   writes the encrypted `configs/outline-backup-secret.yaml` (with `make-outline-backup-secret.sh`),
   saves the read-only key as the AWS profile `garage-docs-ro` for the laptop copy, and tests that
   key. The last line starts with `done:`. A part that is already done is skipped, so it can run
   again. To rotate a value in the cluster secret later, use `sops <file>`.

4. Tell the operator. The commit that lists the secret and the jobs lands only after this step.

## 9. Pangolin resource `docs` (public access)

**Gate:** section 7 passed, and the first scheduled backup succeeded. Public DNS already points
`docs.proxy.sharmamohit.com` at the VPS (wildcard), so saving this resource makes Outline public.

| Field | Value |
|---|---|
| Domain | `docs.proxy.sharmamohit.com` |
| Auth / SSO | **on** (Pangolin asks for a PocketID sign-in before Outline is reached) |
| Who may pass | start with **only yourself**. Add each family member when they join. |
| Rules, share links, PIN, password | none. Each would be a way around the sign-in. |
| Target | site `homelab-k8s` (blueprint id `old-fashioned-aztec-mouse`), method `https`, host `envoy-home.envoy-gateway-system.svc.cluster.local`, port `443` |
| **TLS server name** | `docs.proxy.sharmamohit.com` |
| Healthcheck | host `envoy-home.envoy-gateway-system.svc.cluster.local`, port 443, https, path `/_health`, header `Host: docs.proxy.sharmamohit.com`, **its own TLS Server Name `docs.proxy.sharmamohit.com`**, expect 200, interval 30 s, unhealthy 10 s, timeout 5 s, healthy threshold 2, unhealthy threshold 3 |

- [ ] Save, then open the resource again and check that the healthcheck host is still there. A first
      save has lost it before.
- [ ] The healthcheck dialog has a **TLS Server Name** of its own, separate from the resource's. newt
      uses it, not the Host header, as the TLS name. Left empty, newt sends the internal service name,
      Envoy has no listener for it and resets the connection, and the target shows unhealthy
      (`connection reset by peer` in the newt log).
- [ ] Tell the operator, who checks from outside that an anonymous request never reaches Outline.
- [ ] Phone on **cellular**: Pangolin's sign-in appears first, then Outline. Edit a page, and check on
      a second device that the change appears live.

Claude Code reaches Outline over the LAN. From outside, Pangolin's sign-in blocks MCP: use the LAN or
the VPN.