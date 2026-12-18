# Wisecow on Kubernetes

AccuKnox DevOps Engineer Trainee practical assessment.

This one repository answers both problem statements:

| Problem statement | Files |
| --- | --- |
| 1. Containerise Wisecow, deploy it on Kubernetes, CI/CD, HTTPS | `Dockerfile`, `k8s/`, `tls/`, `.github/workflows/` |
| 2. System health monitor + application health checker | `scripts/` |

The app itself (`wisecow.sh`, `LICENSE`) is the original source from
https://github.com/nyrahul/wisecow, unmodified. It is a bash script that listens
on port 4499 with netcat and returns a cowsay quote on every request.

Read `EXPLAINER.md` before the interview: it explains every file in two sentences
and gives the question an interviewer is likely to ask about each one.

---

## 0. What you need

Docker, kubectl, minikube, git and Python 3. If any are missing, install them
first. Skip whatever you already have (`docker --version` tells you).

### Docker

- **Windows 10/11**: install Docker Desktop from https://www.docker.com/products/docker-desktop/
  It needs WSL2; the installer offers to set that up. Open a new terminal afterwards.
- **macOS**: same Docker Desktop download, pick the Apple Silicon or Intel build.
- **Linux (Ubuntu/Debian)**:

  ```bash
  sudo apt-get update
  sudo apt-get install -y docker.io
  sudo usermod -aG docker "$USER"   # run docker without sudo
  # log out and log back in for the group change to apply
  ```

Check: `docker run --rm hello-world`

### kubectl

```bash
# Linux
curl -LO "https://dl.k8s.io/release/$(curl -Ls https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl

# macOS
brew install kubectl

# Windows (PowerShell)
winget install -e --id Kubernetes.kubectl
```

Check: `kubectl version --client`

### minikube

```bash
# Linux
curl -LO https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64
sudo install minikube-linux-amd64 /usr/local/bin/minikube

# macOS
brew install minikube

# Windows (PowerShell)
winget install -e --id Kubernetes.minikube
```

Check: `minikube version`

### git and Python

`git --version` and `python3 --version` (on Windows the command may be `python --version`).
Python 3.7 or newer is enough for the scripts; they use only the standard library.

> On Windows, run the commands in this guide from **Git Bash** or **WSL2**, because
> some of them are shell commands.

---

## 1. Run the app with Docker only (5 minutes, no cluster)

Do this first: if the image is broken, nothing else matters.

```bash
docker build -t wisecow:local .
docker run --rm -p 4499:4499 wisecow:local
```

Open http://localhost:4499 in a browser. You should see a cow saying a random quote.
Stop it with Ctrl+C.

One thing worth knowing: the app needs `cowsay`, `fortune` and `nc`, and Debian
installs the first two into `/usr/games`, which is not on a container's default
PATH. That is why the Dockerfile has `ENV PATH="/usr/games:${PATH}"`. Without that
line the container prints "Install prerequisites." and exits.

---

## 2. Push the code to GitHub

Create an empty repository on GitHub first (no README, no .gitignore, no licence).
This guide assumes it is called `wisecow-devops`. Then:

```bash
cd wisecow-devops-assessment
git init
git add .
git commit -m "Wisecow on Kubernetes: Dockerfile, manifests, CI/CD, TLS"
git branch -M main
git remote add origin https://github.com/vasanth-z/wisecow-devops.git
git push -u origin main
```

**Public or private?** The problem statement asks for both in different places;
see section 11. This repo is set up for a **public** repository, because that is
what its own Access Control line asks for and it makes the rest of the steps
work without extra secrets. If you must make it private, add the reviewer as a
collaborator (Settings -> Collaborators -> `nyrahul`) and read the private-image
note in section 6.

---

## 3. CI: every commit builds and pushes an image

Nothing to configure. The workflow `.github/workflows/ci-build-push.yaml` runs on
every push to every branch:

1. checks out the code,
2. logs in to GitHub Container Registry (GHCR) with the automatic `GITHUB_TOKEN`,
3. builds the Dockerfile,
4. pushes two tags: `sha-<commit sha>` (immutable) and `latest` (only on `main`).

**Verify it:**

