# Interview explainer

Everything in this repository, one file at a time: what it does, why it is there,
and the question you will most likely be asked about it with an answer you can say
out loud. Read this before the interview, not the README.

---

## The 60 second version (say this if they ask "walk me through it")

> The Wisecow app is a bash script that serves a cowsay quote on port 4499. I
> containerised it with a Dockerfile that installs cowsay, fortune and netcat on a
> small Debian image and runs it as a non-root user. Kubernetes runs two copies of
> that image in a Deployment, a Service gives them one stable name, and an Ingress
> puts it behind nginx on the hostname wisecow.local with a TLS certificate in a
> Secret. Every push to GitHub builds the image and pushes it to GitHub Container
> Registry with the commit SHA as the tag, and a second workflow picks up that exact
> tag and rolls it out to the cluster with kubectl set image. For the second
> problem statement I wrote a system health monitor for CPU, memory, disk and
> processes with configurable thresholds, and an application health checker that
> decides up or down from the HTTP status code.

---

## Problem statement 1

### `wisecow.sh` (the app)

**What it does.** Listens on port 4499 with netcat. For each request it reads one
line, picks a quote with `fortune`, and writes a fixed `HTTP/1.1 200` response
containing `cowsay` output.

**Why it is there.** It is the application under test, copied unmodified from the
upstream repository. I did not change the app; the task was to deploy it.

**They will ask:** "Why did you not rewrite the app in Python or Go?"

**Answer:** The task was to containerise and deploy the given application, not to
rewrite it. Keeping it untouched also means the Dockerfile has to deal with a real
constraint: the app shells out to three system tools, so the image has to provide
them.

### `Dockerfile`

**What it does.** Starts from `debian:bookworm-slim`, installs `cowsay`,
`fortune-mod` and `netcat-openbsd`, adds `/usr/games` to PATH, creates a non-root
user, copies the script, and runs it on port 4499.

**Why it is there.** It is the container image, the first requirement of the brief.

**They will ask:** "Why `debian:bookworm-slim` and not Alpine or Ubuntu?"

**Answer:** The app needs `cowsay`, `fortune` and netcat as real binaries. Debian
packages all three properly; Alpine's `fortune` support is patchy, and a full
`ubuntu` image is about ten times larger. `slim` gives me the packages without the
rest of the base system.

**They will ask:** "What is the `ENV PATH` line for?" (very likely, it is the
non-obvious line in the file)

**Answer:** Debian installs `cowsay` and `fortune` into `/usr/games`, which is not
on the PATH inside a container. Without that line the script's own prerequisite
check fails and the container exits saying "Install prerequisites." even though the
tools are installed. I found it by running the image.

**They will ask:** "Why a non-root user?"

**Answer:** So a bug in the app cannot write to the filesystem as root, and so the
container matches a pod security policy. I used the numeric uid `10001` in both the
Dockerfile and the Deployment so the two always agree, and the app user owns `/app`
because the script creates a FIFO file there at startup.

**They will ask:** "Why not a multi-stage build?"

**Answer:** There is nothing to compile. Multi-stage pays off when you build
binaries or install build toolchains that you do not want in the final image; here
the runtime needs exactly the packages I install. Adding a stage would be noise.

**They will ask:** "Why no `HEALTHCHECK` in the Dockerfile?"

**Answer:** Health is checked by Kubernetes instead, with `httpGet` probes, which
is where it matters for a cluster. A Docker `HEALTHCHECK` would need `curl` or
`wget` in the image just to make one request.

### `.dockerignore`

**What it does.** Keeps `.git`, the manifests, the workflows, the docs and the
scripts out of the build context.

**Why it is there.** A smaller context builds faster, and it stops repo noise from
ending up in the image. The Dockerfile only needs `wisecow.sh`.

**They will ask:** "Why is this needed if the Dockerfile only copies one file?"

**Answer:** Because the build context is still uploaded to the builder. Excluding
`.git` alone can cut seconds off every build, and it is a habit that matters much
more in a bigger repository.

### `k8s/00-namespace.yaml`

**What it does.** Creates a namespace called `wisecow`.

**Why it is there.** It groups the app's objects, avoids name clashes with other
things in the cluster, and makes cleanup one command: `kubectl delete namespace wisecow`.

**They will ask:** "Why number the files 00, 10, 20, 30?"

**Answer:** `kubectl apply -f k8s/` applies files in filename order, and the
namespace has to exist before anything inside it. The numbering makes that
dependency visible instead of accidental.

### `k8s/10-deployment.yaml`

**What it does.** Runs two pods of the Wisecow image, with resource requests and
limits, readiness and liveness probes, a non-root security context, and a rolling
update strategy that starts a new pod before stopping an old one.

