variable "aws_region" {
  description = "AWS region for all resources."
  type        = string
  default     = "ap-south-1"
}

variable "media_bucket_name" {
  description = "Globally unique S3 bucket name for Vonderlust media."
  type        = string
  default     = "vonderlust-lab-media-ap-south-1"
}

variable "media_iam_policy_name" {
  description = "Inline policy name attached to the K3s node role for S3 media access."
  type        = string
  default     = "vonderlust-lab-s3-media"
}

variable "media_bucket_actions" {
  description = "S3 actions scoped to the media bucket ARN."
  type        = list(string)
  default     = ["s3:ListBucket"]
}

variable "media_object_actions" {
  description = "S3 actions scoped to media objects in the bucket."
  type        = list(string)
  default = [
    "s3:PutObject",
    "s3:GetObject",
    "s3:DeleteObject",
    "s3:GetObjectTagging",
    "s3:PutObjectTagging",
  ]
}

variable "media_cors_allowed_origins" {
  description = "Browser origins allowed by S3 CORS; update this if the ALB origin changes."
  type        = list(string)
  default     = ["http://vonderlust-lab-alb-2079957364.ap-south-1.elb.amazonaws.com"]
}

variable "media_cors_allowed_methods" {
  description = "HTTP methods allowed by the S3 CORS rule."
  type        = list(string)
  default     = ["GET", "HEAD", "PUT", "POST"]
}

variable "media_cors_allowed_headers" {
  description = "Request headers allowed by the S3 CORS rule."
  type        = list(string)
  default     = ["*"]
}

variable "media_cors_expose_headers" {
  description = "Response headers exposed by the S3 CORS rule."
  type        = list(string)
  default     = ["ETag"]
}

variable "media_cors_max_age_seconds" {
  description = "Browser preflight cache duration for the S3 CORS rule."
  type        = number
  default     = 3000
}

variable "project_name" {
  description = "Short project name used in resource names and tags."
  type        = string
  default     = "vonderlust"
}

variable "environment" {
  description = "Deployment environment."
  type        = string
  default     = "lab"

  validation {
    condition     = contains(["lab", "dev", "staging", "production"], var.environment)
    error_message = "environment must be lab, dev, staging, or production."
  }
}

variable "nat_ami_id" {
  description = "Captured NAT instance AMI to restore."
  type        = string
  default     = "ami-016aaf30392e13db4"
}

variable "k3s_ami_id" {
  description = "Captured K3s instance AMI to restore."
  type        = string
  default     = "ami-00c038260cafd7123"
}

variable "k3s_private_ip" {
  description = "Private IP preserved by the captured K3s node."
  type        = string
  default     = "10.0.3.89"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "nat_instance_type" {
  description = "Instance type for the single-AZ NAT instance."
  type        = string
  default     = "t3.micro"
}

variable "k3s_instance_type" {
  description = "Instance type for the single K3s node."
  type        = string
  default     = "c7i-flex.large"
}

variable "ingress_nodeport" {
  description = "NodePort exposed by the cluster ingress controller to the ALB."
  type        = number
  default     = 30080

  validation {
    condition     = var.ingress_nodeport >= 30000 && var.ingress_nodeport <= 32767
    error_message = "ingress_nodeport must be in the Kubernetes NodePort range 30000-32767."
  }
}

variable "https_certificate_arn" {
  description = "Optional ACM certificate ARN for the ALB HTTPS listener."
  type        = string
  default     = null
  nullable    = true
}

variable "alb_deletion_protection" {
  description = "Enable deletion protection for the Application Load Balancer."
  type        = bool
  default     = false
}

variable "db_engine" {
  description = "RDS engine: postgres or mysql."
  type        = string
  default     = "postgres"

  validation {
    condition     = contains(["postgres", "mysql"], var.db_engine)
    error_message = "db_engine must be postgres or mysql."
  }
}

variable "db_engine_major_version" {
  description = "Optional RDS engine major version override; defaults to PostgreSQL 16 or MySQL 8.0."
  type        = string
  default     = ""
}

variable "db_snapshot_identifier" {
  description = "RDS snapshot to restore; set to null to create a fresh database."
  type        = string
  default     = "vonderlust-lab-db-before-destroy-20261208"
  nullable    = true
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Initial database name."
  type        = string
  default     = "vonderlust"

  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9_]{0,62}$", var.db_name))
    error_message = "db_name must start with a letter and contain only letters, numbers, and underscores."
  }
}

variable "db_username" {
  description = "RDS master username."
  type        = string
  default     = "dbadmin"
  sensitive   = true
}

variable "db_master_password" {
  description = "Optional RDS master password. If null, Terraform generates one."
  type        = string
  default     = null
  nullable    = true
  sensitive   = true
}

variable "db_port" {
  description = "Optional database port override. Defaults to the selected engine's standard port."
  type        = number
  default     = null
  nullable    = true
}

variable "db_allocated_storage" {
  description = "Initial RDS storage in GiB."
  type        = number
  default     = 20
}

variable "db_deletion_protection" {
  description = "Enable RDS deletion protection. Enable this for production."
  type        = bool
  default     = false
}

variable "db_skip_final_snapshot" {
  description = "Skip the final RDS snapshot on deletion; suitable only for disposable labs."
  type        = bool
  default     = true
}