1. On GitHub, open the **Actions** tab. You should see a run of
   "CI - build and push image" with a green tick.
2. Click it and read the "Show the tags that were pushed" step. It prints the
   image name, for example
   `ghcr.io/vasanth-z/wisecow:sha-1a2b3c...` and `ghcr.io/vasanth-z/wisecow:latest`.
3. Open your GitHub profile -> **Packages** -> `wisecow` to see the image.

**Now make the package public**, or the cluster will not be able to pull it:

> Package page -> **Package settings** (right side) -> **Danger zone** ->
> **Change visibility** -> **Public**.

The package inherits the repository's visibility at first, and a private package
gives `ImagePullBackOff` in the cluster unless you also create a pull secret
(section 6).

**No secrets are needed for CI.** `GITHUB_TOKEN` is created automatically for each
run, and `permissions: packages: write` in the workflow is what lets it push.

---

## 4. Run it on a local cluster

```bash
minikube start --cpus=2 --memory=4096
minikube addons enable ingress
kubectl get pods -n ingress-nginx      # wait until the controller pod is Running (1-2 min)
```

If your GitHub username or repository name is not `vasanth-z/wisecow`, change the
`image:` line in `k8s/10-deployment.yaml` to match. (The CD workflow overrides it
with the correct name anyway, but for a manual deploy the file must be right.)

```bash
kubectl apply -f k8s/00-namespace.yaml
kubectl apply -f k8s/
kubectl -n wisecow get pods,svc,ingress
```

Two pods should reach `Running` with `READY 1/1` within about a minute. If they sit
in `ImagePullBackOff`, the GHCR package is still private (section 3) or the image
name is wrong.

Point the hostname at the cluster:

```bash
# Linux / macOS
echo "$(minikube ip) wisecow.local" | sudo tee -a /etc/hosts

# Windows: open C:\Windows\System32\drivers\etc\hosts as Administrator and add:
#   192.168.49.2    wisecow.local        (use the output of: minikube ip)
```

If `minikube ip` is not reachable from your machine (common with Docker Desktop on
macOS and Windows), run `minikube tunnel` in a second terminal and keep it running,
then use `127.0.0.1 wisecow.local` in the hosts file instead.

```bash
curl -i http://wisecow.local/
```

You should get a `308 Permanent Redirect` to `https://wisecow.local/`. That is the
Ingress forcing HTTPS; it starts working once the certificate exists, which is the
next step.

You can always skip the hosts file with `curl --resolve`:

```bash
curl -i --resolve wisecow.local:80:$(minikube ip) http://wisecow.local/
```

---

## 5. TLS, so the app is served over HTTPS

Pick **one** option. Option A is the default and has no dependencies; Option B is
how you would do it on a real cluster.

### Option A: self-signed certificate (simplest, works offline)

```bash
bash tls/make-selfsigned-cert.sh
kubectl -n wisecow get secret wisecow-tls
```

The script generates a certificate for `wisecow.local`, stores it in a Kubernetes
Secret called `wisecow-tls`, and the Ingress already points at that Secret
(`spec.tls[0].secretName`). Give the ingress controller ~30 seconds to notice, then:

```bash
curl -k --resolve wisecow.local:443:$(minikube ip) https://wisecow.local/
```

You should see the cow over HTTPS. `-k` tells curl not to verify the certificate,
because nobody signed it: it is self-signed, so every browser and curl will warn
about the issuer. The traffic is still encrypted, which is what TLS is for here.

### Option B: cert-manager (the production-shaped way)

cert-manager is an operator that requests certificates and renews them for you.

```bash
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.yaml
kubectl -n cert-manager wait --for=condition=Available deploy --all --timeout=180s

kubectl apply -f k8s/optional/40-selfsigned-clusterissuer.yaml
kubectl -n wisecow get certificate          # READY should become True in ~30s
```

The Ingress already carries the annotation `cert-manager.io/cluster-issuer: wisecow-selfsigned`,
so cert-manager creates a `Certificate` object from the Ingress `tls:` block and
writes the result into the `wisecow-tls` Secret. Nothing else to do.

If you ran Option A first, delete the hand-made Secret and let cert-manager replace it:

