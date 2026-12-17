# Private InvoiceShelf pilot

Open [InvoiceShelf](https://invoices.sharmamohit.com) from the client LAN
(192.168.10.0/24). UniFi resolves the host to eg-home at 192.168.11.91.
Flux manages the HTTPS route and source restriction in
[the gateway configuration](../../infrastructure/gateway/invoices-route.yaml).
Argo CD manages the ClusterIP Service and application. Keep this alpha pilot
off public routes. The client must trust the gateway certificate.

## Operation

- The startup check requires an installed SQLite database. If it fails,
  check that the original claim and storage subpath are mounted. Restore an
  existing installation from backup. For a fresh install, complete setup in
  isolation before attaching the Service.
- Nginx accepts HTTP on 8080 from the pod network and loopback. PHP-FPM
  stays on loopback. The cluster does not enforce NetworkPolicy. Other
  pods have direct access to backend HTTP. Preserve application authentication.
- Scheduling is disabled. The default mailer is in memory, and the Sendmail
  command fails locally if selected by the wizard. Keep alternate SMTP and
  API providers unconfigured. The pilot has no outbound network isolation.
- MCP uses the same origin at `/mcp`. Enable it with
  `kubectl -n invoiceshelf-pilot exec deployment/invoiceshelf -- php artisan mcp:enable --no-interaction`.
  Use a separate user per issuer with only `view-invoice` and `create-invoice`.
  Restrict OAuth clients to that company. Revoke unused grants in the app.
  Keep credentials and customer data out of Git.
- SQLite, generated keys and modules share a retained Ceph claim. Keep one
  replica and the Recreate strategy. The claim survives Argo CD pruning and
  application removal. Retention does not provide a backup.

## Checks after rollout

Check that `kubectl -n invoiceshelf-pilot get httproute,securitypolicy,svc,pod`
shows the expected resources. Verify that the route has Accepted and
ResolvedRefs, the policy is Accepted, and HTTP redirects to HTTPS. The login
page should use secure cookies and the installer should redirect to sign-in.
The OAuth discovery URL is `/.well-known/oauth-authorization-server`.
