locals {
  db_port = var.db_port != null ? var.db_port : (
    var.db_engine == "mysql" ? 3306 : 5432
  )

  db_engine_major_version = var.db_engine_major_version != "" ? var.db_engine_major_version : (
    var.db_engine == "mysql" ? "8.0" : "16"
  )

  db_engine_name = var.db_engine == "mysql" ? "mysql" : "postgres"
  db_parameter_group_family = var.db_engine == "mysql" ? (
    "mysql${local.db_engine_major_version}"
    ) : (
    "postgres${local.db_engine_major_version}"
  )

  db_password = var.db_master_password != null ? var.db_master_password : (
    var.db_snapshot_identifier == null ? random_password.db_master[0].result : null
  )

  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "random_password" "db_master" {
  count = var.db_master_password == null && var.db_snapshot_identifier == null ? 1 : 0

  length  = 32
  special = false
}

resource "aws_s3_bucket" "media" {
  bucket = var.media_bucket_name

  tags = merge(local.common_tags, {
    Name = var.media_bucket_name
    Tier = "media"
  })
}

resource "aws_s3_bucket_public_access_block" "media" {
  bucket                  = aws_s3_bucket.media.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_cors_configuration" "media" {
  bucket = aws_s3_bucket.media.id

  cors_rule {
    allowed_headers = var.media_cors_allowed_headers
    allowed_methods = var.media_cors_allowed_methods
    allowed_origins = var.media_cors_allowed_origins
    expose_headers  = var.media_cors_expose_headers
    max_age_seconds = var.media_cors_max_age_seconds
  }
}

module "network" {
  source = "./modules/network"

  project_name      = var.project_name
  environment       = var.environment
  vpc_cidr          = var.vpc_cidr
  ami_id            = var.nat_ami_id
  nat_instance_type = var.nat_instance_type
  ingress_nodeport  = var.ingress_nodeport
  common_tags       = local.common_tags
}

module "compute" {
  source = "./modules/compute"

  project_name         = var.project_name
  environment          = var.environment
  ami_id               = var.k3s_ami_id
  instance_type        = var.k3s_instance_type
  subnet_id            = module.network.private_app_subnet_id
  private_ip           = var.k3s_private_ip
  security_group_id    = module.network.k8s_security_group_id
  media_bucket_arn     = aws_s3_bucket.media.arn
  media_policy_name    = var.media_iam_policy_name
  media_bucket_actions = var.media_bucket_actions
  media_object_actions = var.media_object_actions
  common_tags          = local.common_tags
}

module "alb" {
  source = "./modules/alb"

  project_name          = var.project_name
  environment           = var.environment
  vpc_id                = module.network.vpc_id
  public_subnet_ids     = module.network.public_subnet_ids
  alb_security_group_id = module.network.alb_security_group_id
  k3s_instance_id       = module.compute.instance_id
  ingress_nodeport      = var.ingress_nodeport
  https_certificate_arn = var.https_certificate_arn
  deletion_protection   = var.alb_deletion_protection
  common_tags           = local.common_tags
}

module "database" {
  source = "./modules/database"

  project_name              = var.project_name
  environment               = var.environment
  vpc_id                    = module.network.vpc_id
  private_data_subnet_ids   = module.network.private_data_subnet_ids
  primary_availability_zone = module.network.availability_zones[0]
  k8s_security_group_id     = module.network.k8s_security_group_id
  engine                    = local.db_engine_name
  engine_major_version      = local.db_engine_major_version
  parameter_group_family    = local.db_parameter_group_family
  instance_class            = var.db_instance_class
  db_name                   = var.db_name
  username                  = var.db_username
  password                  = local.db_password
  snapshot_identifier       = var.db_snapshot_identifier
  port                      = local.db_port
  allocated_storage         = var.db_allocated_storage
  deletion_protection       = var.db_deletion_protection
  skip_final_snapshot       = var.db_skip_final_snapshot
  common_tags               = local.common_tags
}

resource "aws_vpc_security_group_egress_rule" "k3s_to_rds" {
  security_group_id            = module.network.k8s_security_group_id
  referenced_security_group_id = module.database.security_group_id
  ip_protocol                  = "tcp"
  from_port                    = local.db_port
  to_port                      = local.db_port
  description                  = "K3s node to the private RDS database"
}