```bash
kubectl -n wisecow delete secret wisecow-tls
kubectl -n wisecow get certificate -w        # wait for READY True
```

Check it:

```bash
kubectl -n wisecow describe certificate wisecow | grep -A2 "Status"
curl -k --resolve wisecow.local:443:$(minikube ip) https://wisecow.local/
```

`k8s/optional/letsencrypt-clusterissuer.yaml` is there for a real domain. It is not
applied by default because a Let's Encrypt certificate needs a public DNS name
pointing at the cluster, which a laptop does not have.

---

## 6. CD: deploy automatically after a successful build

`.github/workflows/cd-deploy.yaml` starts when the CI workflow finishes on `main`.
It only runs if CI succeeded, works out the `sha-<commit>` tag CI just built, applies
the manifests, sets that image on the Deployment and waits for the rollout to finish.

### The one secret it needs

| Secret name | What it holds |
| --- | --- |
| `KUBE_CONFIG` | your kubeconfig file, base64-encoded, for the cluster it deploys to |

Create it:

```bash
# Linux
kubectl config view --raw --minify --flatten | base64 -w0 > kubeconfig.b64

# macOS (no -w flag)
kubectl config view --raw --minify --flatten | base64 | tr -d '\n' > kubeconfig.b64
```

Then on GitHub: **Settings -> Secrets and variables -> Actions -> New repository secret**,
name it `KUBE_CONFIG`, and paste the whole contents of `kubeconfig.b64`.

Treat that file as a password: it can control your cluster. It is in `.gitignore`.
Delete it after you have added the secret, and delete the secret when you are done.

### The catch you have to know about (say this in the interview)

GitHub-hosted runners are machines on the internet. A minikube cluster on your
laptop has no public address, so those runners **cannot reach it**. The workflow is
correct, but it can only deploy to a cluster it can see. Two honest ways to make
the demo real:

1. **Self-hosted runner** (keeps everything local). On GitHub:
   Settings -> Actions -> Runners -> New self-hosted runner, follow the download
   commands, and run `./run.sh`. Then change one line in `cd-deploy.yaml`:
   `runs-on: ubuntu-latest` becomes `runs-on: self-hosted`. The runner is your own
   machine, so it can reach minikube. `kubectl` must be installed for that user.
2. **A cluster with a public API endpoint**, such as a small cloud cluster or a VPS
   running k3s. Then `KUBE_CONFIG` is that cluster's kubeconfig and the default
   `ubuntu-latest` runner works unchanged.

### If the GHCR package is private

Pods will fail with `ImagePullBackOff` because the cluster has no credentials.
Create a pull secret and reference it:

```bash
kubectl -n wisecow create secret docker-registry ghcr-auth \
  --docker-server=ghcr.io \
  --docker-username=vasanth-z \
  --docker-password=<a GitHub token with read:packages> \
  --docker-email=svasanth2392005@gmail.com
```

then add this under `spec.template.spec` in `k8s/10-deployment.yaml`:

```yaml
      imagePullSecrets:
        - name: ghcr-auth
```

---

## 7. Verify the whole thing worked

Run these and check the output:

```bash
kubectl -n wisecow get pods                     # 2 pods Running, READY 1/1
kubectl -n wisecow get svc wisecow              # ClusterIP, port 80
kubectl -n wisecow get ingress                  # host wisecow.local, ports 80, 443
kubectl -n wisecow get secret wisecow-tls       # kubernetes.io/tls
curl -k --resolve wisecow.local:443:$(minikube ip) https://wisecow.local/    # the cow over HTTPS
kubectl -n wisecow rollout status deployment/wisecow
```

Then prove the pipeline end to end: change one word in `wisecow.sh`, commit, push.
In about two minutes CI builds a new image, and on a reachable cluster CD rolls it
out. `kubectl -n wisecow get pods` shows new pod names.

---

## 8. Tear it down

```bash
kubectl delete namespace wisecow      # app, service, ingress and the TLS secret
minikube stop                         # or: minikube delete, to remove the VM entirely
docker rmi wisecow:local              # the local test image

# then remove the "wisecow.local" line from /etc/hosts (or the Windows hosts file)
# and delete the KUBE_CONFIG secret on GitHub if you added one
```

---

