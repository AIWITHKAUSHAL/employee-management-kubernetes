#!/usr/bin/env bash
# Convenience script for the live-demo recording. Each step is echoed so it
# reads like a narrated walkthrough in a terminal recording.
set -euo pipefail

IMAGE="employee-management-api:1.0.0"

echo "==> Pointing the local Docker CLI at the cluster's image daemon"
if command -v minikube >/dev/null 2>&1 && minikube status >/dev/null 2>&1; then
  eval "$(minikube docker-env)"
  echo "    (minikube detected - images built now are loaded straight into the cluster)"
else
  echo "    (Docker Desktop Kubernetes shares the host's Docker daemon already - nothing to switch)"
fi

echo "==> Building the image"
docker build -t "$IMAGE" ..

echo "==> Applying manifests"
kubectl apply -k .

echo "==> Waiting for the rollout to finish"
kubectl rollout status deployment/employee-api -n employee-api

echo "==> Current state"
kubectl get all,configmap,secret,pvc,ingress -n employee-api

echo
echo "Next: add '127.0.0.1 employee-api.local' to /etc/hosts (or run"
echo "'minikube tunnel' in another terminal), then open http://employee-api.local/docs"
