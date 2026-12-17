# Private InvoiceShelf trial

This is a single-replica alpha evaluation. Use synthetic data only. The
installer is available to anyone who can port-forward to the pod. Keep it
off shared routes and restrict Kubernetes access to the namespace.

```sh
kubectl -n invoiceshelf-pilot port-forward --address 127.0.0.1 deployment/invoiceshelf 8090:8080
```

Open [the local app](http://localhost:8090) on the same machine. Keep this
hostname and port for session cookies and OAuth redirects. Stop the forward
with Ctrl+C when finished.

The image starts nginx and PHP-FPM on pod loopback. After image upgrades,
check both listeners with `kubectl -n invoiceshelf-pilot exec deployment/invoiceshelf -- netstat -lnt`.
Expect only 127.0.0.1 on ports 8080 and 9000. There is no Service or ingress.
Scheduling is disabled and the default mail transport is in memory.

SQLite, generated keys and modules share a retained Ceph claim. Use the
Recreate strategy to keep a single writer. The claim survives Argo CD
pruning and application removal. Retention does not provide a backup.
For disposable tests use a separate namespace and a disposable storage class.