**Why it is there.** A Deployment is what keeps the app running: it replaces failed
pods and performs the zero-downtime rollout that CD depends on.

**They will ask:** "Why two replicas?"

**Answer:** So the app stays up during a rolling update and survives one pod dying.
It also proves the Service is actually load balancing. One replica would work, but
it would make the rollout take the app offline.

**They will ask:** "What is the difference between the readiness and liveness probe?"

**Answer:** Readiness asks "should this pod get traffic?" and a failure only removes
it from the Service. Liveness asks "is this pod still alive?" and repeated failures
make Kubernetes restart the container. Readiness protects users from a bad pod;
liveness repairs a stuck one.

**They will ask:** "Why `maxUnavailable: 0` and `maxSurge: 1`?"

**Answer:** With zero unavailable, Kubernetes must start the new pod before it stops
an old one, so capacity never drops during a deploy. The cost is that it needs room
for one extra pod.

**They will ask:** "Why are the resource requests so small?"

**Answer:** The app is a netcat loop, it idles at almost nothing. Requests are what
the scheduler reserves, limits are the ceiling. Setting them at all matters more
than the exact numbers: without them one runaway pod can starve the node.

**They will ask:** "Why `imagePullPolicy: Always`?"

**Answer:** The manifest tracks the moving `latest` tag, so the node must check the
registry instead of trusting a cached copy. When CD deploys an immutable `sha-...`
tag the policy matters less, but `Always` is the safe default for a tag that can
change.

**They will ask:** "Why is `readOnlyRootFilesystem` false?"

**Answer:** The app creates a FIFO file in its working directory at startup, so the
filesystem has to be writable. The clean fix would be an `emptyDir` volume mounted
at `/app` and then the flag can be true; I left it false and said why in a comment
rather than leaving a setting that looks secure and breaks the app.

### `k8s/20-service.yaml`

**What it does.** A ClusterIP Service called `wisecow` on port 80 that forwards to
port 4499 on any pod with the label `app: wisecow`.

**Why it is there.** Pods are disposable and their IPs change. The Service gives the
app one stable DNS name inside the cluster, which is what the Ingress points at.

**They will ask:** "Why ClusterIP and not NodePort or LoadBalancer?"

**Answer:** Because the Ingress is the front door. ClusterIP keeps the app
unreachable from outside except through the Ingress, which is the only place TLS is
terminated. NodePort would open an extra hole, and LoadBalancer asks the cloud for
a billable load balancer per service.

**They will ask:** "How does the Service know which pods to send traffic to?"

**Answer:** By label selector. `selector: app: wisecow` matches the pod template
labels in the Deployment, so any pod with that label and a ready readiness probe
gets traffic.

**They will ask:** "What is the difference between `port` and `targetPort`?"

**Answer:** `port` is what callers use on the Service; `targetPort` is the port the
container listens on. I named the container port `http` and used the name as
`targetPort`, so changing the number in the Deployment does not break the Service.

### `k8s/30-ingress.yaml`

**What it does.** Routes `http://wisecow.local` and `https://wisecow.local` to the
Service, redirects HTTP to HTTPS, and tells the ingress controller to use the
certificate in the `wisecow-tls` Secret.

**Why it is there.** This is how the app is exposed outside the cluster, and where
TLS is configured.

**They will ask:** "What is the difference between an Ingress and a Service?"

**Answer:** A Service is layer 4, inside the cluster. An Ingress is layer 7: it
routes by hostname and path, terminates TLS, and lets one IP front many apps. The
Ingress still points at a Service; it does not replace it.

**They will ask:** "What is `pathType: Prefix`?"

**Answer:** It matches `/` and everything under it, so every path goes to the app.
The other options are `Exact`, for one path only, and `ImplementationSpecific`,
which leaves it to the controller.

**They will ask:** "Where does the certificate come from?"

**Answer:** From the Secret named in `spec.tls`. With the self-signed script I
create that Secret myself; with cert-manager the annotation at the top of this file
makes cert-manager create and renew it. The Ingress file does not change between
the two, which is the point of the annotation.

### `tls/make-selfsigned-cert.sh`

**What it does.** Generates a self-signed certificate for `wisecow.local` with
openssl, puts the certificate and key into a Kubernetes TLS Secret, and updates it
if it already exists.

**Why it is there.** A local cluster has no public domain, so no certificate
authority will issue a certificate for it. This gives real HTTPS encryption with
the only thing available locally.

**They will ask:** "Why not Let's Encrypt?"

**Answer:** Let's Encrypt has to verify you control the domain, over HTTP or DNS,
from the internet. A minikube cluster on a laptop has no public address, so the
challenge cannot succeed. I included the Let's Encrypt ClusterIssuer as an optional
file for a real domain.

