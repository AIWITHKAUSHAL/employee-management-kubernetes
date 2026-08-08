# Kubernetes Deployment

Deploys the Dockerized Employee Management API onto Minikube or Docker Desktop
Kubernetes: `Namespace`, `ConfigMap`, `Secret`, `PersistentVolumeClaim`,
`Deployment`, `Service`, `Ingress`, and a bonus `HorizontalPodAutoscaler` —
then demonstrates scaling, a rolling update, and a rollback.

All manifests live in `k8s/`, numbered in apply order.

---

## 0. Prerequisites

Pick one cluster:

| | Minikube | Docker Desktop |
|---|---|---|
| Install | `brew install minikube` / [minikube.sigs.k8s.io](https://minikube.sigs.k8s.io/docs/start/) | Enable Kubernetes in Docker Desktop settings |
| Start | `minikube start` | Already running once enabled |
| Ingress controller | `minikube addons enable ingress` | `kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/cloud/deploy.yaml` |
| Metrics (for HPA) | `minikube addons enable metrics-server` | `kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml` |
| Image visibility | `eval $(minikube docker-env)` before `docker build` | Shares the host Docker daemon already — nothing to do |

Confirm the cluster is up:

```bash
kubectl cluster-info
kubectl get nodes
```

---

## 1. Build the image where the cluster can see it

This is the step people trip on most. `kubectl` pulls images the way Docker
does — by name and tag, from wherever `imagePullPolicy` says to look. A locally
built image is invisible to the cluster **unless the cluster's own Docker
daemon built it**.

```bash
# Minikube: point your shell's docker CLI at minikube's internal daemon first
eval $(minikube docker-env)

# Docker Desktop: no extra step — it's already the same daemon

docker build -t employee-management-api:1.0.0 .
```

`imagePullPolicy: IfNotPresent` in the Deployment (see below) then finds this
image locally and never attempts a registry pull.

---

## 2. Apply everything

```bash
kubectl apply -k k8s/                                   # via kustomization.yaml
# or, equivalently, one file at a time in order:
kubectl apply -f k8s/00-namespace.yaml
kubectl apply -f k8s/01-configmap.yaml
kubectl apply -f k8s/02-secret.yaml
kubectl apply -f k8s/03-pvc.yaml
kubectl apply -f k8s/04-service.yaml
kubectl apply -f k8s/05-deployment.yaml
kubectl apply -f k8s/06-ingress.yaml
kubectl apply -f k8s/07-hpa.yaml

kubectl rollout status deployment/employee-api -n employee-api
kubectl get all,configmap,secret,pvc,ingress -n employee-api
```

Or just `./k8s/deploy.sh` / `make k8s-apply`, which do the same thing narrated.

**Order matters conceptually, not to `kubectl`.** The Namespace has to exist
before anything that lives in it, and the PVC before a pod tries to mount it —
`kubectl apply -k` resolves this automatically; the `00-`, `01-`, `02-` file
prefixes just make `kubectl apply -f k8s/` (no `-k`) apply in the same safe
order.

---

## 3. Explaining every YAML file

### `00-namespace.yaml` — isolation boundary

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: employee-api
```

Everything else declares `namespace: employee-api`. One namespace groups every
object for this app, so `kubectl get all -n employee-api` shows exactly this
app and nothing from any other workload on the cluster, and `kubectl delete
namespace employee-api` tears the whole thing down in one command.

### `01-configmap.yaml` — non-secret configuration

```yaml
data:
  DATABASE_URL: "sqlite:////data/employees.db"
  ACCESS_TOKEN_EXPIRE_MINUTES: "15"
  ...
```

Every key becomes an environment variable inside the container (via `envFrom`
in the Deployment). **Every key name matches a field in
`app/core/config.py`'s `Settings` class exactly** — `pydantic-settings` reads
environment variables by field name automatically, so there is no separate
mapping file to keep in sync.

`ConfigMap` values are plaintext in `kubectl get configmap -o yaml` — that is
by design. It's for configuration that is fine to see: URLs, feature flags,
timeouts. It is not for credentials.

### `02-secret.yaml` — credentials

```yaml
type: Opaque
data:
  SECRET_KEY: aC1sa250eWdybDBz...
  FIRST_ADMIN_PASSWORD: QWRtaW5AMTIzNDU=
```

**`data` values are base64, not encrypted.** `echo aC1sa250... | base64 -d`
reveals `SECRET_KEY` in one command — anyone who can `kubectl get secret` has
the plaintext. What separates a `Secret` from a `ConfigMap` is not
unreadability, it's that:

- the API server *can* encrypt Secrets at rest (a cluster-admin setting,
  [EncryptionConfiguration](https://kubernetes.io/docs/tasks/administer-cluster/encrypt-data/)),
  ConfigMaps never are;
- RBAC can grant `configmaps` read access without granting `secrets` read
  access — two different resource types, two different permission grants;
- tooling (like `kubectl get -o yaml`, or a dashboard) can choose to redact
  Secret values by convention, the way ConfigMaps aren't.

`SECRET_KEY` signs and verifies every JWT (`app/core/security.py`). Anyone with
this value can forge an admin token. Rotating it invalidates every existing
session at once — every previously issued token fails signature verification.

**The file checked into this repo is a template with an obviously fake
password, so it's safe to commit — production values should never be.** The
better pattern, shown in the file's own comments:

```bash
kubectl create secret generic employee-api-secret \
  --namespace employee-api \
  --from-literal=SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')" \
  --from-literal=FIRST_ADMIN_PASSWORD='a-real-password'
```

— run once, by a human, never committed anywhere.

### `03-pvc.yaml` — persistent storage

```yaml
accessModes:
  - ReadWriteOnce
resources:
  requests:
    storage: 1Gi
```

Without this, the SQLite file lives in the container's writable layer — gone
the instant the pod restarts, rescheduled, or replaced during a rolling
update. The PVC is a claim for storage that outlives any single pod; the
Deployment mounts it at `/data`, matching `DATABASE_URL=sqlite:////data/employees.db`.

`ReadWriteOnce` means one *node* can mount it read-write at a time (not one
*pod* — multiple pods on the same node can still mount the same RWO volume,
which is exactly the multi-replica case here, since Minikube and Docker
Desktop are single-node clusters).

**Read this before scaling past 1 replica.** SQLite is a single file with OS-
level locking, not a network database — multiple pods writing to the same
mounted file concurrently risk `database is locked` errors under real write
contention. The scaling and rolling-update demos below prove the Kubernetes
mechanics (traffic balances across pods, zero-downtime pod replacement) safely
because the demo traffic is light. For genuine concurrent-write safety at
scale, point `DATABASE_URL` at Postgres instead — already stubbed in
`docker-compose.yml` — because that's a database problem, not a Kubernetes
problem, and Kubernetes can't fix it for you.

`storageClassName` is deliberately omitted, so Kubernetes uses the cluster's
default `StorageClass` (`standard` on both Minikube and Docker Desktop) — the
manifest needs no edits to run on either.

### `05-deployment.yaml` — the workload itself

The largest file, so in pieces:

**Replica count & rolling update strategy**

```yaml
replicas: 2
strategy:
  type: RollingUpdate
  rollingUpdate:
    maxSurge: 1
    maxUnavailable: 0
```

`maxUnavailable: 0` means the rollout never drops below 2 *ready* pods —
zero-downtime by construction. `maxSurge: 1` allows one extra pod (3 total,
briefly) while the new version comes up before an old one is removed. This is
what makes the rolling-update demo below show zero dropped requests.

**Config injection**

```yaml
envFrom:
  - configMapRef: { name: employee-api-config }
  - secretRef: { name: employee-api-secret }
```

Every key from both objects becomes an environment variable in one shot — no
per-variable `env:` list to maintain as `Settings` grows.

**Probes — the three matter for different reasons**

```yaml
livenessProbe:
  httpGet: { path: /api/v1/health, port: 8000 }
readinessProbe:
  httpGet: { path: /api/v1/health/ready, port: 8000 }
startupProbe:
  httpGet: { path: /api/v1/health, port: 8000 }
  failureThreshold: 15
```

- **Liveness** asks "is the process alive?" A failure *kills and restarts* the
  container. It hits the plain `/health` route
  (`app/api/v1/endpoints/health.py`), which does no database work — if a slow
  database made liveness fail, Kubernetes would restart a perfectly healthy
  process in a fruitless loop.
- **Readiness** asks "can this pod take traffic *right now*?" A failure pulls
  the pod out of the Service's endpoint list **without restarting it**. It
  hits `/health/ready`, which does ping the database — exactly the signal
  that should stop traffic without killing the container.
- **Startup** exists because seeding 25 employees plus a bootstrap admin on
  first boot can take longer than a steady-state readiness check should
  tolerate. It suppresses the other two probes until it succeeds once, with
  its own generous budget (~32 seconds here) — so a slow first boot is never
  mistaken for a crash.

**Security context**

```yaml
securityContext:      # pod-level
  runAsNonRoot: true
  runAsUser: 1000
  fsGroup: 1000
```

`runAsUser: 1000` matches the `appuser` the Dockerfile already creates — the
container never runs as root inside Kubernetes either. `fsGroup: 1000` is what
makes the PVC actually usable: without it, the volume mounts owned by `root`
and the non-root container can't write `employees.db` to it. Kubernetes chowns
the mount to this group automatically on attach.

**Resources**

```yaml
resources:
  requests: { cpu: 100m, memory: 128Mi }
  limits:   { cpu: 500m, memory: 256Mi }
```

`requests` is what the scheduler reserves — a guarantee. `limits` is the
ceiling — CPU is throttled past it, memory gets the container OOM-killed. This
is also what the HPA's `averageUtilization: 70` measures *against* — 70% of
the 500m limit.

### `04-service.yaml` — a stable address for a moving target

```yaml
type: ClusterIP
selector: { app: employee-api }
ports:
  - port: 80
    targetPort: 8000
```

Pods are disposable — every restart or rescheduling gives a pod a new IP. The
Service is not: it's a stable DNS name (`employee-api.employee-api.svc.cluster.local`)
and virtual IP that load-balances across every pod currently matching
`selector`, updated automatically as pods come and go. `ClusterIP` keeps it
internal-only; the Ingress is the deliberate, single point of external entry.

### `06-ingress.yaml` — external entry point

```yaml
ingressClassName: nginx
rules:
  - host: employee-api.local
    http:
      paths:
        - path: /
          backend: { service: { name: employee-api, port: { number: 80 } } }
```

Routes `http://employee-api.local/*` from outside the cluster to the
`employee-api` Service on port 80, which forwards to whichever pod is ready.
Needs an Ingress controller running in the cluster first (nginx here — see
Prerequisites) — the Ingress object is just a routing rule; the controller is
what actually implements it.

### `07-hpa.yaml` — bonus: scale automatically

```yaml
minReplicas: 2
maxReplicas: 5
metrics:
  - resource: { name: cpu, target: { averageUtilization: 70 } }
```

Watches average CPU across the Deployment's pods and adjusts `replicas`
between 2 and 5 to keep it near 70%. Requires `metrics-server` (see
Prerequisites) — without it the HPA exists but reports `<unknown>` for current
CPU forever, which is a common first-run confusion worth showing on camera.

---

## 4. Live demo: scaling

**Manual scaling** — the direct, always-works method:

```bash
kubectl get pods -n employee-api -w &     # watch pods appear in real time

kubectl scale deployment/employee-api -n employee-api --replicas=4
kubectl get pods -n employee-api -o wide  # 4 pods, spread as the scheduler sees fit

curl http://employee-api.local/api/v1/health   # repeat a few times -
                                                # the Service balances across all 4
```

**Automatic scaling via the HPA** — generate load and watch it react:

```bash
kubectl get hpa -n employee-api -w &

kubectl run load-generator --rm -it --restart=Never --image=busybox -- \
  /bin/sh -c "while true; do wget -q -O- http://employee-api.employee-api.svc.cluster.local/api/v1/employees; done"
```

Watch `TARGETS` climb past 70% in the `kubectl get hpa -w` output, then
`REPLICAS` climb toward `maxReplicas: 5`. Kill the load generator
(`Ctrl+C`, then `kubectl delete pod load-generator -n employee-api` if it
didn't clean itself up) and watch it scale back down after the
120-second `stabilizationWindowSeconds`.

Scale back down manually for the rest of the demo:

```bash
kubectl scale deployment/employee-api -n employee-api --replicas=2
```

---

## 5. Live demo: rolling update

Bump the app version so the new image is visibly different on camera:

```bash
# 1. Make a visible change - e.g. edit DESCRIPTION or VERSION in app/main.py / config.py
# 2. Build a new tag
docker build -t employee-management-api:1.1.0 .

# 3. Watch pods in one terminal
kubectl get pods -n employee-api -w

# 4. Trigger the rollout in another
kubectl set image deployment/employee-api \
  employee-api=employee-management-api:1.1.0 -n employee-api

kubectl rollout status deployment/employee-api -n employee-api
```

What to narrate while `kubectl get pods -w` scrolls: a new pod appears
(`maxSurge: 1` — briefly 3 pods total), becomes `Running` then `Ready` (passes
its startup + readiness probes), *then and only then* an old pod terminates.
Repeat until all old pods are replaced. `maxUnavailable: 0` is why the
Service's `curl` never returns an error mid-rollout — worth running a `curl`
loop in a third terminal to prove it live:

```bash
while true; do curl -s -o /dev/null -w "%{http_code} " http://employee-api.local/api/v1/health; sleep 0.3; done
```

Check the rollout history:

```bash
kubectl rollout history deployment/employee-api -n employee-api
```

---

## 6. Live demo: rollback

Simulate a bad deploy, then undo it:

```bash
# A deliberately broken image tag - simulates shipping something bad
kubectl set image deployment/employee-api \
  employee-api=employee-management-api:broken -n employee-api

kubectl rollout status deployment/employee-api -n employee-api --timeout=30s
# ^ times out / reports pods failing - ImagePullBackOff or CrashLoopBackOff

kubectl get pods -n employee-api   # show the broken pods on camera

# Roll back to the previous working revision
kubectl rollout undo deployment/employee-api -n employee-api
kubectl rollout status deployment/employee-api -n employee-api

# Or roll back to a specific numbered revision
kubectl rollout history deployment/employee-api -n employee-api
kubectl rollout undo deployment/employee-api -n employee-api --to-revision=2
```

**Why rollback works at all**: `RollingUpdate` doesn't delete the old
`ReplicaSet` when it scales it to zero — it keeps it around (`revisionHistoryLimit`,
default 10) specifically so `rollout undo` has something to scale back up to.
`kubectl rollout undo` is itself just another rolling update, running in
reverse, with the same `maxSurge`/`maxUnavailable` safety.

---

## 7. Verifying the app end-to-end

```bash
# If not using the Ingress (or the controller isn't set up), port-forward directly:
kubectl port-forward -n employee-api svc/employee-api 8000:80

# Otherwise, via Ingress (add the host once):
echo "$(minikube ip)  employee-api.local" | sudo tee -a /etc/hosts   # Minikube
# Docker Desktop: 127.0.0.1  employee-api.local

open http://employee-api.local/docs
```

Log in with the bootstrap admin from `01-configmap.yaml` / `02-secret.yaml`
(`admin@example.com` / whatever `FIRST_ADMIN_PASSWORD` decodes to) and run
through the same Swagger flow from the earlier videos — it's the identical
API, just now running as multiple replicas behind a Service instead of one
`docker run`.

---

## 8. Tear down

```bash
kubectl delete -k k8s/
# or: kubectl delete namespace employee-api    # removes everything in one shot,
#                                               # including the PVC and its data
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ImagePullBackOff` | Image built outside the cluster's Docker daemon | `eval $(minikube docker-env)` (Minikube only) before `docker build`, or switch `imagePullPolicy` if genuinely pulling from a registry |
| Readiness never turns green | `/health/ready` failing — DB unreachable | `kubectl describe pod -n employee-api <pod>` → check probe failure messages; `kubectl logs` for the DB error |
| `CrashLoopBackOff` right after apply | Missing env var, or PVC permission error | `kubectl logs -n employee-api <pod> --previous`; check `fsGroup` matches the Dockerfile's `appuser` uid |
| HPA shows `<unknown>` under `TARGETS` | `metrics-server` not installed | `minikube addons enable metrics-server` (or the Docker Desktop equivalent), wait ~1 minute |
| `employee-api.local` doesn't resolve | Host entry missing, or no Ingress controller | Add the `/etc/hosts` line above; confirm `kubectl get pods -n ingress-nginx` shows a running controller |
| PVC stuck `Pending` | No default `StorageClass` on the cluster | `kubectl get storageclass` — Minikube and Docker Desktop both ship one by default; a from-scratch cluster (e.g. kubeadm) may not |
