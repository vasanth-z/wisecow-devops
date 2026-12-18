#!/usr/bin/env bash
#
# Creates a self-signed TLS certificate for the Wisecow app and stores it in a
# Kubernetes Secret that the Ingress reads.
#
# Usage:
#   bash tls/make-selfsigned-cert.sh              # host wisecow.local, namespace wisecow
#   bash tls/make-selfsigned-cert.sh my.host 80   # custom host, default port
#
# Why self-signed: a local cluster has no public domain, so Let's Encrypt cannot
# issue a certificate. A self-signed certificate still gives you real HTTPS
# encryption; the browser just warns that it does not know the issuer. That is
# expected. curl with -k (or --cacert) accepts it.

set -euo pipefail

HOST="${1:-wisecow.local}"
NAMESPACE="${2:-wisecow}"
SECRET_NAME="${SECRET_NAME:-wisecow-tls}"
DAYS="${DAYS:-365}"

if ! command -v openssl >/dev/null 2>&1; then
  echo "openssl is not installed. Install it and run again." >&2
  exit 1
fi
if ! command -v kubectl >/dev/null 2>&1; then
  echo "kubectl is not installed. Install it and run again." >&2
  exit 1
fi

# Certificate files go in a temp directory and are deleted on exit, so a private
# key never gets left lying around in the repo.
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "${WORK_DIR}"' EXIT

echo "Creating self-signed certificate for ${HOST} (valid ${DAYS} days)..."
openssl req -x509 -nodes -newkey rsa:2048 -days "${DAYS}" \
  -keyout "${WORK_DIR}/tls.key" \
  -out "${WORK_DIR}/tls.crt" \
  -subj "/CN=${HOST}" \
  -addext "subjectAltName=DNS:${HOST}" 2>/dev/null

echo "Storing it in Secret ${NAMESPACE}/${SECRET_NAME}..."
# --dry-run=client + apply means it creates the Secret the first time and
# updates it on later runs (kubectl create alone would fail the second time).
kubectl create secret tls "${SECRET_NAME}" \
  --namespace "${NAMESPACE}" \
  --cert="${WORK_DIR}/tls.crt" \
  --key="${WORK_DIR}/tls.key" \
  --dry-run=client -o yaml | kubectl apply -f -

echo
echo "Done. The ingress controller may take ~30 seconds to pick up the new Secret."
echo "Test it with:"
echo "  curl -k --resolve ${HOST}:443:\$(minikube ip) https://${HOST}/"