**They will ask:** "Why generate the certificate into a temp directory?"

**Answer:** So the private key is never written into the repository. The script
deletes it on exit, and `.gitignore` also blocks `*.key` and `*.pem` in case
something lands there anyway.

**They will ask:** "Why `kubectl create ... --dry-run=client | kubectl apply -f -`?"

**Answer:** `kubectl create secret` fails if the Secret exists, so the script would
break on a second run. Generating the YAML locally and applying it makes the script
idempotent: create the first time, update after that.

### `k8s/optional/40-selfsigned-clusterissuer.yaml`

**What it does.** Defines a cert-manager `ClusterIssuer` called
`wisecow-selfsigned` that signs certificates with a self-signed key.

**Why it is there.** It is the alternative TLS path: cert-manager then creates,
stores and renews the certificate for you, which is how a real cluster handles TLS.

**They will ask:** "What does cert-manager actually do?"

**Answer:** It is an operator that watches Certificate and Ingress objects, requests
or generates certificates, writes them into Secrets, and renews them before they
expire. Without it, renewing a certificate by hand is a calendar reminder that
someone will eventually miss.

**They will ask:** "What is the difference between an Issuer and a ClusterIssuer?"

**Answer:** An `Issuer` only works in its own namespace; a `ClusterIssuer` can issue
for any namespace. I used ClusterIssuer so the issuer can live outside the app's
namespace and still serve it.

**They will ask:** "Is a self-signed certificate actually secure?"

**Answer:** The traffic is encrypted, but nothing proves the server is who it claims
to be, so browsers warn. It is right for a local demo and wrong for production,
where you need a certificate from a trusted authority.

### `.github/workflows/ci-build-push.yaml`

**What it does.** On every push, builds the image and pushes it to GHCR with two
tags: `sha-<full commit sha>` and `latest` on the default branch.

**Why it is there.** Requirement 2 of the brief: a new image whenever the code
changes.

**They will ask:** "How does it log in to the registry without a password stored in
the repo?"

**Answer:** GitHub creates a short-lived token called `GITHUB_TOKEN` for every
workflow run. With `permissions: packages: write` it can push to this repository's
packages, and it expires when the job ends. No personal access token is needed and
nothing secret is stored.

**They will ask:** "Why push two tags?"

**Answer:** `sha-<commit>` is immutable and identifies exactly which code is in the
image, so a deployment can be traced to a commit and rolled back precisely.
`latest` is a convenience pointer for humans and for the manifest's default. CD
always deploys the `sha-` tag, never `latest`.

**They will ask:** "What is the lowercase step for?"

**Answer:** GHCR rejects uppercase image names, and `github.repository` keeps the
case of the username. `${GITHUB_REPOSITORY,,}` lowercases it in bash. Without that
step the push fails for anyone with a capital letter in their GitHub username.

**They will ask:** "What does `cache-from: type=gha` do?"

**Answer:** It stores Docker layer cache in GitHub Actions cache, so the apt layer
is not rebuilt on every run. First build takes a couple of minutes; later ones take
seconds as long as the Dockerfile has not changed.

### `.github/workflows/cd-deploy.yaml`

**What it does.** Runs when the CI workflow completes on `main`, takes the exact
`sha-` tag CI built, applies the manifests, sets that image on the Deployment and
waits for the rollout.

**Why it is there.** The challenge goal: continuous deployment after a successful
build.

**They will ask:** "Why trigger on `workflow_run` instead of on push?"

**Answer:** Because the deploy must happen after the image exists, not at the same
time as the build. `workflow_run` fires when CI finishes, and I check
`conclusion == 'success'` so a failed build never deploys.

**They will ask:** "How does it know which commit to deploy?"

**Answer:** `github.event.workflow_run.head_sha` is the commit CI built. I use that
rather than `github.sha`, because on a `workflow_run` event `github.sha` is the
current tip of the default branch, which can already be a newer commit.

**They will ask:** "How does it reach the cluster?"

**Answer:** It writes the kubeconfig from the `KUBE_CONFIG` secret into
`~/.kube/config` and uses normal kubectl. Which means the runner has to be able to
reach the cluster's API server, and a GitHub-hosted runner cannot reach a minikube
on my laptop. In a real setup you either use a self-hosted runner on the same
machine or a cluster with a public endpoint. I documented both instead of pretending
the local case works.

**They will ask:** "Why `kubectl set image` instead of `kubectl apply` alone?"

**Answer:** `apply` would put the manifest's `latest` tag back, which is not the
image that was just built. `set image` pins the exact `sha-` tag, then
`rollout status` makes the job fail if the new pods do not become healthy, so a bad
deploy is visible in Actions instead of silently sitting there.

**They will ask:** "Why apply the manifests in the CD job at all?"