## 9. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Pods in `ImagePullBackOff` | The GHCR package is private, or the image name in `k8s/10-deployment.yaml` is wrong. Make the package public (section 3) or add a pull secret (section 6). |
| Pods in `CrashLoopBackOff`, logs say "Install prerequisites." | The container cannot find `cowsay`/`fortune`. The `ENV PATH="/usr/games:${PATH}"` line is missing from the Dockerfile. |
| `404 Not Found` from the ingress | The Host header does not match `wisecow.local`. Use `curl --resolve`, or fix your hosts file. |
| `503 Service Temporarily Unavailable` | No pod is ready. `kubectl -n wisecow get pods` and `kubectl -n wisecow describe pod <name>`; readiness probes are failing. |
| Browser warns "not secure" on HTTPS | Expected with a self-signed certificate. The connection is encrypted; only the issuer is untrusted. |
| `kubectl` says the namespace does not exist | Apply `k8s/00-namespace.yaml` first. |
| Ingress has no address | The ingress addon is not ready: `kubectl get pods -n ingress-nginx`. On Docker Desktop you may need `minikube tunnel`. |
| CD job fails with "KUBE_CONFIG secret is not set" | Add the secret in section 6. |
| CD job fails connecting to the cluster | The runner cannot reach the cluster: see the catch in section 6. |

---

## 10. Problem statement 2: the two scripts

Both are Python 3, standard library only, and run on Linux (they read `/proc` and
make HTTP requests). They live in `scripts/`. `python3 scripts/<name>.py --help`
prints every option.

### System health monitor

```bash
python3 scripts/system_health_monitor.py
python3 scripts/system_health_monitor.py --cpu 70 --mem 85 --disk 90 --procs 400
python3 scripts/system_health_monitor.py --log-file /tmp/system-health.log
```

It prints a table of CPU, memory, disk and process count against their thresholds,
marks anything over the line as `ALERT`, and appends the report to the log file when
you give it one. Exit code `0` means healthy, `1` means at least one alert, which is
what makes it usable from cron:

```cron
*/5 * * * * /usr/bin/python3 /home/you/wisecow-devops-assessment/scripts/system_health_monitor.py --log-file /var/log/system-health.log
```

### Application health checker

```bash
python3 scripts/app_health_checker.py --url http://localhost:4499/
python3 scripts/app_health_checker.py --url http://localhost:4499/ --url https://wisecow.local/ --insecure
python3 scripts/app_health_checker.py --url http://localhost:4499/ --expected 200,204 --attempts 3
```

It makes an HTTP GET to each URL and calls it `UP` only if the status code is one you
expect (200 by default). A 404, a 500, a refused connection or a timeout is `DOWN`,
with the reason printed underneath. `--insecure` skips certificate checking, which is
what you need against the self-signed HTTPS endpoint above. Exit code `0` if every
URL is up, `1` if any is down.

---

## 11. Where the assessment wording was ambiguous

These are the places the brief does not say one thing, what I chose, and why.

1. **"a private GitHub repository" vs "the repository should be set to public".**
   The brief says both. This repo is prepared for **public**, because the Access
   Control line asks for public and because a public repo keeps the GHCR image
   pullable by the cluster with no extra secret. If the reviewer wants private, make
   the repository private, add `nyrahul` as a collaborator (Settings ->
   Collaborators) and follow the private-image note in section 6. Nothing else in
   the repo changes.

2. **"deploy the updated app to the Kubernetes environment after a successful image
   build".** This needs a cluster that the CI runner can reach. A local minikube is
   not reachable from GitHub-hosted runners, so section 6 explains the two options
   that make it real (self-hosted runner, or a cluster with a public endpoint). The
   workflow itself is written and linted; what changes is where it runs.

3. **TLS with no domain name.** The brief asks for HTTPS but gives no hostname or
   certificate, so the app uses the host `wisecow.local` and a self-signed
   certificate (or cert-manager's self-signed issuer). Let's Encrypt is included as
   an optional file because it needs a real public domain.

4. **"pick any two" of the four scripts.** I implemented objective 1 (system health
   monitoring) and objective 4 (application health checker), because those two are
   the closest to what a DevOps trainee actually does: watch the host, watch the app.
