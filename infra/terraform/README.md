# Vonderlust AWS infrastructure

This Terraform root provisions the Vonderlust lab architecture: a two-AZ VPC,
single NAT instance, single private K3s node, public ALB, private RDS instance,
and narrowly scoped security groups. Its default inputs restore the captured
NAT and K3s AMIs and the RDS snapshot created on 2026-12-08.

Terraform provisions a private S3 bucket for media, configures CORS, and grants
the K3s node role the configured object operations on this bucket only. CORS
defaults to the ALB HTTP origin and allows GET, HEAD, PUT, and POST; it is not
access control, and public access remains blocked. The application still needs
to use authenticated requests or presigned URLs for browser media access. For
production, review the public ALB, NAT single-AZ failure mode, single-node K3s
capacity, RDS backups, and deletion protection.

This root manages one RDS instance, restored from the configured snapshot by
default or created fresh when `db_snapshot_identifier` is null. Configure the
post-service database URL to point at that database. This Terraform
configuration does not deploy the application chart or Kubernetes workloads.
The media bucket name, CORS origin and methods, and S3 actions are configurable
in `variables.tf`. The default allowed origin is the
current ALB HTTP hostname; update it if the ALB hostname or scheme changes. The
deploy-branch Helm chart receives the matching
`AWS_S3_BUCKET` and `AWS_REGION` values from `values.yaml`.

The EC2 AMIs already contain their NAT and K3s setup, so Terraform does not
rerun their bootstrap scripts. The K3s node keeps its captured private IP,
`10.0.3.89`. Restoring the RDS snapshot replaces the configured DB instance;
the restore leaves the Availability Zone unspecified so RDS can select one
with available capacity from the DB subnet group.
The restored master credentials come from the snapshot and are not generated
or rotated by Terraform. Verify the application's database secret matches.
Reconcile Terraform state with the existing live resources and review the plan
for all replacements before applying. A stale or empty state can propose
creating a second DB with the same identifier; do not apply such a plan.

## Provision

Run these commands from this directory. Terraform state contains the generated
database password; use encrypted remote state with access controls before
applying outside a disposable lab.

```bash
terraform init
terraform fmt -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

After applying, confirm the `media_bucket_name` output matches the bucket
configured in the Helm chart. The region comes from `aws_region` in
`variables.tf`. Browser uploads still require
the application to use presigned requests or proxy the upload through the post
service. S3 storage, requests, and data transfer may incur charges.

Set `db_snapshot_identifier = null` to create a fresh database instead of
restoring the default snapshot. In that case, set `db_master_password` through
a secure variable input if you do not want Terraform to generate one. Do not
commit credentials or state files. The default `db_skip_final_snapshot = true`
is intended only for disposable labs; set it to `false` and enable
`db_deletion_protection` for a persistent environment.

The SSM command is available after apply:

```bash
terraform output -raw ssm_session_command
```

The target needs an SSM managed-node connection, which requires the instance
role and network access to Systems Manager endpoints. The NAT instance is
single-AZ and is a low-cost lab substitute for a managed NAT Gateway, not a
high-availability egress design.

## Install cluster tools

Use the SSM session command above to connect to the private node. K3s installs
`kubectl` at `/usr/local/bin/kubectl` and creates the `argocd` and `monitoring`
namespaces. Install a pinned Helm release from the official Helm distribution
and verify its checksum before using Helm.

Install Argo CD using a reviewed, pinned upstream release manifest:

```bash
sudo kubectl apply -n argocd -f \
  https://raw.githubusercontent.com/argoproj/argo-cd/<PINNED_RELEASE>/manifests/install.yaml
```

Install Prometheus and Grafana with a pinned Prometheus Community chart:

```bash
sudo helm repo add prometheus-community \
  https://prometheus-community.github.io/helm-charts
sudo helm repo update
sudo helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --version <PINNED_CHART_VERSION> \
  --wait
```

The ALB target group expects an ingress controller listening on NodePort
`30080` and returning HTTP `200` for `/healthz`. The K3s bootstrap configures
Traefik's web entrypoint on that NodePort; deploy an ingress route that serves
the health path before expecting the ALB target to become healthy. The
application chart uses Traefik's Kubernetes Ingress provider to route traffic
to the frontend and post-service.

## Costs and operations

This configuration is intentionally small, but the ALB, EC2 instances,
public IPv4 addresses, RDS storage/compute, and data transfer can incur charges.
Free Tier and promotional-credit eligibility depends on the
account, region, and current offer terms. Review the AWS cost estimate and
account budget before applying. NAT instance failure removes private-subnet
egress; RDS is single-AZ; K3s runs on one node.
