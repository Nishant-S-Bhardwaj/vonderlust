#!/bin/bash
set -euxo pipefail

exec > >(tee -a /var/log/k3s-bootstrap.log | logger -t user-data -s 2>/dev/console) 2>&1

mkdir -p /var/lib/rancher/k3s/server/manifests
cat >/var/lib/rancher/k3s/server/manifests/traefik-config.yaml <<'MANIFEST'
apiVersion: helm.cattle.io/v1
kind: HelmChartConfig
metadata:
  name: traefik
  namespace: kube-system
spec:
  valuesContent: |-
    service:
      type: NodePort
    ports:
      web:
        nodePort: 30080
MANIFEST

curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 644

for attempt in $(seq 1 60); do
  if /usr/local/bin/kubectl get nodes --no-headers 2>/dev/null | grep -q ' Ready'; then
    break
  fi
  sleep 10
done
/usr/local/bin/kubectl wait --for=condition=Ready node --all --timeout=10m
/usr/local/bin/kubectl create namespace argocd --dry-run=client -o yaml | /usr/local/bin/kubectl apply -f -
/usr/local/bin/kubectl create namespace monitoring --dry-run=client -o yaml | /usr/local/bin/kubectl apply -f -