**Answer:** So the first deploy works on an empty cluster and manifest changes get
applied, not just image changes. The image is corrected right after.

**They will ask:** "How would you roll back?"

**Answer:** `kubectl -n wisecow rollout undo deployment/wisecow` returns to the
previous ReplicaSet, and every image tag is a commit SHA, so re-running the deploy
with an older SHA is also exact.

### `.gitignore`

**What it does.** Blocks keys, kubeconfigs, `.env` files, logs and editor noise.

**Why it is there.** The most likely accident in this project is committing a
kubeconfig or a private key.

**They will ask:** "What would you do if a secret was already committed?"

**Answer:** Rotate the credential first, because it is public the moment it is
pushed, then remove it from history with `git filter-repo` or GitHub's secret
scanning tools. Deleting the file in a new commit is not enough.

---

## Problem statement 2

### `scripts/system_health_monitor.py`

**What it does.** Reads CPU usage, memory usage, disk usage and the process count,
compares each against a threshold, prints a table, marks breaches as `ALERT`, writes
the report to a log file if asked, and exits `1` when anything breached.

**Why it is there.** Objective 1 of the second problem statement.

**They will ask:** "How do you measure CPU usage without installing anything?"

**Answer:** Two readings of the first line of `/proc/stat`, one second apart. The
line has cumulative CPU ticks, so usage is the busy ticks between the two samples
divided by the total ticks. A single reading only tells you the average since boot.

**They will ask:** "How do you calculate memory usage?"

**Answer:** `MemTotal - MemAvailable` from `/proc/meminfo`. `MemAvailable` is the
kernel's estimate of memory a new process could use without swapping, which is more
honest than counting only free pages, since Linux deliberately uses spare RAM for
cache.

**They will ask:** "How do you count processes?"

**Answer:** Every running process has a directory named after its pid in `/proc`, so
counting the numeric entries is a cheap count without spawning `ps`.

**They will ask:** "Why the exit code?"

**Answer:** So a scheduler can react. `0` is healthy and `1` means an alert, which
lets cron mail you, or a CI job or systemd unit treat it as a failure. A script that
only prints is invisible to automation.

**They will ask:** "What is missing before you would run this in production?"

**Answer:** Push the alert somewhere a human sees it (email, Slack, PagerDuty)
instead of a log file, add per-core CPU and inode checks, use a real monitoring
agent like node_exporter with Prometheus, and alert on trends rather than a single
sample. I would also add hysteresis so a metric hovering at the threshold does not
flap.

### `scripts/app_health_checker.py`

**What it does.** Sends an HTTP GET to one or more URLs, retries a set number of
times, and reports each URL as `UP` or `DOWN` with the status code, the response
time and the reason for a failure. Exit code `1` if any URL is down.

**Why it is there.** Objective 4: decide whether an application is functioning, from
its HTTP status code.

**They will ask:** "What counts as down?"

**Answer:** Anything other than an expected status code: a 4xx or 5xx response, a
refused connection, a DNS failure, or a timeout. A 500 is the interesting case: the
server answered, so the port is open, but the app is not working, which is exactly
why checking the port alone is not enough.

**They will ask:** "Why retries?"

**Answer:** To avoid alerting on one dropped packet or one slow response. Two
attempts with a short gap filters most noise; the output shows how many attempts it
took, so you can see a flaky endpoint.

**They will ask:** "Why the `--insecure` flag?"

**Answer:** Because the HTTPS endpoint in this project uses a self-signed
certificate, so certificate verification fails by design. `--insecure` skips
verification for that local case; against a real endpoint you leave it off, since a
certificate error is a genuine outage signal.

**They will ask:** "How is this different from the readiness probe in Kubernetes?"

**Answer:** The probe asks the kubelet's question from inside the cluster: should
this pod get traffic. This script asks an operator's question from outside: is the
service I depend on reachable and answering correctly. Same idea, different vantage
point, and this one works for anything with a URL, not just this cluster.

---

## Questions about the whole design

**"What would you change for production?"**

Managed cluster instead of minikube; a real domain with Let's Encrypt; images from a
private registry with a pull secret and image scanning; CD through a pull-based tool
like Argo CD so the cluster does not need an inbound credential from CI; secrets in
a manager rather than GitHub secrets; and monitoring with Prometheus and Grafana
instead of my two scripts.

**"What was the hardest part?"**

The Debian PATH issue in the container, and the fact that a laptop cluster is not
reachable from a hosted CI runner. Both are environment problems rather than code
problems, which is most of what DevOps actually is.

**"What would you add if you had another day?"**

Horizontal Pod Autoscaling on CPU, a PodDisruptionBudget, NetworkPolicies to limit
what the app can talk to, and Argo CD for GitOps.
